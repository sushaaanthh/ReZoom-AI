"""
ReZoom AI — Flask Application & API Server
"""

from collections import Counter
from io import BytesIO
import json
import threading
import logging
import os
import tempfile
import uuid

from flask import Flask, g, jsonify, request, send_file, send_from_directory
from werkzeug.exceptions import HTTPException
from flask_cors import CORS

from auth import auth_bp, get_current_user, require_auth
from config import (
    ALLOWED_TEMPLATES,
    FRONTEND_DIR,
    MAX_UPLOAD_BYTES,
    get_cors_origins,
    get_groq_model,
    get_secret_key,
    validate_production_config,
)
from db import (
    compute_completion_pct,
    create_notification,
    db_session,
    init_db,
    log_activity,
    utc_now_iso,
)
from rate_limiter import rate_limit
from services.ai_client import AIServiceError, check_ai_health
from services.docx_export import generate_docx_bytes
from services.latex import generate_latex_bytes, is_pdflatex_available
from services.matcher import calculate_match
from services.optimizer import (
    ai_writing_assist,
    generate_optimization_suggestions,
    optimize_resume_content,
)
from services.parser import PDFValidationError, extract_and_structure, normalize_resume_schema

logger = logging.getLogger("rezoom.app")

app = Flask(__name__, static_folder=FRONTEND_DIR, static_url_path='')
validate_production_config()
app.secret_key = get_secret_key()
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
app.config["MAX_FORM_MEMORY_SIZE"] = MAX_UPLOAD_BYTES
app.config["JSON_SORT_KEYS"] = False

CORS(
    app,
    origins=get_cors_origins(),
    supports_credentials=True,
    allow_headers=["Content-Type", "Authorization"],
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    max_age=600,
)

@app.after_request
def apply_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-site")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; "
        "form-action 'self'; img-src 'self' data: blob: https:; font-src 'self' data: https://fonts.gstatic.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; script-src 'self' 'unsafe-inline'; "
        "connect-src 'self' https://api.groq.com"
    )
    if request.is_secure or os.getenv("VERCEL") == "1":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if request.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    request_id = getattr(g, "request_id", None)
    if request_id:
        response.headers.setdefault("X-Request-ID", request_id)
    return response

@app.before_request
def reject_oversized_or_invalid_api_payloads():
    if not request.path.startswith("/api/"):
        return None
    if request.content_length is not None and request.content_length > MAX_UPLOAD_BYTES:
        return jsonify({"error": "Request body is too large.", "code": "PAYLOAD_TOO_LARGE"}), 413
    if request.is_json and request.method in {"POST", "PUT", "PATCH"}:
        payload = request.get_json(silent=True)
        if payload is None and request.get_data(cache=True):
            return jsonify({"error": "Malformed JSON request body.", "code": "INVALID_JSON"}), 400
        if payload is not None and not isinstance(payload, dict):
            return jsonify({"error": "JSON request body must be an object.", "code": "VALIDATION_ERROR"}), 400
    g.request_id = request.headers.get("X-Request-ID", "")[:80] or str(uuid.uuid4())
    return None

@app.errorhandler(Exception)
def handle_unexpected_error(err):
    if isinstance(err, HTTPException):
        return err
    request_id = getattr(g, "request_id", "unavailable")
    logger.exception("Unhandled API exception", extra={"event": "request_error", "request_id": request_id})
    return jsonify({"error": "An unexpected server error occurred.", "code": "INTERNAL_ERROR", "request_id": request_id}), 500

_db_initialized = False
_db_init_lock = threading.Lock()

@app.before_request
def initialize_database_on_first_api_request():
    global _db_initialized
    if not (request.path.startswith("/api/") or request.path == "/healthz"):
        return None
    if not os.getenv("DATABASE_URL", "").strip() or _db_initialized:
        return None
    with _db_init_lock:
        if not _db_initialized:
            try:
                init_db()
                _db_initialized = True
            except Exception as exc:
                logger.error("Database initialization failed: %s", type(exc).__name__)
                return jsonify({"status": "degraded", "error": "Database is not reachable. Check DATABASE_URL in Vercel environment variables."}), 503
    return None

app.register_blueprint(auth_bp)


def _owned_resume(conn, resume_id: str | None, user_id: str) -> bool:
    if not resume_id:
        return True
    return bool(conn.execute(
        "SELECT id FROM resumes WHERE id = ? AND user_id = ?",
        (str(resume_id), user_id),
    ).fetchone())


def _should_notify(user: dict, pref_key: str) -> bool:
    prefs = user.get("notification_preferences") or {}
    return bool(prefs.get(pref_key, True))


