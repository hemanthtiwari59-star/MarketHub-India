import asyncio
import secrets
import time
from collections import Counter
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pymongo.errors import PyMongoError
from starlette.exceptions import HTTPException
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import admin, alerts, auth, catalog, discovery
from . import monitoring as mon
from . import reports
from .cache import DiscoveryCache
from .config import ROOT
from .db import application_pool, connect, initialize, log, now
from .providers import IMAGE_SOURCES
from .worker import Worker


def error(code, message):
    return JSONResponse({"error": message}, status_code=code)


def create_app(cfg, run_worker=True):
    @asynccontextmanager
    async def lifespan(app):
        with application_pool(cfg):
            initialize(cfg)
            with connect(cfg) as db:
                await app.state.cache.start(db)
            if run_worker:
                app.state.worker.thread.start()
            try:
                with mon.monitor(app):
                    yield
            finally:
                if run_worker:
                    app.state.worker.close()
                await app.state.cache.close()

    app = FastAPI(
        title="MarketHub India",
        version="1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.cfg = cfg
    app.state.metrics = Counter()
    app.state.worker = Worker(cfg)
    app.state.cache = DiscoveryCache(cfg.redis_url)
    app.state.discovery_locks = {}
    app.state.discovery_slots = asyncio.Semaphore(3)
    windows = {}
    prefix = "/api/v1"
    for module in (auth, catalog, alerts, reports, admin, discovery):
        app.include_router(module.router, prefix=prefix)
    app.add_middleware(GZipMiddleware, minimum_size=1200)
    allowed = [urlsplit(cfg.origin).hostname]
    origins = {cfg.origin}
    if not cfg.production:
        allowed += ["127.0.0.1", "localhost", "testserver"]
        origins.update(["http://127.0.0.1:5173", "http://localhost:5173", "http://localhost:8000"])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed)

    @app.exception_handler(HTTPException)
    async def http_error(_, exc):
        return error(exc.status_code, exc.detail)

    @app.exception_handler(RequestValidationError)
    async def invalid(_, exc):
        names = ", ".join(str(e["loc"][-1]) for e in exc.errors()[:3] if e["loc"])
        return error(422, "Check these fields — " + names[:120])

    async def handle(request, call_next):
        path = request.url.path
        if path.startswith("/api/"):
            minute = int(time.monotonic() / 60)
            if windows.get("minute") != minute:
                windows.clear()
                windows["minute"] = minute
            auth_path = path.lower().startswith("/api/v1/auth/")
            key = (request.client.host if request.client else "local", auth_path)
            windows[key] = windows.get(key, 0) + 1
            if windows[key] > (12 if auth_path else 240):
                return error(429, "Too many requests. Try again in a minute.")
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                origin = request.headers.get("origin")
                if (
                    request.headers.get("x-market") != "1"
                    or (origin and origin not in origins)
                    or request.headers.get("sec-fetch-site") == "cross-site"
                ):
                    return error(403, "Untrusted request.")
                if not request.headers.get("content-length", "").isdigit():
                    return error(411, "Content length required.")
                if int(request.headers["content-length"]) > 1_100_000:
                    return error(413, "Payload too large.")
                if request.headers.get("content-type", "").split(";")[0] != "application/json":
                    return error(415, "Send JSON.")
        return await call_next(request)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        rid, start = secrets.token_hex(10), time.monotonic()
        try:
            response = await handle(request, call_next)
        except Exception as exc:
            log("request.failure", request=rid, error=type(exc).__name__)
            response = (
                error(503, "Database unavailable.")
                if isinstance(exc, PyMongoError)
                else error(500, "Request failed.")
            )
        app.state.metrics[str(response.status_code)] += 1
        route = getattr(request.scope.get("route"), "path", "static")
        elapsed = time.monotonic() - start
        mon.requests.labels(route, str(response.status_code)).inc()
        mon.latency.labels(route).observe(elapsed)
        log(
            "request",
            request=rid,
            path=route,
            method=request.method,
            status=response.status_code,
            ms=round(1000 * elapsed, 2),
        )
        response.headers.update(
            {
                "X-Request-ID": rid,
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "no-store",
                "Content-Security-Policy": f"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: {IMAGE_SOURCES}; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'",
            }
        )
        if cfg.production:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.get("/api/health")
    def health():
        with connect(cfg) as db:
            db.count("providers")
        worker = app.state.worker
        ready = worker.thread.is_alive() and now() - worker.heartbeat < (cfg.poll + 60) * 1000
        return dict(
            database="ok",
            worker="ok" if ready else "idle",
            demo=cfg.demo,
            redis=app.state.cache.status,
            redis_hits=app.state.cache.hits,
            email="smtp" if cfg.host else "preview",
        )

    if (ROOT / "dist" / "index.html").is_file():
        app.mount("/", StaticFiles(directory=ROOT / "dist", html=True), name="web")
    return app
