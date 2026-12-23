"""FastAPI application factory. No database connections at import time."""
from contextlib import asynccontextmanager
import sqlite3

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from . import agent
from .catalog import VENUES, PACKS, EVENTS
from .engine import DEFAULTS
from .gateway import error, install_gateway
from .service import Busy, InvalidAction, Message, PlannerService
from .settings import ROOT, Settings
from .storage import MissingSession, StaleSession, Store


def create_app(settings: Settings) -> FastAPI:
    store = Store(settings.database)
    service = PlannerService(store, settings.parallelism)

    @asynccontextmanager
    async def lifespan(app):
        store.initialize()
        yield

    docs = {"docs_url": None, "redoc_url": None, "openapi_url": None} if settings.production else {}
    app = FastAPI(title="聚场 · 活动策划助手", version="2.0", lifespan=lifespan, **docs)
    app.state.service = service
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    install_gateway(app, settings)

    @app.exception_handler(RequestValidationError)
    async def bad_request(request, exc):
        return error(422, "请检查内容长度、会话版本及表单参数。消息限 1 至 2000 字，分工支持 1 至 20 人。")

    @app.exception_handler(ValidationError)
    async def invalid_conditions(request, exc):
        return error(422, "请检查活动要求。人数应为 1 至 10000 的整数，预算为 0 至 10000000 整元。")

    @app.exception_handler(sqlite3.Error)
    async def db_error(request, exc):
        return error(503, "会话存储暂时不可用，请稍后重试。")

    @app.exception_handler(MissingSession)
    async def missing(request, exc):
        return error(404, "没有找到该会话，请新建活动。")

    @app.exception_handler(StaleSession)
    async def stale(request, exc):
        return error(409, "会话已更新，请刷新后重新发送。")

    @app.exception_handler(Busy)
    async def busy(request, exc):
        return error(429, str(exc), **{"Retry-After":"3"})

    @app.exception_handler(InvalidAction)
    async def invalid(request, exc):
        return error(422, str(exc))

    @app.exception_handler(agent.ProviderError)
    async def upstream(request, exc):
        return error(502, str(exc))

    @app.get("/health/live", include_in_schema=False)
    def live():
        return {"status": "ok"}

    @app.get("/health/ready", include_in_schema=False)
    def ready():
        store.check()
        return {"status": "ready"}

    @app.get("/api/config")
    def config(request: Request):
        return {"mode": agent.mode(), "venues": VENUES, "packs": PACKS, "defaults": DEFAULTS,
                "account": request.state.owner[5:] if settings.production else None,
                "events": {key: e[0] for key, e in EVENTS.items()}}

    @app.get("/api/sessions")
    def sessions(request: Request, limit: int = Query(50, ge=1, le=100),
                 offset: int = Query(0, ge=0, le=2_147_483_647)):
        return store.summaries(request.state.owner, limit, offset)

    @app.post("/api/sessions", status_code=201)
    def new_session(request: Request):
        return store.create(request.state.owner)

    @app.get("/api/sessions/{sid}")
    def session(sid: str, request: Request, limit: int = Query(30, ge=1, le=100),
                before: int | None = Query(None, ge=1, le=9_223_372_036_854_775_807)):
        return store.load(request.state.owner, sid, limit, before)

    @app.post("/api/sessions/{sid}/chat")
    def chat(sid: str, message: Message, request: Request):
        return service.respond(request.state.owner, sid, message,
                               delta=request.headers.get("X-Planner-Delta") == "1")

    app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")
    return app


app = create_app(Settings.from_env())


def init():
    """Initialize the configured database for the local CLI startup check."""
    app.state.service.store.initialize()
