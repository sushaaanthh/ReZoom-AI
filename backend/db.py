"""
PostgreSQL persistence layer for ReZoom AI.

The application keeps its small SQLite-style DB API (qmark placeholders and
row["column"] access) behind this adapter, while all production data lives in
Supabase Postgres. Set DATABASE_URL to the Supabase pooler URI for production hosting.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
import re
import uuid

import psycopg2
from psycopg2.extras import RealDictCursor

from config import DATA_DIR

_DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
_PLACEHOLDER_RE = re.compile(r"\?")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sql_placeholders(sql: str) -> str:
    # The repository's existing queries use SQLite qmark placeholders.
    # PostgreSQL's psycopg2 driver uses %s placeholders.
    return _PLACEHOLDER_RE.sub("%s", sql)


class PostgresConnection:
    """Small compatibility wrapper for the DB methods used by this app."""

    def __init__(self, raw_connection):
        self._connection = raw_connection

    def execute(self, sql: str, params=()):
        cursor = self._connection.cursor()
        cursor.execute(_sql_placeholders(sql), params or ())
        return cursor

    def executescript(self, script: str):
        cursor = self._connection.cursor()
        for statement in script.split(";"):
            statement = statement.strip()
            if statement:
                cursor.execute(statement)
        cursor.close()

    def commit(self):
        self._connection.commit()

    def rollback(self):
        self._connection.rollback()

    def close(self):
        self._connection.close()


def get_connection() -> PostgresConnection:
    if not _DATABASE_URL:
        raise RuntimeError(
            "DATABASE_URL is not configured. Set it to the Supabase Transaction Pooler "
            "connection string (port 6543) in the backend environment."
        )
    # Avoid parsing a secret-bearing URL here. Render Free is IPv4-only, so
    # Supabase's Session Pooler hostname is required; direct DB host is IPv6-only.
    if ".pooler.supabase.com" not in _DATABASE_URL:
        raise RuntimeError(
            "DATABASE_URL must use the Supabase Transaction Pooler URI from the Connect panel "
            "(transaction mode, port 6543), not the direct database host or session pooler."
        )
    # Log only non-secret connection metadata using libpq's own DSN parser.
    # This avoids URL-parser differences and never prints the password.
    from psycopg2.extensions import parse_dsn
    try:
        dsn = parse_dsn(_DATABASE_URL)
        print(
            "[rezoom-db] connection target "
            f"user={dsn.get('user', '<missing>')} "
            f"host={dsn.get('host', '<missing>')} "
            f"port={dsn.get('port', '5432')} "
            f"database={dsn.get('dbname', '<missing>')}",
            flush=True,
        )
    except Exception as exc:
        print(f"[rezoom-db] DATABASE_URL DSN parse failed ({type(exc).__name__})", flush=True)

    raw = psycopg2.connect(
        _DATABASE_URL,
        connect_timeout=5,
        sslmode="require",
        cursor_factory=RealDictCursor,
        application_name="rezoom-ai",
        options="-c statement_timeout=15000 -c idle_in_transaction_session_timeout=10000",
    )
    return PostgresConnection(raw)


@contextmanager
def db_session():
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create the application's tables and indexes if they do not exist."""
    with db_session() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS rate_limit_buckets (
                bucket_key TEXT PRIMARY KEY,
                hit_count INTEGER NOT NULL CHECK (hit_count > 0),
                expires_at TIMESTAMPTZ NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_rate_limit_buckets_expires_at
                ON rate_limit_buckets(expires_at);

            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                is_guest SMALLINT NOT NULL DEFAULT 0,
                avatar_url TEXT DEFAULT '',
                preferences_json TEXT NOT NULL DEFAULT '{}',
                notification_prefs_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS auth_sessions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at TIMESTAMPTZ NOT NULL,
                revoked_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE INDEX IF NOT EXISTS idx_auth_sessions_user
                ON auth_sessions(user_id, expires_at DESC);
            CREATE INDEX IF NOT EXISTS idx_auth_sessions_expiry
                ON auth_sessions(expires_at);

            CREATE TABLE IF NOT EXISTS password_resets (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                token_hash TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used_at TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS resumes (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                template TEXT NOT NULL DEFAULT 'classic',
                status TEXT NOT NULL DEFAULT 'active',
                data_json TEXT NOT NULL,
                completion_pct INTEGER NOT NULL DEFAULT 0,
                last_ats_score INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_resumes_user
                ON resumes(user_id, status, updated_at DESC);

            CREATE TABLE IF NOT EXISTS resume_versions (
                id TEXT PRIMARY KEY,
                resume_id TEXT NOT NULL REFERENCES resumes(id) ON DELETE CASCADE,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                version_number INTEGER NOT NULL,
                label TEXT NOT NULL,
                template TEXT NOT NULL,
                data_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_versions_resume
                ON resume_versions(resume_id, version_number DESC);

            CREATE TABLE IF NOT EXISTS activity_events (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                resume_id TEXT REFERENCES resumes(id) ON DELETE SET NULL,
                event_type TEXT NOT NULL,
                score INTEGER,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_activity_user
                ON activity_events(user_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS notifications (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                type TEXT NOT NULL DEFAULT 'info',
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                read_at TEXT,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_notifications_user
                ON notifications(user_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS analysis_runs (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                resume_id TEXT REFERENCES resumes(id) ON DELETE SET NULL,
                resume_label TEXT NOT NULL,
                job_title TEXT NOT NULL DEFAULT '',
                job_description_excerpt TEXT NOT NULL DEFAULT '',
                ats_score INTEGER NOT NULL,
                jd_match_score INTEGER,
                keyword_coverage_pct INTEGER,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_analysis_runs_user
                ON analysis_runs(user_id, created_at DESC);
            """
        )


def compute_completion_pct(data: dict) -> int:
    """Deterministic completion percentage (0–100) based on actual populated fields."""
    if not isinstance(data, dict):
        return 0
    checks = [
        bool((data.get("name") or "").strip()),
        bool((data.get("email") or "").strip()),
        bool((data.get("phone") or "").strip()),
        bool((data.get("summary") or "").strip() and len((data.get("summary") or "").strip()) >= 20),
        bool(isinstance(data.get("experience"), list) and any(
            isinstance(e, dict) and ((e.get("company") or "").strip() or (e.get("description") or "").strip())
            for e in data.get("experience", [])
        )),
        bool(isinstance(data.get("education"), list) and any(
            isinstance(e, dict) and ((e.get("university") or "").strip() or (e.get("degree") or "").strip())
            for e in data.get("education", [])
        )),
        bool(isinstance(data.get("tech_skills"), list) and any(
            isinstance(s, dict) and (s.get("skills") or "").strip()
            for s in data.get("tech_skills", [])
        )),
        bool(isinstance(data.get("projects"), list) and any(
            isinstance(p, dict) and (p.get("name") or "").strip()
            for p in data.get("projects", [])
        )),
    ]
    return int(round((sum(checks) / len(checks)) * 100))


def log_activity(conn, user_id: str, event_type: str, resume_id: str | None = None,
                 score: int | None = None, metadata: dict | None = None) -> str:
    event_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO activity_events (id, user_id, resume_id, event_type, score, metadata_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (event_id, user_id, resume_id, event_type, score, json.dumps(metadata or {}), utc_now_iso()),
    )
    return event_id


def create_notification(conn, user_id: str, notif_type: str, title: str, message: str) -> str:
    notif_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO notifications (id, user_id, type, title, message, read_at, created_at)
        VALUES (?, ?, ?, ?, ?, NULL, ?)
        """,
        (notif_id, user_id, notif_type, title, message, utc_now_iso()),
    )
    return notif_id