def _serialize_resume_row(row) -> dict:
    try:
        data = json.loads(row["data_json"])
    except Exception:
        data = normalize_resume_schema({})
    return {
        "id": row["id"],
        "title": row["title"],
        "template": row["template"],
        "status": row["status"],
        "data": data,
        "completion_pct": row["completion_pct"],
        "last_ats_score": row["last_ats_score"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _save_version_snapshot(conn, resume_id: str, user_id: str, label: str, template: str, data: dict) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(version_number), 0) AS max_v FROM resume_versions WHERE resume_id = ? AND user_id = ?",
        (resume_id, user_id),
    ).fetchone()
    next_v = int(row["max_v"]) + 1
    conn.execute(
        """
        INSERT INTO resume_versions (id, resume_id, user_id, version_number, label, template, data_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (str(uuid.uuid4()), resume_id, user_id, next_v, label, template, json.dumps(data), utc_now_iso()),
    )
    return next_v


# ─────────────────────────────────────────────────────────────────────────────
# Error Handlers
# ─────────────────────────────────────────────────────────────────────────────
@app.errorhandler(413)
def handle_file_too_large(_err):
    mb = MAX_UPLOAD_BYTES // (1024 * 1024)
    return jsonify({"error": f"Uploaded payload exceeds the {mb} MB limit.", "code": "PAYLOAD_TOO_LARGE"}), 413


@app.errorhandler(AIServiceError)
def handle_ai_error(err: AIServiceError):
    return jsonify({"error": err.message, "code": err.code}), err.status


@app.errorhandler(PDFValidationError)
def handle_pdf_error(err: PDFValidationError):
    return jsonify({"error": err.message, "code": err.code}), err.status


@app.errorhandler(404)
def handle_not_found(_err):
    return jsonify({"error": "Endpoint not found.", "code": "NOT_FOUND"}), 404


# ─────────────────────────────────────────────────────────────────────────────
# Static Frontend Routes
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/signin")
@app.route("/register")
@app.route("/forgot-password")
@app.route("/dashboard")
@app.route("/app")
@app.route("/app/<tab>")
def serve_workspace_route(tab=None):
    return send_from_directory(FRONTEND_DIR, "dashboard.html")

@app.route("/")
def serve_index():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/healthz", methods=["GET"])
def render_health_check():
    return health_check()


# ─────────────────────────────────────────────────────────────────────────────
# Health & Diagnostics
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/health", methods=["GET"])
@app.route("/health", methods=["GET"])
@rate_limit(max_requests=30, window_seconds=60, scope="health")
def health_check():
    db_ok = False
    try:
        with db_session() as conn:
            conn.execute("SELECT 1").fetchone()
            db_ok = True
    except Exception as exc:
        logger.error("Health check DB failure: %s", type(exc).__name__)

    temp_ok = False
    try:
        with tempfile.TemporaryDirectory(prefix="rezoom_hc_") as td:
            p = os.path.join(td, "probe")
            with open(p, "w", encoding="utf-8") as f:
                f.write("ok")
            temp_ok = os.path.exists(p)
    except Exception:
        temp_ok = False

    pdflatex_ok = is_pdflatex_available()
    status = "healthy" if (db_ok and temp_ok) else "degraded"
    return jsonify(
        {
            "status": status,
            "checks": {
                "database": db_ok,
                "filesystem_temp": temp_ok,
                "pdflatex": pdflatex_ok,
                "pdf_fallback_ready": True,
                "docx_export_ready": True,
            },
            "ai_model": get_groq_model(),
        }
    ), (200 if db_ok and temp_ok else 503)


@app.route("/api/health/ai", methods=["GET"])
@rate_limit(max_requests=5, window_seconds=60, scope="ai_health")
def ai_health_check():
    force = request.args.get("live", "").lower() in ("1", "true")
    result = check_ai_health(force_live=force)
    return jsonify(result), (200 if result["available"] else 503)


# ─────────────────────────────────────────────────────────────────────────────
# Resume Management & Version History
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/resumes", methods=["GET"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def list_resumes():
    user = g.current_user
    status_filter = (request.args.get("status") or "all").lower()
    search = (request.args.get("q") or "").strip().lower()

    query = "SELECT * FROM resumes WHERE user_id = ?"
    params: list = [user["id"]]
    if status_filter in ("active", "archived"):
        query += " AND status = ?"
        params.append(status_filter)
    query += " ORDER BY updated_at DESC"

    with db_session() as conn:
        rows = conn.execute(query, params).fetchall()

    items = [_serialize_resume_row(r) for r in rows]
    if search:
        items = [
            item
            for item in items
            if search in item["title"].lower()
            or search in (item["data"].get("name") or "").lower()
            or search in (item["data"].get("headline") or "").lower()
        ]
    return jsonify({"resumes": items})


@app.route("/api/resumes", methods=["POST"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def create_resume():
    user = g.current_user
    payload = request.get_json(silent=True) or {}
    title = (payload.get("title") or "Untitled Resume").strip()[:120] or "Untitled Resume"
    template = str(payload.get("template") or user["preferences"].get("default_template") or "classic").lower()
    if template not in ALLOWED_TEMPLATES:
        template = "classic"

    raw_data = payload.get("data") or {}
    clean_resume = normalize_resume_schema(raw_data)
    completion = compute_completion_pct(clean_resume)
    now = utc_now_iso()
    resume_id = str(uuid.uuid4())

    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO resumes (id, user_id, title, template, status, data_json, completion_pct, last_ats_score, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'active', ?, ?, NULL, ?, ?)
            """,
            (resume_id, user["id"], title, template, json.dumps(clean_resume), completion, now, now),
        )
        _save_version_snapshot(conn, resume_id, user["id"], "Initial version", template, clean_resume)
        log_activity(conn, user["id"], "resume_created", resume_id=resume_id, metadata={"title": title, "template": template})
        row = conn.execute("SELECT * FROM resumes WHERE id = ?", (resume_id,)).fetchone()

    return jsonify({"resume": _serialize_resume_row(row)}), 201


