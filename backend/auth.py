"""
Authentication, user isolation, and account management routes for ReZoom AI.
"""

from datetime import datetime, timedelta, timezone
from functools import wraps
import hashlib
import json
import logging
import os
import re
import secrets
import smtplib
from email.message import EmailMessage
import uuid

from flask import Blueprint, g, jsonify, make_response, request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

from config import TOKEN_TTL_SECONDS, get_secret_key
from db import create_notification, db_session, log_activity, utc_now_iso
from rate_limiter import rate_limit

logger = logging.getLogger("rezoom.auth")

auth_bp = Blueprint("auth", __name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
AVATAR_DATA_RE = re.compile(r"^data:image/(png|jpeg|jpg|webp);base64,[A-Za-z0-9+/=]+$")
COOKIE_NAME = "rezoom_session"

DEFAULT_PREFS = {
    "default_template": "classic",
    "paper_size": "a4",
    "theme": "light",
    "reduced_motion": False,
    "share_anonymized_analytics": False,
}

DEFAULT_NOTIF_PREFS = {
    "resume_generated": True,
    "ai_analysis_complete": True,
    "operation_failures": True,
    "account_updates": True,
}


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_secret_key(), salt="rezoom-auth-v1")


def issue_token(user_id: str) -> str:
    session_id = str(uuid.uuid4())
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=TOKEN_TTL_SECONDS)
    with db_session() as conn:
        conn.execute(
            "INSERT INTO auth_sessions (id, user_id, expires_at) VALUES (?, ?, ?)",
            (session_id, user_id, expires_at.isoformat()),
        )
    return _serializer().dumps({"uid": user_id, "sid": session_id})


def verify_token(token: str) -> str | None:
    if not token:
        return None
    try:
        payload = _serializer().loads(token, max_age=TOKEN_TTL_SECONDS)
        user_id, session_id = payload.get("uid"), payload.get("sid")
        if not user_id or not session_id:
            return None
        with db_session() as conn:
            active = conn.execute(
                "SELECT id FROM auth_sessions WHERE id = ? AND user_id = ? AND revoked_at IS NULL AND expires_at > NOW()",
                (session_id, user_id),
            ).fetchone()
        return user_id if active else None
    except (BadSignature, SignatureExpired):
        return None


