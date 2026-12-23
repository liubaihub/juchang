"""同源访问边界。域名模式只接收已登录的反向代理请求。"""
from collections import defaultdict, deque
from hmac import compare_digest
import logging
import re
from time import monotonic
from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse

from .settings import Settings

log = logging.getLogger("uvicorn.error")


def error(code, message, **headers):
    return JSONResponse({"detail": message}, status_code=code, headers=headers)


class WriteLimit:
    """Single worker, one rolling window per authenticated account."""
    def __init__(self, limit):
        self.limit = limit
        self.times = defaultdict(deque)

    def accept(self, owner):
        now = monotonic()
        queue = self.times[owner]
        while queue and queue[0] <= now - 60:
            queue.popleft()
        if len(queue) >= self.limit:
            return False
        queue.append(now)
        return True


def install_gateway(app, settings: Settings):
    limiter = WriteLimit(settings.writes_per_minute)

    @app.middleware("http")
    async def gateway(request: Request, call_next):
        start = monotonic()
        rid = uuid4().hex[:16]
        path = request.url.path
        owner = "local"
        if settings.production and path not in ("/health/live", "/health/ready"):
            headers = request.headers
            user = headers.get("x-planner-user", "")
            if (not compare_digest(headers.get("x-planner-proxy", "").encode(), settings.proxy_token.encode())
                    or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}", user)
                    or headers.get("host", "").lower() not in {settings.domain, settings.domain + ":443"}
                    or headers.get("x-forwarded-proto") != "https"):
                return error(403, "请从网站的 HTTPS 入口登录。")
            owner = "site:" + user
            if request.method not in {"GET", "HEAD"}:
                if headers.get("origin") != "https://" + settings.domain:
                    return error(403, "请从本站页面提交。")
                size = headers.get("content-length", "0")
                if not re.fullmatch(r"\d{1,8}", size) or int(size) > 65536:
                    return error(413, "提交内容过长。")
                if not limiter.accept(owner):
                    return error(429, "操作过于频繁，请稍后重试。", **{"Retry-After": "60"})
        request.state.owner = owner
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        if path.startswith("/api/") or path.startswith("/health/"):
            response.headers["Cache-Control"] = "no-store"
        else:
            response.headers["Cache-Control"] = "no-cache"
        if settings.production:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"
            )
            if path.startswith("/api/"):
                log.info("request_id=%s method=%s route=%s status=%s ms=%d",
                         rid, request.method, getattr(request.scope.get("route"), "path", "unknown"),
                         response.status_code, round(1000*(monotonic()-start)))
        return response