@app.route("/api/resumes/<resume_id>", methods=["GET"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def get_resume(resume_id: str):
    user = g.current_user
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM resumes WHERE id = ? AND user_id = ?",
            (resume_id, user["id"]),
        ).fetchone()
        if not row:
            return jsonify({"error": "Resume not found.", "code": "NOT_FOUND"}), 404
    return jsonify({"resume": _serialize_resume_row(row)})


@app.route("/api/resumes/<resume_id>", methods=["PUT"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def update_resume(resume_id: str):
    user = g.current_user
    payload = request.get_json(silent=True) or {}

    with db_session() as conn:
        existing = conn.execute(
            "SELECT * FROM resumes WHERE id = ? AND user_id = ?",
            (resume_id, user["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Resume not found.", "code": "NOT_FOUND"}), 404

        title = (payload.get("title") if "title" in payload else existing["title"]).strip()[:120] or existing["title"]
        template = str(payload.get("template") if "template" in payload else existing["template"]).lower()
        if template not in ALLOWED_TEMPLATES:
            template = existing["template"]

        status = str(payload.get("status") if "status" in payload else existing["status"]).lower()
        if status not in ("active", "archived"):
            status = existing["status"]

        if "data" in payload:
            clean_resume = normalize_resume_schema(payload["data"])
        else:
            clean_resume = json.loads(existing["data_json"])

        completion = compute_completion_pct(clean_resume)
        now = utc_now_iso()

        conn.execute(
            """
            UPDATE resumes
            SET title = ?, template = ?, status = ?, data_json = ?, completion_pct = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (title, template, status, json.dumps(clean_resume), completion, now, resume_id, user["id"]),
        )

        if payload.get("create_snapshot"):
            label = (payload.get("snapshot_label") or "Manual snapshot").strip()[:80]
            _save_version_snapshot(conn, resume_id, user["id"], label, template, clean_resume)

        if payload.get("log_edit"):
            log_activity(conn, user["id"], "resume_updated", resume_id=resume_id, metadata={"title": title})

        row = conn.execute("SELECT * FROM resumes WHERE id = ?", (resume_id,)).fetchone()

    return jsonify({"resume": _serialize_resume_row(row)})


@app.route("/api/resumes/<resume_id>", methods=["DELETE"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def delete_resume(resume_id: str):
    user = g.current_user
    with db_session() as conn:
        cur = conn.execute("DELETE FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user["id"]))
        if cur.rowcount == 0:
            return jsonify({"error": "Resume not found.", "code": "NOT_FOUND"}), 404
    return jsonify({"ok": True})


@app.route("/api/resumes/<resume_id>/duplicate", methods=["POST"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def duplicate_resume(resume_id: str):
    user = g.current_user
    with db_session() as conn:
        src = conn.execute(
            "SELECT * FROM resumes WHERE id = ? AND user_id = ?",
            (resume_id, user["id"]),
        ).fetchone()
        if not src:
            return jsonify({"error": "Resume not found.", "code": "NOT_FOUND"}), 404

        new_id = str(uuid.uuid4())
        new_title = f"{src['title']} (Copy)"[:120]
        now = utc_now_iso()
        data = json.loads(src["data_json"])
        conn.execute(
            """
            INSERT INTO resumes (id, user_id, title, template, status, data_json, completion_pct, last_ats_score, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'active', ?, ?, NULL, ?, ?)
            """,
            (new_id, user["id"], new_title, src["template"], src["data_json"], src["completion_pct"], now, now),
        )
        _save_version_snapshot(conn, new_id, user["id"], f"Duplicated from {src['title']}", src["template"], data)
        log_activity(conn, user["id"], "resume_created", resume_id=new_id, metadata={"title": new_title, "source": resume_id})
        row = conn.execute("SELECT * FROM resumes WHERE id = ?", (new_id,)).fetchone()

    return jsonify({"resume": _serialize_resume_row(row)}), 201


@app.route("/api/resumes/<resume_id>/versions", methods=["GET"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def list_versions(resume_id: str):
    user = g.current_user
    with db_session() as conn:
        owner = conn.execute("SELECT id FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user["id"])).fetchone()
        if not owner:
            return jsonify({"error": "Resume not found.", "code": "NOT_FOUND"}), 404
        rows = conn.execute(
            """
            SELECT id, version_number, label, template, data_json, created_at
            FROM resume_versions
            WHERE resume_id = ? AND user_id = ?
            ORDER BY version_number DESC
            LIMIT 40
            """,
            (resume_id, user["id"]),
        ).fetchall()

    versions = [
        {
            "id": r["id"],
            "version_number": r["version_number"],
            "label": r["label"],
            "template": r["template"],
            "data": json.loads(r["data_json"]),
            "created_at": r["created_at"],
        }
        for r in rows
    ]
    return jsonify({"versions": versions})


@app.route("/api/resumes/<resume_id>/versions", methods=["POST"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def create_version(resume_id: str):
    user = g.current_user
    payload = request.get_json(silent=True) or {}
    label = (payload.get("label") or "Manual checkpoint").strip()[:80]

    with db_session() as conn:
        row = conn.execute("SELECT * FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user["id"])).fetchone()
        if not row:
            return jsonify({"error": "Resume not found.", "code": "NOT_FOUND"}), 404
        data = normalize_resume_schema(payload.get("data")) if "data" in payload else json.loads(row["data_json"])
        template = str(payload.get("template") or row["template"]).lower()
        vnum = _save_version_snapshot(conn, resume_id, user["id"], label, template, data)
    return jsonify({"ok": True, "version_number": vnum, "label": label}), 201


@app.route("/api/resumes/<resume_id>/versions/<version_id>/restore", methods=["POST"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def restore_version(resume_id: str, version_id: str):
    user = g.current_user
    with db_session() as conn:
        ver = conn.execute(
            "SELECT * FROM resume_versions WHERE id = ? AND resume_id = ? AND user_id = ?",
            (version_id, resume_id, user["id"]),
        ).fetchone()
        if not ver:
            return jsonify({"error": "Version not found.", "code": "NOT_FOUND"}), 404

        restored_data = normalize_resume_schema(json.loads(ver["data_json"]))
        completion = compute_completion_pct(restored_data)
        now = utc_now_iso()
        conn.execute(
            """
            UPDATE resumes
            SET template = ?, data_json = ?, completion_pct = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (ver["template"], json.dumps(restored_data), completion, now, resume_id, user["id"]),
        )
        _save_version_snapshot(
            conn,
            resume_id,
            user["id"],
            f"Restored from v{ver['version_number']}",
            ver["template"],
            restored_data,
        )
        log_activity(conn, user["id"], "resume_updated", resume_id=resume_id, metadata={"restored_version": ver["version_number"]})
        row = conn.execute("SELECT * FROM resumes WHERE id = ?", (resume_id,)).fetchone()

    return jsonify({"resume": _serialize_resume_row(row)})


# ─────────────────────────────────────────────────────────────────────────────
# AI Features & Document Processing
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/parse", methods=["POST"])
@app.route("/api/parse", methods=["POST"])
@require_auth
@rate_limit(max_requests=5, window_seconds=60, scope="parse", daily_limit=20, daily_scope="ai_daily")
def parse_route():
    if "file" not in request.files:
        return jsonify({"error": "No PDF file was uploaded.", "code": "NO_FILE"}), 400
    user = g.current_user
    file_obj = request.files["file"]
    if not file_obj or not file_obj.filename:
        return jsonify({"error": "Choose a PDF file to upload.", "code": "NO_FILE"}), 400

    safe_filename = os.path.basename((file_obj.filename or "upload.pdf").replace("\\", "/"))[:120]
    try:
        parsed_data = extract_and_structure(file_obj)
    except (PDFValidationError, AIServiceError) as exc:
        if _should_notify(user, "operation_failures"):
            with db_session() as conn:
                create_notification(conn, user["id"], "error", "PDF Import Failed", exc.message)
        raise

    with db_session() as conn:
        log_activity(conn, user["id"], "pdf_parsed", metadata={"filename": safe_filename})
        if _should_notify(user, "ai_analysis_complete"):
            create_notification(
                conn,
                user["id"],
                "success",
                "Resume Parsed",
                f"Extracted structured sections from {file_obj.filename or 'your PDF'}.",
            )

    return jsonify({"data": parsed_data})


@app.route("/optimize", methods=["POST"])
@app.route("/api/optimize", methods=["POST"])
@require_auth
@rate_limit(max_requests=5, window_seconds=60, scope="optimize", daily_limit=20, daily_scope="ai_daily")
def optimize_route():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    parsed_resume = data.get("parsed_resume")
    if not isinstance(parsed_resume, dict):
        return jsonify({"error": "Valid resume data is required.", "code": "VALIDATION_ERROR"}), 400
    job_desc = data.get("job_description") or ""
    resume_id = data.get("resume_id")
    if not isinstance(job_desc, str):
        return jsonify({"error": "Job description must be text.", "code": "VALIDATION_ERROR"}), 400
    if len(job_desc) > 20000:
        return jsonify({"error": "Job description is too long (20,000 characters max).", "code": "VALIDATION_ERROR"}), 400
    with db_session() as conn:
        if not _owned_resume(conn, resume_id, user["id"]):
            return jsonify({"error": "Resume not found.", "code": "NOT_FOUND"}), 404

    optimized_data = optimize_resume_content(parsed_resume, job_desc)
    with db_session() as conn:
        log_activity(conn, user["id"], "ai_optimized", resume_id=resume_id, metadata={"mode": "full_reorder"})
        if _should_notify(user, "ai_analysis_complete"):
            create_notification(conn, user["id"], "success", "Resume Optimized", "AI optimization completed.")
    return jsonify({"data": optimized_data})


@app.route("/api/optimize/suggestions", methods=["POST"])
@require_auth
@rate_limit(max_requests=10, window_seconds=60, scope="optimize_suggestions", daily_limit=30, daily_scope="ai_daily")
def optimize_suggestions_route():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    resume_data = data.get("resume_data")
    if not isinstance(resume_data, dict):
        return jsonify({"error": "Resume data object is required.", "code": "VALIDATION_ERROR"}), 400
    job_desc = data.get("job_description") or ""
    resume_id = data.get("resume_id")
    if len(job_desc) > 20000:
        return jsonify({"error": "Job description is too long (20,000 characters max).", "code": "VALIDATION_ERROR"}), 400
    with db_session() as conn:
        if not _owned_resume(conn, resume_id, user["id"]):
            return jsonify({"error": "Resume not found.", "code": "NOT_FOUND"}), 404

    suggestions = generate_optimization_suggestions(resume_data, job_desc)
    with db_session() as conn:
        log_activity(
            conn,
            user["id"],
            "ai_optimized",
            resume_id=resume_id,
            metadata={
                "mode": "suggestions",
                "suggestion_count": len(suggestions.get("bullet_suggestions", [])),
            },
        )
        if _should_notify(user, "ai_analysis_complete"):
            create_notification(
                conn,
                user["id"],
                "success",
                "Optimization Suggestions Ready",
                f"Generated {len(suggestions.get('bullet_suggestions', []))} targeted improvements for your review.",
            )
    return jsonify({"suggestions": suggestions})


@app.route("/api/ai/assist", methods=["POST"])
@require_auth
@rate_limit(max_requests=10, window_seconds=60, scope="ai_assist", daily_limit=30, daily_scope="ai_daily")
def ai_assist_route():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    action = (data.get("action") or "rewrite").strip().lower()
    text = data.get("text") or ""
    section_type = (data.get("section_type") or "summary").strip()
    tone = (data.get("tone") or "executive").strip()
    resume_id = data.get("resume_id")

    if not isinstance(text, str) or not text.strip() or len(text) > 12000:
        return jsonify({"error": "Text must contain 1–12,000 characters.", "code": "VALIDATION_ERROR"}), 400
    if len(section_type) > 80 or len(tone) > 80:
        return jsonify({"error": "Section and tone values are too long.", "code": "VALIDATION_ERROR"}), 400
    if action not in ("rewrite", "shorten", "expand", "professional", "tone", "suggest"):
        return jsonify({"error": "Unsupported AI writing action.", "code": "VALIDATION_ERROR"}), 400

    with db_session() as conn:
        if not _owned_resume(conn, resume_id, user["id"]):
            return jsonify({"error": "Resume not found.", "code": "NOT_FOUND"}), 404

    try:
        result = ai_writing_assist(action, text, section_type=section_type, tone=tone)
    except ValueError as exc:
        return jsonify({"error": str(exc), "code": "VALIDATION_ERROR"}), 400

    with db_session() as conn:
        log_activity(conn, user["id"], "ai_assist", resume_id=resume_id, metadata={"action": action, "section": section_type})

    return jsonify(result)


@app.route("/analyze", methods=["POST"])
@app.route("/api/analyze", methods=["POST"])
@require_auth
@rate_limit(max_requests=5, window_seconds=60, scope="analyze", daily_limit=30, daily_scope="ai_daily")
def analyze_route():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    if "resume_data" not in data:
        return jsonify({"error": "resume_data is required.", "code": "VALIDATION_ERROR"}), 400

    job_desc = data.get("job_description") or ""
    if not isinstance(job_desc, str):
        return jsonify({"error": "Job description must be text.", "code": "VALIDATION_ERROR"}), 400
    job_title = (data.get("job_title") or "").strip()
    filename = data.get("filename") or "resume"
    resume_id = data.get("resume_id")
    if not isinstance(data["resume_data"], dict) or len(job_desc) > 20000 or len(job_title) > 140:
        return jsonify({"error": "Invalid resume data or oversized job description.", "code": "VALIDATION_ERROR"}), 400
    with db_session() as conn:
        if not _owned_resume(conn, resume_id, user["id"]):
            return jsonify({"error": "Resume not found.", "code": "NOT_FOUND"}), 404

    match_results = calculate_match(data["resume_data"], job_desc, filename, job_title=job_title)
    ats_score = match_results.get("ats_score", match_results.get("score", 0))
    jd_match_score = match_results.get("jd_match_score")
    headline_score = jd_match_score if jd_match_score is not None else ats_score
    analysis_id = str(uuid.uuid4())
    now = utc_now_iso()

    with db_session() as conn:
        if resume_id:
            conn.execute(
                "UPDATE resumes SET last_ats_score = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                (headline_score, now, resume_id, user["id"]),
            )
        conn.execute(
            """
            INSERT INTO analysis_runs (
                id, user_id, resume_id, resume_label, job_title, job_description_excerpt,
                ats_score, jd_match_score, keyword_coverage_pct, result_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                analysis_id,
                user["id"],
                resume_id,
                str(filename)[:120],
                (match_results.get("job_title") or job_title or "")[:140],
                job_desc.strip()[:280],
                int(ats_score),
                int(jd_match_score) if jd_match_score is not None else None,
                match_results.get("keyword_coverage_pct"),
                json.dumps(match_results),
                now,
            ),
        )
        log_activity(
            conn,
            user["id"],
            "jd_matched" if match_results.get("mode") == "jd_match" else "ats_analyzed",
            resume_id=resume_id,
            score=headline_score,
            metadata={
                "analysis_id": analysis_id,
                "role_focus": match_results.get("job_title") or filename,
                "ats_score": ats_score,
                "jd_match_score": jd_match_score,
                "coverage_pct": match_results.get("keyword_coverage_pct"),
                "missing_skills": match_results.get("missing_skills", [])[:10],
                "violations": match_results.get("rule_violations", [])[:8],
                "recommendations": match_results.get("recommendations", [])[:4],
            },
        )
        if _should_notify(user, "ai_analysis_complete"):
            create_notification(
                conn,
                user["id"],
                "success",
                "Analysis Completed",
                f"ATS: {ats_score}%" + (f" · JD Match: {jd_match_score}%" if jd_match_score is not None else "") + f" ({match_results.get('job_title') or filename}).",
            )

    match_results["analysis_id"] = analysis_id
    match_results["created_at"] = now
    return jsonify(match_results)


@app.route("/generate", methods=["POST"])
@app.route("/api/generate", methods=["POST"])
@require_auth
@rate_limit(max_requests=10, window_seconds=60, scope="generate_pdf")
def generate_route():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid resume payload.", "code": "VALIDATION_ERROR"}), 400

    resume_id = data.get("resume_id")
    with db_session() as conn:
        if not _owned_resume(conn, resume_id, user["id"]):
            return jsonify({"error": "Resume not found.", "code": "NOT_FOUND"}), 404
    normalized = normalize_resume_schema(data)
    normalized["template"] = str(data.get("template") or "classic").lower()
    if normalized["template"] not in ALLOWED_TEMPLATES:
        normalized["template"] = "classic"

    pdf_bytes, engine = generate_latex_bytes(normalized)
    safe_title = "".join(c for c in (normalized.get("name") or "ReZoom_Resume") if c.isalnum() or c in (" ", "_", "-")).strip().replace(" ", "_") or "ReZoom_Resume"

    with db_session() as conn:
        log_activity(conn, user["id"], "pdf_exported", resume_id=resume_id, metadata={"template": normalized["template"], "engine": engine})
        if _should_notify(user, "resume_generated"):
            create_notification(
                conn,
                user["id"],
                "success",
                "PDF Export Ready",
                f"Generated {safe_title}.pdf using the {normalized['template'].title()} template.",
            )

    resp = send_file(
        BytesIO(pdf_bytes),
        as_attachment=True,
        download_name=f"{safe_title}.pdf",
        mimetype="application/pdf",
    )
    resp.headers["X-PDF-Engine"] = engine
    return resp


@app.route("/api/export/docx", methods=["POST"])
@require_auth
@rate_limit(max_requests=10, window_seconds=60, scope="generate_docx")
def export_docx_route():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid resume payload.", "code": "VALIDATION_ERROR"}), 400

    resume_id = data.get("resume_id")
    with db_session() as conn:
        if not _owned_resume(conn, resume_id, user["id"]):
            return jsonify({"error": "Resume not found.", "code": "NOT_FOUND"}), 404

    normalized = normalize_resume_schema(data)
    normalized["template"] = str(data.get("template") or "classic").strip().lower()
    if normalized["template"] not in ALLOWED_TEMPLATES:
        normalized["template"] = "classic"
    docx_bytes = generate_docx_bytes(normalized)
    safe_title = "".join(c for c in (normalized.get("name") or "ReZoom_Resume") if c.isalnum() or c in (" ", "_", "-")).strip().replace(" ", "_") or "ReZoom_Resume"

    with db_session() as conn:
        log_activity(conn, user["id"], "docx_exported", resume_id=resume_id, metadata={"title": safe_title})
        if _should_notify(user, "resume_generated"):
            create_notification(
                conn,
                user["id"],
                "success",
                "DOCX Export Ready",
                f"Generated {safe_title}.docx.",
            )

    return send_file(
        BytesIO(docx_bytes),
        as_attachment=True,
        download_name=f"{safe_title}.docx",
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


# ─────────────────────────────────────────────────────────────────────────────
# Personal Analysis History, Overview Feed, Consented Platform Insights & Notifications
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/analyses", methods=["GET"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def list_analyses():
    user = g.current_user
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT id, resume_id, resume_label, job_title, job_description_excerpt,
                   ats_score, jd_match_score, keyword_coverage_pct, result_json, created_at
            FROM analysis_runs
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT 40
            """,
            (user["id"],),
        ).fetchall()

    items = []
    for r in rows:
        try:
            result = json.loads(r["result_json"])
        except Exception:
            result = {}
        items.append(
            {
                "id": r["id"],
                "resume_id": r["resume_id"],
                "resume_label": r["resume_label"],
                "job_title": r["job_title"],
                "job_description_excerpt": r["job_description_excerpt"],
                "ats_score": r["ats_score"],
                "jd_match_score": r["jd_match_score"],
                "keyword_coverage_pct": r["keyword_coverage_pct"],
                "created_at": r["created_at"],
                "result": result,
            }
        )
    return jsonify({"analyses": items})


@app.route("/api/analyses/<analysis_id>", methods=["DELETE"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def delete_analysis(analysis_id: str):
    user = g.current_user
    with db_session() as conn:
        cur = conn.execute("DELETE FROM analysis_runs WHERE id = ? AND user_id = ?", (analysis_id, user["id"]))
        if cur.rowcount == 0:
            return jsonify({"error": "Analysis record not found.", "code": "NOT_FOUND"}), 404
    return jsonify({"ok": True})


@app.route("/api/platform-insights", methods=["GET"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def get_platform_insights():
    """
    Aggregated, anonymised platform-level insights computed ONLY from users who
    explicitly opted in via preferences.share_anonymized_analytics = True.
    Never returns individual user IDs, resume content, names, or emails.
    """
    user = g.current_user
    current_consented = bool((user.get("preferences") or {}).get("share_anonymized_analytics", False))

    with db_session() as conn:
        user_rows = conn.execute("SELECT id, preferences_json FROM users").fetchall()
        consented_user_ids = []
        for u in user_rows:
            try:
                prefs = json.loads(u["preferences_json"] or "{}")
            except Exception:
                prefs = {}
            if prefs.get("share_anonymized_analytics") is True:
                consented_user_ids.append(u["id"])

        if not consented_user_ids:
            return jsonify(
                {
                    "current_user_consented": current_consented,
                    "consented_analyses_count": 0,
                    "average_ats_score": None,
                    "average_jd_match_score": None,
                    "most_frequently_missing_skills": [],
                    "most_common_weaknesses": [],
                    "skill_demand": [],
                    "score_distribution": [],
                    "compatibility_trend": [],
                }
            )

        placeholders = ",".join("?" for _ in consented_user_ids)
        rows = conn.execute(
            f"""
            SELECT ats_score, jd_match_score, result_json, created_at
            FROM analysis_runs
            WHERE user_id IN ({placeholders})
            ORDER BY created_at ASC
            """,
            consented_user_ids,
        ).fetchall()

    if not rows:
        return jsonify(
            {
                "current_user_consented": current_consented,
                "consented_analyses_count": 0,
                "average_ats_score": None,
                "average_jd_match_score": None,
                "most_frequently_missing_skills": [],
                "most_common_weaknesses": [],
                "skill_demand": [],
                "score_distribution": [],
                "compatibility_trend": [],
            }
        )

    ats_scores = [int(r["ats_score"]) for r in rows if r["ats_score"] is not None]
    jd_scores = [int(r["jd_match_score"]) for r in rows if r["jd_match_score"] is not None]

    missing_counter: Counter = Counter()
    weakness_counter: Counter = Counter()
    demand_counter: Counter = Counter()
    buckets = {"0–39%": 0, "40–59%": 0, "60–79%": 0, "80–100%": 0}
    by_day: dict[str, list[int]] = {}

    for r in rows:
        primary_score = r["jd_match_score"] if r["jd_match_score"] is not None else r["ats_score"]
        if primary_score < 40:
            buckets["0–39%"] += 1
        elif primary_score < 60:
            buckets["40–59%"] += 1
        elif primary_score < 80:
            buckets["60–79%"] += 1
        else:
            buckets["80–100%"] += 1

        day = r["created_at"][:10]
        by_day.setdefault(day, []).append(int(primary_score))

        try:
            res = json.loads(r["result_json"] or "{}")
        except Exception:
            res = {}

        for sk in res.get("missing_skills") or []:
            missing_counter[str(sk)] += 1
        for sk in res.get("required_skills") or []:
            demand_counter[str(sk)] += 1
        for wk in res.get("weak_sections") or []:
            if isinstance(wk, dict) and wk.get("section"):
                weakness_counter[str(wk["section"])] += 1
        for fmt in res.get("formatting_issues") or []:
            weakness_counter[str(fmt)] += 1

    trend = []
    if len(by_day) >= 2:
        trend = [
            {"date": day, "avg_score": round(sum(vals) / len(vals)), "count": len(vals)}
            for day, vals in sorted(by_day.items())[-14:]
        ]

    return jsonify(
        {
            "current_user_consented": current_consented,
            "consented_analyses_count": len(rows),
            "average_ats_score": round(sum(ats_scores) / len(ats_scores)) if ats_scores else None,
            "average_jd_match_score": round(sum(jd_scores) / len(jd_scores)) if jd_scores else None,
            "most_frequently_missing_skills": [{"skill": k, "count": v} for k, v in missing_counter.most_common(8)],
            "most_common_weaknesses": [{"issue": k, "count": v} for k, v in weakness_counter.most_common(8)],
            "skill_demand": [{"skill": k, "count": v} for k, v in demand_counter.most_common(8)],
            "score_distribution": [{"band": k, "count": v} for k, v in buckets.items()],
            "compatibility_trend": trend,
        }
    )


@app.route("/api/analytics", methods=["GET"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def get_analytics():
    """Personal analysis summary & activity feed for the authenticated user's Overview."""
    user = g.current_user
    with db_session() as conn:
        analyses = conn.execute(
            """
            SELECT id, resume_id, resume_label, job_title, ats_score, jd_match_score, keyword_coverage_pct, result_json, created_at
            FROM analysis_runs
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT 20
            """,
            (user["id"],),
        ).fetchall()
        events = conn.execute(
            """
            SELECT id, resume_id, event_type, score, metadata_json, created_at
            FROM activity_events
            WHERE user_id = ? AND event_type IN ('ats_analyzed', 'jd_matched', 'ai_optimized', 'pdf_parsed')
            ORDER BY created_at DESC
            LIMIT 12
            """,
            (user["id"],),
        ).fetchall()

    recent_analyses = []
    recommendations_feed: list[str] = []
    for a in analyses:
        try:
            res = json.loads(a["result_json"] or "{}")
        except Exception:
            res = {}
        for rec in res.get("recommendations") or []:
            if rec not in recommendations_feed:
                recommendations_feed.append(rec)
        recent_analyses.append(
            {
                "id": a["id"],
                "resume_id": a["resume_id"],
                "resume_label": a["resume_label"],
                "job_title": a["job_title"] or a["resume_label"],
                "ats_score": a["ats_score"],
                "jd_match_score": a["jd_match_score"],
                "keyword_coverage_pct": a["keyword_coverage_pct"],
                "created_at": a["created_at"],
            }
        )

    recent_events = []
    for ev in events:
        try:
            meta = json.loads(ev["metadata_json"] or "{}")
        except Exception:
            meta = {}
        recent_events.append(
            {
                "id": ev["id"],
                "event_type": ev["event_type"],
                "score": ev["score"],
                "metadata": meta,
                "created_at": ev["created_at"],
            }
        )

    return jsonify(
        {
            "recent_analyses": recent_analyses,
            "recent_recommendations": recommendations_feed[:5],
            "recent_activity": recent_events,
        }
    )


@app.route("/api/notifications", methods=["GET"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def list_notifications():
    user = g.current_user
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM notifications WHERE user_id = ? ORDER BY created_at DESC LIMIT 30",
            (user["id"],),
        ).fetchall()
    notifs = [dict(r) for r in rows]
    unread = sum(1 for n in notifs if not n["read_at"])
    return jsonify({"notifications": notifs, "unread_count": unread})


@app.route("/api/notifications/read-all", methods=["POST"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def mark_all_notifications_read():
    user = g.current_user
    with db_session() as conn:
        conn.execute(
            "UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL",
            (utc_now_iso(), user["id"]),
        )
    return jsonify({"ok": True})


@app.route("/api/notifications/<notif_id>/read", methods=["POST"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def mark_notification_read(notif_id: str):
    user = g.current_user
    with db_session() as conn:
        conn.execute(
            "UPDATE notifications SET read_at = ? WHERE id = ? AND user_id = ?",
            (utc_now_iso(), notif_id, user["id"]),
        )
    return jsonify({"ok": True})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="127.0.0.1", port=port, debug=debug)
