"""Security regression tests for the Flask application (no live DB required)."""
import os
import sys
import unittest
from io import BytesIO
from unittest.mock import patch
from werkzeug.datastructures import FileStorage
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-that-is-long-enough-123456")
os.environ.pop("VERCEL", None)

from app import app, _owned_resume  # noqa: E402
from rate_limiter import SlidingWindowLimiter, rate_limit  # noqa: E402
from services.parser import PDFValidationError, extract_pdf_text  # noqa: E402
from flask import g  # noqa: E402
from auth import _auth_response  # noqa: E402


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
        for path in ("/dashboard", "/signin", "/register", "/forgot-password", "/app", "/app/builder"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(b"workspace-shell", response.data)

    def test_session_cookie_is_http_only_secure_and_same_site(self):
        with app.test_request_context("/", base_url="https://re-zoom-ai.vercel.app"):
            with patch.dict(os.environ, {"VERCEL": "1"}):
                response = _auth_response({"id": "user-1"}, "test-session-token")
        cookie = response.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("Secure", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertIn("Path=/", cookie)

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

    def test_pdf_upload_rejects_non_pdf_content_and_path_like_names(self):
        upload = FileStorage(stream=BytesIO(b"not a PDF"), filename="../../unsafe.pdf")
        with self.assertRaises(PDFValidationError):
            extract_pdf_text(upload)

    def test_daily_quota_uses_network_and_authenticated_identity(self):
        observed = []

        def fake_check(key, _limit, _window):
            observed.append(key)
            return True, 60

        @rate_limit(max_requests=10, daily_limit=2, daily_scope="test_daily")
        def protected():
            return "ok"

        with app.test_request_context("/api/test", headers={"X-Real-IP": "203.0.113.10"}):
            g.current_user = {"id": "user-123"}
            with patch("rate_limiter._check", side_effect=fake_check):
                self.assertEqual(protected(), "ok")

        quota_keys = [key for key in observed if "rezoom:quota:test_daily" in key]
        self.assertEqual(len(quota_keys), 2)
        self.assertTrue(any(":ip:" in key for key in quota_keys))
        self.assertTrue(any(":user:" in key for key in quota_keys))


if __name__ == "__main__":
    unittest.main()
