"""
SQLite persistence layer for users, resumes, version history, analytics, and notifications.
All user-owned records are strictly scoped by user_id.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
import sqlite3
import uuid

from config import DATA_DIR, DB_PATH


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def get_connection() -> sqlite3.Connection:
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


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
    with db_session() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                is_guest INTEGER NOT NULL DEFAULT 0,
                avatar_url TEXT DEFAULT '',
                preferences_json TEXT NOT NULL DEFAULT '{}',
                notification_prefs_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS password_resets (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                token_hash TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used_at TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS resumes (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                title TEXT NOT NULL,
                template TEXT NOT NULL DEFAULT 'classic',
                status TEXT NOT NULL DEFAULT 'active',
                data_json TEXT NOT NULL,
                completion_pct INTEGER NOT NULL DEFAULT 0,
                last_ats_score INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_resumes_user ON resumes(user_id, status, updated_at DESC);

            CREATE TABLE IF NOT EXISTS resume_versions (
                id TEXT PRIMARY KEY,
                resume_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                version_number INTEGER NOT NULL,
                label TEXT NOT NULL,
                template TEXT NOT NULL,
                data_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (resume_id) REFERENCES resumes(id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_versions_resume ON resume_versions(resume_id, version_number DESC);

            CREATE TABLE IF NOT EXISTS activity_events (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                resume_id TEXT,
                event_type TEXT NOT NULL,
                score INTEGER,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (resume_id) REFERENCES resumes(id) ON DELETE SET NULL
            );

            CREATE INDEX IF NOT EXISTS idx_activity_user ON activity_events(user_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS notifications (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                type TEXT NOT NULL DEFAULT 'info',
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                read_at TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS analysis_runs (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                resume_id TEXT,
                resume_label TEXT NOT NULL,
                job_title TEXT NOT NULL DEFAULT '',
                job_description_excerpt TEXT NOT NULL DEFAULT '',
                ats_score INTEGER NOT NULL,
                jd_match_score INTEGER,
                keyword_coverage_pct INTEGER,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (resume_id) REFERENCES resumes(id) ON DELETE SET NULL
            );

            CREATE INDEX IF NOT EXISTS idx_analysis_runs_user ON analysis_runs(user_id, created_at DESC);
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


def log_activity(
    conn: sqlite3.Connection,
    user_id: str,
    event_type: str,
    resume_id: str | None = None,
    score: int | None = None,
    metadata: dict | None = None,
) -> str:
    event_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO activity_events (id, user_id, resume_id, event_type, score, metadata_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_id,
            user_id,
            resume_id,
            event_type,
            score,
            json.dumps(metadata or {}),
            utc_now_iso(),
        ),
    )
    return event_id


def create_notification(
    conn: sqlite3.Connection,
    user_id: str,
    notif_type: str,
    title: str,
    message: str,
) -> str:
    notif_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO notifications (id, user_id, type, title, message, read_at, created_at)
        VALUES (?, ?, ?, ?, ?, NULL, ?)
        """,
        (notif_id, user_id, notif_type, title, message, utc_now_iso()),
    )
    return notif_id