def _extract_token_from_request() -> str | None:
    auth_header = request.headers.get("Authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    cookie_val = request.cookies.get(COOKIE_NAME)
    if cookie_val:
        return cookie_val.strip()
    return None


def _serialize_user(row) -> dict:
    prefs = DEFAULT_PREFS.copy()
    notif_prefs = DEFAULT_NOTIF_PREFS.copy()
    try:
        prefs.update(json.loads(row["preferences_json"] or "{}"))
    except Exception:
        pass
    try:
        notif_prefs.update(json.loads(row["notification_prefs_json"] or "{}"))
    except Exception:
        pass
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "is_guest": bool(row["is_guest"]),
        "avatar_url": row["avatar_url"] or "",
        "preferences": prefs,
        "notification_preferences": notif_prefs,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def get_current_user():
    token = _extract_token_from_request()
    user_id = verify_token(token)
    if not user_id:
        return None
    with db_session() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _serialize_user(row) if row else None


def require_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user:
            return (
                jsonify(
                    {
                        "error": "Authentication required. Please sign in to continue.",
                        "code": "UNAUTHORIZED",
                    }
                ),
                401,
            )
        g.current_user = user
        return fn(*args, **kwargs)

    return wrapper


def _auth_response(user: dict, token: str, status: int = 200):
    resp = make_response(jsonify({"user": user, "token": token}), status)
    is_secure = request.is_secure or os.getenv("COOKIE_SECURE", "").lower() == "true"
    resp.set_cookie(
        COOKIE_NAME,
        token,
        max_age=TOKEN_TTL_SECONDS,
        httponly=True,
        samesite="Lax",
        secure=is_secure,
        path="/",
    )
    return resp


@auth_bp.route("/api/auth/register", methods=["POST"])
@rate_limit(max_requests=5, window_seconds=600, scope="auth_register", identity_field="email")
def register():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if len(name) < 2 or len(name) > 80:
        return jsonify({"error": "Name must be between 2 and 80 characters.", "code": "VALIDATION_ERROR"}), 400
    if not EMAIL_RE.match(email):
        return jsonify({"error": "Please enter a valid email address.", "code": "VALIDATION_ERROR"}), 400
    if len(password) < 12 or len(password) > 128:
        return jsonify({"error": "Password must be at least 8 characters long.", "code": "VALIDATION_ERROR"}), 400

    now = utc_now_iso()
    user_id = str(uuid.uuid4())
    pw_hash = generate_password_hash(password)

    with db_session() as conn:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            return jsonify({"error": "An account with this email already exists.", "code": "EMAIL_EXISTS"}), 409

        conn.execute(
            """
            INSERT INTO users (id, name, email, password_hash, is_guest, avatar_url, preferences_json, notification_prefs_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, 0, '', ?, ?, ?, ?)
            """,
            (
                user_id,
                name,
                email,
                pw_hash,
                json.dumps(DEFAULT_PREFS),
                json.dumps(DEFAULT_NOTIF_PREFS),
                now,
                now,
            ),
        )
        create_notification(
            conn,
            user_id,
            "info",
            "Welcome to ReZoom AI",
            "Your Career Studio workspace is ready. Create a resume or import an existing PDF to begin.",
        )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

    token = issue_token(user_id)
    logger.info("Registered new user account (%s)", user_id[:8])
    return _auth_response(_serialize_user(row), token, status=201)


@auth_bp.route("/api/auth/login", methods=["POST"])
@rate_limit(max_requests=10, window_seconds=300, scope="auth_login", identity_field="email")
_DUMMY_PASSWORD_HASH = generate_password_hash("rezoom-invalid-login-timing-sentinel")

def login():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"error": "Email and password are required.", "code": "VALIDATION_ERROR"}), 400

    with db_session() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        stored_hash = row["password_hash"] if row else _DUMMY_PASSWORD_HASH
        password_ok = check_password_hash(stored_hash, password)
        if not row or not password_ok:
            return jsonify({"error": "Invalid email or password.", "code": "INVALID_CREDENTIALS"}), 401
        user = _serialize_user(row)

    token = issue_token(user["id"])
    return _auth_response(user, token)


