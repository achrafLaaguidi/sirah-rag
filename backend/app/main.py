"""Compatibility import for the FastAPI application."""

from backend.app.api.main import app, create_app

__all__ = ["app", "create_app"]
