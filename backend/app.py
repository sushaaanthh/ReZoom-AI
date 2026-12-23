"""
ReZoom AI — Flask Application & API Server
"""

from collections import Counter
from io import BytesIO
import json
import logging
import os
import tempfile
import uuid

from flask import Flask, g, jsonify, request, send_file, send_from_directory
from flask_cors import CORS

from auth import auth_bp, get_current_user, require_auth
from config import (
    ALLOWED_TEMPLATES,
    FRONTEND_DIR,
    MAX_UPLOAD_BYTES,
    get_cors_origins,
    get_groq_model,
    get_secret_key,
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

app = Flask(__name__, static_folder=FRONTEND_DIR, static_url_path="")
app.secret_key = get_secret_key()
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES

CORS(
    app,
    origins=get_cors_origins(),
    supports_credentials=True,
    allow_headers=["Content-Type", "Authorization"],
)

init_db()
app.register_blueprint(auth_bp)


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
    if request.path.startswith("/api/"):
        return jsonify({"error": "Endpoint not found.", "code": "NOT_FOUND"}), 404
    return send_from_directory(app.static_folder, "index.html"), 404


# ─────────────────────────────────────────────────────────────────────────────
# Static Frontend Routes
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/")
def serve_index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/dashboard.html")
def serve_dashboard():
    return send_from_directory(app.static_folder, "dashboard.html")


# ─────────────────────────────────────────────────────────────────────────────
# Health & Diagnostics
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/health", methods=["GET"])
@app.route("/health", methods=["GET"])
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
def ai_health_check():
    force = request.args.get("live", "").lower() in ("1", "true")
    result = check_ai_health(force_live=force)
    return jsonify(result), (200 if result["available"] else 503)


# ─────────────────────────────────────────────────────────────────────────────
# Resume Management & Version History
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/resumes", methods=["GET"])
@require_auth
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
def delete_resume(resume_id: str):
    user = g.current_user
    with db_session() as conn:
        cur = conn.execute("DELETE FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user["id"]))
        if cur.rowcount == 0:
            return jsonify({"error": "Resume not found.", "code": "NOT_FOUND"}), 404
    return jsonify({"ok": True})


@app.route("/api/resumes/<resume_id>/duplicate", methods=["POST"])
@require_auth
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
@rate_limit(max_requests=20, window_seconds=60, scope="parse")
def parse_route():
    if "file" not in request.files:
        return jsonify({"error": "No PDF file was uploaded.", "code": "NO_FILE"}), 400
    user = g.current_user
    file_obj = request.files["file"]

    try:
        parsed_data = extract_and_structure(file_obj)
    except (PDFValidationError, AIServiceError) as exc:
        if _should_notify(user, "operation_failures"):
            with db_session() as conn:
                create_notification(conn, user["id"], "error", "PDF Import Failed", exc.message)
        raise

    with db_session() as conn:
        log_activity(conn, user["id"], "pdf_parsed", metadata={"filename": file_obj.filename or "upload.pdf"})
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
@rate_limit(max_requests=20, window_seconds=60, scope="optimize")
def optimize_route():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    parsed_resume = data.get("parsed_resume")
    if not isinstance(parsed_resume, dict):
        return jsonify({"error": "Valid resume data is required.", "code": "VALIDATION_ERROR"}), 400
    job_desc = data.get("job_description") or ""
    resume_id = data.get("resume_id")

    optimized_data = optimize_resume_content(parsed_resume, job_desc)
    with db_session() as conn:
        log_activity(conn, user["id"], "ai_optimized", resume_id=resume_id, metadata={"mode": "full_reorder"})
        if _should_notify(user, "ai_analysis_complete"):
            create_notification(conn, user["id"], "success", "Resume Optimized", "AI optimization completed.")
    return jsonify({"data": optimized_data})


@app.route("/api/optimize/suggestions", methods=["POST"])
@require_auth
@rate_limit(max_requests=20, window_seconds=60, scope="optimize_suggestions")
def optimize_suggestions_route():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    resume_data = data.get("resume_data")
    if not isinstance(resume_data, dict):
        return jsonify({"error": "Resume data object is required.", "code": "VALIDATION_ERROR"}), 400
    job_desc = data.get("job_description") or ""
    resume_id = data.get("resume_id")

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
@rate_limit(max_requests=30, window_seconds=60, scope="ai_assist")
def ai_assist_route():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    action = (data.get("action") or "rewrite").strip().lower()
    text = data.get("text") or ""
    section_type = (data.get("section_type") or "summary").strip()
    tone = (data.get("tone") or "executive").strip()
    resume_id = data.get("resume_id")

    if action not in ("rewrite", "shorten", "expand", "professional", "tone", "suggest"):
        return jsonify({"error": "Unsupported AI writing action.", "code": "VALIDATION_ERROR"}), 400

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
@rate_limit(max_requests=25, window_seconds=60, scope="analyze")
def analyze_route():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    if "resume_data" not in data:
        return jsonify({"error": "resume_data is required.", "code": "VALIDATION_ERROR"}), 400

    job_desc = data.get("job_description") or ""
    filename = data.get("filename") or "resume"
    resume_id = data.get("resume_id")
    mode = (data.get("mode") or ("jd_match" if len(job_desc.strip()) >= 15 else "ats_audit")).strip()

    match_results = calculate_match(data["resume_data"], job_desc, filename)
    score = match_results.get("score")

    with db_session() as conn:
        if resume_id:
            conn.execute(
                "UPDATE resumes SET last_ats_score = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                (score, utc_now_iso(), resume_id, user["id"]),
            )
        log_activity(
            conn,
            user["id"],
            "jd_matched" if mode == "jd_match" or match_results.get("mode") == "jd_match" else "ats_analyzed",
            resume_id=resume_id,
            score=score,
            metadata={
                "role_focus": match_results.get("role_focus") or filename,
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
                "ATS Analysis Completed",
                f"Estimated compatibility score: {score}% for {match_results.get('role_focus') or filename}.",
            )

    return jsonify(match_results)


@app.route("/generate", methods=["POST"])
@app.route("/api/generate", methods=["POST"])
@require_auth
@rate_limit(max_requests=25, window_seconds=60, scope="generate_pdf")
def generate_route():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid resume payload.", "code": "VALIDATION_ERROR"}), 400

    resume_id = data.get("resume_id")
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
@rate_limit(max_requests=25, window_seconds=60, scope="generate_docx")
def export_docx_route():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid resume payload.", "code": "VALIDATION_ERROR"}), 400

    resume_id = data.get("resume_id")
    normalized = normalize_resume_schema(data)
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
# Analytics & Notifications (Real User Data Only)
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/analytics", methods=["GET"])
@require_auth
def get_analytics():
    user = g.current_user
    with db_session() as conn:
        resumes = conn.execute(
            "SELECT id, title, template, status, completion_pct, last_ats_score, created_at, updated_at FROM resumes WHERE user_id = ? ORDER BY updated_at DESC",
            (user["id"],),
        ).fetchall()
        events = conn.execute(
            "SELECT id, resume_id, event_type, score, metadata_json, created_at FROM activity_events WHERE user_id = ? ORDER BY created_at ASC",
            (user["id"],),
        ).fetchall()

    resume_list = [dict(r) for r in resumes]
    scored_resumes = [r["last_ats_score"] for r in resume_list if r["last_ats_score"] is not None]
    avg_ats_score = round(sum(scored_resumes) / len(scored_resumes)) if scored_resumes else None
    avg_completion = round(sum(r["completion_pct"] for r in resume_list) / len(resume_list)) if resume_list else 0

    ats_history = []
    jd_matches = []
    weakness_counter: Counter = Counter()
    recommendations_feed: list[str] = []
    activity_by_day: Counter = Counter()
    optimizations_count = 0
    exports_count = 0

    for ev in events:
        day = ev["created_at"][:10]
        activity_by_day[day] += 1
        try:
            meta = json.loads(ev["metadata_json"] or "{}")
        except Exception:
            meta = {}

        etype = ev["event_type"]
        if etype in ("ats_analyzed", "jd_matched") and ev["score"] is not None:
            ats_history.append(
                {
                    "id": ev["id"],
                    "resume_id": ev["resume_id"],
                    "date": ev["created_at"],
                    "score": ev["score"],
                    "type": etype,
                    "label": meta.get("role_focus") or "ATS Scan",
                    "coverage_pct": meta.get("coverage_pct"),
                }
            )
            for v in meta.get("violations") or []:
                weakness_counter[v] += 1
            for rec in meta.get("recommendations") or []:
                if rec not in recommendations_feed:
                    recommendations_feed.append(rec)

        if etype == "jd_matched":
            jd_matches.append(
                {
                    "id": ev["id"],
                    "resume_id": ev["resume_id"],
                    "role": meta.get("role_focus") or "Job Match",
                    "score": ev["score"],
                    "coverage_pct": meta.get("coverage_pct"),
                    "missing_skills": meta.get("missing_skills") or [],
                    "date": ev["created_at"],
                }
            )
        if etype == "ai_optimized":
            optimizations_count += 1
        if etype in ("pdf_exported", "docx_exported"):
            exports_count += 1

    recent_events = []
    for ev in reversed(events[-20:]):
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
            "summary": {
                "total_resumes": len(resume_list),
                "active_resumes": sum(1 for r in resume_list if r["status"] == "active"),
                "optimizations_count": optimizations_count,
                "exports_count": exports_count,
                "analyses_count": len(ats_history),
                "average_ats_score": avg_ats_score,
                "average_completion_pct": avg_completion,
            },
            "ats_history": ats_history,
            "jd_match_history": list(reversed(jd_matches)),
            "frequent_weaknesses": [
                {"issue": issue, "count": count} for issue, count in weakness_counter.most_common(6)
            ],
            "recent_recommendations": recommendations_feed[:5],
            "activity_trend": [
                {"date": day, "count": count} for day, count in sorted(activity_by_day.items())[-14:]
            ],
            "resume_completion": [
                {"id": r["id"], "title": r["title"], "completion_pct": r["completion_pct"], "last_ats_score": r["last_ats_score"]}
                for r in resume_list
            ],
            "recent_activity": recent_events,
        }
    )


@app.route("/api/notifications", methods=["GET"])
@require_auth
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