@auth_bp.route("/api/auth/guest", methods=["POST"])
@rate_limit(max_requests=10, window_seconds=300, scope="auth_guest")
def guest_session():
    """Provision a real isolated guest workspace in SQLite without fabricated metrics."""
    user_id = str(uuid.uuid4())
    short_id = user_id[:8]
    now = utc_now_iso()
    email = f"guest-{short_id}@workspace.local"
    pw_hash = generate_password_hash(secrets.token_urlsafe(24))

    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO users (id, name, email, password_hash, is_guest, avatar_url, preferences_json, notification_prefs_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, 1, '', ?, ?, ?, ?)
            """,
            (
                user_id,
                "Guest Studio",
                email,
                pw_hash,
                json.dumps(DEFAULT_PREFS),
                json.dumps(DEFAULT_NOTIF_PREFS),
                now,
                now,
            ),
        )
        create_notification(
            conn,
            user_id,
            "info",
            "Guest Workspace Active",
            "You are working in an isolated local workspace. You can create an account in Settings anytime.",
        )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

    token = issue_token(user_id)
    return _auth_response(_serialize_user(row), token, status=201)


@auth_bp.route("/api/auth/logout", methods=["POST"])
def logout():
    token = _extract_token_from_request()
    if token:
        try:
            payload = _serializer().loads(token, max_age=TOKEN_TTL_SECONDS)
            session_id = payload.get("sid")
            if session_id:
                with db_session() as conn:
                    conn.execute(
                        "UPDATE auth_sessions SET revoked_at = NOW() WHERE id = ? AND revoked_at IS NULL",
                        (session_id,),
                    )
        except (BadSignature, SignatureExpired):
            pass
    resp = make_response(jsonify({"ok": True}))
    resp.delete_cookie(COOKIE_NAME, path="/")
    return resp


@auth_bp.route("/api/auth/me", methods=["GET"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def me():
    return jsonify({"user": g.current_user})


def _send_reset_email(recipient: str, reset_token: str) -> bool:
    smtp_host = os.getenv("SMTP_HOST", "").strip()
    if not smtp_host:
        return False
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_pass = os.getenv("SMTP_PASS", "").strip()
    smtp_from = os.getenv("SMTP_FROM", smtp_user or "noreply@rezoom.ai").strip()
    app_url = os.getenv("APP_PUBLIC_URL", request.host_url.rstrip("/"))
    reset_link = f"{app_url}/dashboard.html?reset_token={reset_token}"

    msg = EmailMessage()
    msg["Subject"] = "ReZoom AI — Password Reset Request"
    msg["From"] = smtp_from
    msg["To"] = recipient
    msg.set_content(
        f"You requested a password reset for your ReZoom AI account.\n\n"
        f"Use this reset link (valid for 30 minutes):\n{reset_link}\n\n"
        f"Or enter this reset token manually: {reset_token}\n\n"
        f"If you did not request this, you can safely ignore this email."
    )
    with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
        server.starttls()
        if smtp_user and smtp_pass:
            server.login(smtp_user, smtp_pass)
        server.send_message(msg)
    return True


@auth_bp.route("/api/auth/forgot-password", methods=["POST"])
@rate_limit(max_requests=3, window_seconds=900, scope="auth_forgot", identity_field="email")
def forgot_password():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    if not EMAIL_RE.match(email):
        return jsonify({"error": "Please enter a valid email address.", "code": "VALIDATION_ERROR"}), 400

    with db_session() as conn:
        user = conn.execute("SELECT id, email, is_guest FROM users WHERE email = ?", (email,)).fetchone()
        if not user or user["is_guest"]:
            return jsonify({
                "ok": True,
                "message": "If an account exists for that email, reset instructions have been processed.",
            })

        raw_token = secrets.token_urlsafe(24)
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        now_dt = datetime.now(timezone.utc)
        expires_dt = now_dt + timedelta(minutes=30)

        conn.execute(
            """
            INSERT INTO password_resets (id, user_id, token_hash, expires_at, used_at, created_at)
            VALUES (?, ?, ?, ?, NULL, ?)
            """,
            (
                str(uuid.uuid4()),
                user["id"],
                token_hash,
                expires_dt.replace(microsecond=0).isoformat(),
                now_dt.replace(microsecond=0).isoformat(),
            ),
        )

    smtp_sent = False
    try:
        smtp_sent = _send_reset_email(email, raw_token)
    except Exception as exc:
        logger.warning("SMTP password reset delivery failed: %s", type(exc).__name__)
        return jsonify(
            {
                "error": "Email delivery is currently unavailable. Please contact support or verify SMTP settings.",
                "code": "EMAIL_DELIVERY_FAILED",
            }
        ), 503

    if smtp_sent:
        return jsonify(
            {
                "ok": True,
                "email_sent": True,
                "message": "Password reset instructions have been sent to your email address.",
            }
        )

    # Honest local/non-SMTP mode: never pretend email was sent
    is_local = request.host.startswith("127.0.0.1") or request.host.startswith("localhost")
    payload = {
        "ok": True,
        "email_sent": False,
        "smtp_configured": False,
        "message": (
            "SMTP email delivery is not configured on this server. "
            + ("Use the local verification token below to reset your password." if is_local else "Contact your administrator to configure SMTP.")
        ),
    }
    if is_local and os.getenv("ALLOW_LOCAL_RESET_TOKEN", "").lower() == "true":
        payload["local_reset_token"] = raw_token
    return jsonify(payload)


@auth_bp.route("/api/auth/reset-password", methods=["POST"])
@rate_limit(max_requests=5, window_seconds=900, scope="auth_reset")
def reset_password():
    data = request.get_json(silent=True) or {}
    raw_token = (data.get("token") or "").strip()
    new_password = data.get("new_password") or ""

    if not raw_token:
        return jsonify({"error": "Reset token is required.", "code": "VALIDATION_ERROR"}), 400
    if len(new_password) < 12 or len(new_password) > 128:
        return jsonify({"error": "New password must be between 12 and 128 characters.", "code": "VALIDATION_ERROR"}), 400

    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now_iso = utc_now_iso()

    with db_session() as conn:
        row = conn.execute(
            """
            SELECT * FROM password_resets
            WHERE token_hash = ? AND used_at IS NULL
            ORDER BY created_at DESC LIMIT 1 FOR UPDATE
            """,
            (token_hash,),
        ).fetchone()

        if not row or row["expires_at"] < now_iso:
            return jsonify({"error": "Reset token is invalid or has expired.", "code": "INVALID_TOKEN"}), 400

        conn.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            (generate_password_hash(new_password), now_iso, row["user_id"]),
        )
        conn.execute("UPDATE password_resets SET used_at = ? WHERE user_id = ? AND used_at IS NULL", (now_iso, row["user_id"]))
        conn.execute("UPDATE auth_sessions SET revoked_at = NOW() WHERE user_id = ? AND revoked_at IS NULL", (row["user_id"],))
        create_notification(
            conn,
            row["user_id"],
            "info",
            "Password Reset",
            "Your account password was successfully updated.",
        )

    return jsonify({"ok": True, "message": "Your password has been updated. You can now sign in."})


@auth_bp.route("/api/account/profile", methods=["PUT"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def update_profile():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    name = (data.get("name") if "name" in data else user["name"]).strip()
    email = (data.get("email") if "email" in data else user["email"]).strip().lower()
    avatar_url = data.get("avatar_url") if "avatar_url" in data else user["avatar_url"]
    password_for_upgrade = data.get("password") or ""

    if len(name) < 2 or len(name) > 80:
        return jsonify({"error": "Name must be between 2 and 80 characters.", "code": "VALIDATION_ERROR"}), 400
    if not EMAIL_RE.match(email):
        return jsonify({"error": "Please enter a valid email address.", "code": "VALIDATION_ERROR"}), 400

    if avatar_url:
        if len(avatar_url) > 700_000 or not AVATAR_DATA_RE.match(avatar_url):
            return jsonify(
                {"error": "Profile image must be a PNG, JPEG, or WebP under 500 KB.", "code": "VALIDATION_ERROR"}
            ), 400

    now = utc_now_iso()
    with db_session() as conn:
        dup = conn.execute(
            "SELECT id FROM users WHERE email = ? AND id != ?",
            (email, user["id"]),
        ).fetchone()
        if dup:
            return jsonify({"error": "That email address is already in use.", "code": "EMAIL_EXISTS"}), 409

        if user["is_guest"] and email != user["email"]:
            if len(password_for_upgrade) < 8:
                return jsonify(
                    {
                        "error": "To convert a guest workspace into a permanent account, provide a password (8+ chars).",
                        "code": "PASSWORD_REQUIRED",
                    }
                ), 400
            conn.execute(
                """
                UPDATE users
                SET name = ?, email = ?, password_hash = ?, is_guest = 0, avatar_url = ?, updated_at = ?
                WHERE id = ?
                """,
                (name, email, generate_password_hash(password_for_upgrade), avatar_url or "", now, user["id"]),
            )
        else:
            conn.execute(
                "UPDATE users SET name = ?, email = ?, avatar_url = ?, updated_at = ? WHERE id = ?",
                (name, email, avatar_url or "", now, user["id"]),
            )

        create_notification(conn, user["id"], "info", "Profile Updated", "Your profile details were saved.")
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()

    return jsonify({"user": _serialize_user(row)})


@auth_bp.route("/api/account/password", methods=["PUT"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def change_password():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    current_pw = data.get("current_password") or ""
    new_pw = data.get("new_password") or ""

    if len(new_pw) < 12 or len(new_pw) > 128:
        return jsonify({"error": "New password must be at least 8 characters.", "code": "VALIDATION_ERROR"}), 400

    with db_session() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
        if not user["is_guest"] and not check_password_hash(row["password_hash"], current_pw):
            return jsonify({"error": "Current password is incorrect.", "code": "INVALID_CREDENTIALS"}), 401
        conn.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            (generate_password_hash(new_pw), utc_now_iso(), user["id"]),
        )
        conn.execute("UPDATE auth_sessions SET revoked_at = NOW() WHERE user_id = ? AND revoked_at IS NULL", (user["id"],))
        create_notification(conn, user["id"], "info", "Password Updated", "Your password was changed successfully.")

    return jsonify({"ok": True, "message": "Password updated successfully."})


@auth_bp.route("/api/account/preferences", methods=["PUT"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def update_preferences():
    user = g.current_user
    data = request.get_json(silent=True) or {}

    prefs = user["preferences"].copy()
    notif_prefs = user["notification_preferences"].copy()

    if isinstance(data.get("preferences"), dict):
        for k in DEFAULT_PREFS:
            if k in data["preferences"]:
                prefs[k] = data["preferences"][k]

    if isinstance(data.get("notification_preferences"), dict):
        for k in DEFAULT_NOTIF_PREFS:
            if k in data["notification_preferences"]:
                notif_prefs[k] = bool(data["notification_preferences"][k])

    with db_session() as conn:
        conn.execute(
            """
            UPDATE users
            SET preferences_json = ?, notification_prefs_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (json.dumps(prefs), json.dumps(notif_prefs), utc_now_iso(), user["id"]),
        )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()

    return jsonify({"user": _serialize_user(row)})


