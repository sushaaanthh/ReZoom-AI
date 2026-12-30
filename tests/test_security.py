"""Security regression tests for the Flask application (no live DB required)."""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-that-is-long-enough-123456")
os.environ.pop("VERCEL", None)

from app import app, _owned_resume  # noqa: E402
from rate_limiter import SlidingWindowLimiter  # noqa: E402


class _FakeConnection:
    def __init__(self, owned):
        self.owned = owned
        self.params = None

    def execute(self, _sql, params):
        self.params = params
        return self

    def fetchone(self):
        return {"id": "resume-1"} if self.owned else None


class SecurityRegressionTests(unittest.TestCase):
    def setUp(self):
        app.config.update(TESTING=True)
        self.client = app.test_client()

    def test_private_api_rejects_missing_session(self):
        response = self.client.get("/api/resumes")
        self.assertEqual(response.status_code, 401)

    def test_upload_endpoint_requires_authentication(self):
        response = self.client.post("/api/parse")
        self.assertEqual(response.status_code, 401)

    def test_json_api_rejects_non_object_payloads(self):
        response = self.client.post("/api/auth/login", json=["not", "an", "object"])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["code"], "VALIDATION_ERROR")

    def test_clean_routes_serve_workspace(self):
        for path in ("/dashboard", "/signin", "/register", "/forgot-password", "/app/builder"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(b"workspace-shell", response.data)

    def test_security_headers_are_present(self):
        response = self.client.get("/signin")
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("frame-ancestors 'none'", response.headers.get("Content-Security-Policy", ""))

    def test_disallowed_origin_does_not_receive_cors_permission(self):
        response = self.client.get("/", headers={"Origin": "https://attacker.invalid"})
        self.assertIsNone(response.headers.get("Access-Control-Allow-Origin"))

    def test_resume_ownership_query_is_scoped_to_authenticated_user(self):
        conn = _FakeConnection(owned=False)
        self.assertFalse(_owned_resume(conn, "resume-1", "user-2"))
        self.assertEqual(conn.params, ("resume-1", "user-2"))

    def test_local_limiter_enforces_window(self):
        limiter = SlidingWindowLimiter()
        self.assertTrue(limiter.check("test", 1, 60)[0])
        self.assertFalse(limiter.check("test", 1, 60)[0])


if __name__ == "__main__":
    unittest.main()
