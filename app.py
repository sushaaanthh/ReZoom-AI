"""Vercel entrypoint for the ReZoom AI Flask application."""
import os
import sys

BACKEND_DIR = os.path.join(os.path.dirname(__file__), "backend")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from backend.app import app  # noqa: E402,F401