@auth_bp.route("/api/account/export", methods=["GET"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def export_account_data():
    user = g.current_user
    with db_session() as conn:
        resumes = [dict(r) for r in conn.execute("SELECT * FROM resumes WHERE user_id = ?", (user["id"],)).fetchall()]
        versions = [dict(v) for v in conn.execute("SELECT * FROM resume_versions WHERE user_id = ?", (user["id"],)).fetchall()]
        analyses = [dict(a) for a in conn.execute("SELECT * FROM analysis_runs WHERE user_id = ?", (user["id"],)).fetchall()]
        events = [dict(e) for e in conn.execute("SELECT * FROM activity_events WHERE user_id = ?", (user["id"],)).fetchall()]
        notifs = [dict(n) for n in conn.execute("SELECT * FROM notifications WHERE user_id = ?", (user["id"],)).fetchall()]
    return jsonify(
        {
            "exported_at": utc_now_iso(),
            "user": user,
            "resumes": resumes,
            "versions": versions,
            "analysis_runs": analyses,
            "activity_events": events,
            "notifications": notifs,
        }
    )


@auth_bp.route("/api/account", methods=["DELETE"])
@require_auth
@rate_limit(max_requests=60, window_seconds=60, scope="api_general")
def delete_account():
    user = g.current_user
    data = request.get_json(silent=True) or {}
    if data.get("confirm") != "DELETE":
        return jsonify({"error": "Type DELETE to confirm permanent account removal.", "code": "CONFIRMATION_REQUIRED"}), 400

    with db_session() as conn:
        conn.execute("DELETE FROM users WHERE id = ?", (user["id"],))

    resp = make_response(jsonify({"ok": True, "message": "Account and all associated data deleted."}))
    resp.delete_cookie(COOKIE_NAME, path="/")
    return resp
