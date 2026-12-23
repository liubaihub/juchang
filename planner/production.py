"""Container entrypoint. Never fall back to unauthenticated desktop mode."""
import os

if os.getenv("PLANNER_ENV") != "production":
    raise RuntimeError("网站入口必须使用 PLANNER_ENV=production")

from .server import app  # noqa: E402, F401
