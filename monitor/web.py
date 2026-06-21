from __future__ import annotations

import argparse
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

from monitor.auth import (
    COOKIE_NAME,
    LoginRateLimiter,
    make_session,
    password_matches,
    resolve_password,
    resolve_secret,
    verify_session,
)
from monitor.config import AppConfig, load_config
from monitor.runner import MonitorRunner, Snapshot

LOGGER = logging.getLogger("vps-monitor.web")

STATIC_DIR = Path(__file__).parent / "static"

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; "
        "base-uri 'none'; frame-ancestors 'none'"
    ),
}


class LoginBody(BaseModel):
    password: str


def _group_for(key: str) -> str:
    if key.startswith("docker"):
        return "docker"
    if key.startswith("host"):
        return "host"
    return "other"


def build_status_json(server_name: str, snapshot: Snapshot | None) -> dict:
    if snapshot is None:
        return {
            "server_name": server_name,
            "generated_at": None,
            "stale": True,
            "summary": {"ok": 0, "fail": 0, "total": 0},
            "checks": [],
        }
    generated_at, results = snapshot
    checks = [
        {
            "key": r.key,
            "ok": r.ok,
            "title": r.title,
            "detail": r.detail,
            "group": _group_for(r.key),
        }
        for r in results
    ]
    failed = sum(1 for r in results if not r.ok)
    return {
        "server_name": server_name,
        "generated_at": generated_at,
        "stale": False,
        "summary": {"ok": len(results) - failed, "fail": failed, "total": len(results)},
        "checks": checks,
    }


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def create_app(
    config: AppConfig,
    status_provider: Callable[[], Snapshot | None] | None = None,
) -> FastAPI:
    secret = resolve_secret(config.web)
    password = resolve_password(config.web)  # fail closed if unset
    limiter = LoginRateLimiter()

    runner: MonitorRunner | None = None
    if status_provider is None:
        runner = MonitorRunner(config)
        status_provider = runner.latest

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if runner is not None:
            runner.start()
        try:
            yield
        finally:
            if runner is not None:
                runner.stop()

    app = FastAPI(
        title="VPS Monitor",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        for header, value in SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        return response

    def require_auth(request: Request) -> None:
        if not verify_session(secret, request.cookies.get(COOKIE_NAME)):
            raise HTTPException(status_code=401, detail="Not authenticated")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.post("/api/login")
    async def login(body: LoginBody, request: Request) -> Response:
        key = _client_key(request)
        if limiter.blocked(key):
            raise HTTPException(status_code=429, detail="Too many attempts. Try again later.")
        if not password_matches(body.password, password):
            limiter.record_failure(key)
            raise HTTPException(status_code=401, detail="Invalid password")
        limiter.reset(key)
        response = JSONResponse({"ok": True})
        response.set_cookie(
            COOKIE_NAME,
            make_session(secret, config.web.session_ttl_seconds),
            max_age=config.web.session_ttl_seconds,
            httponly=True,
            samesite="lax",
            secure=config.web.cookie_secure,
            path="/",
        )
        return response

    @app.post("/api/logout")
    async def logout() -> Response:
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE_NAME, path="/")
        return response

    @app.get("/api/status")
    async def status(_: None = Depends(require_auth)) -> dict:
        return build_status_json(config.server_name, status_provider())

    @app.get("/api/meta")
    async def meta(_: None = Depends(require_auth)) -> dict:
        return {"server_name": config.server_name, "poll_seconds": config.web.poll_seconds}

    return app


def build_web_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Serve the VPS monitor dashboard.")
    parser.add_argument("-c", "--config", default="config.yaml", help="Path to config YAML.")
    parser.add_argument(
        "--host",
        default=None,
        help="Override the bind address from config (e.g. 0.0.0.0 inside a container).",
    )
    parser.add_argument("--port", type=int, default=None, help="Override the port from config.")
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
    )
    return parser


def run_web() -> int:
    args = build_web_parser().parse_args()
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    config = load_config(args.config)
    if not config.web.enabled:
        LOGGER.error("Web dashboard is disabled in config (web.enabled: false).")
        return 1

    import uvicorn

    host = args.host or config.web.host
    port = args.port or config.web.port
    app = create_app(config)
    uvicorn.run(app, host=host, port=port, log_level=args.log_level.lower())
    return 0


if __name__ == "__main__":
    raise SystemExit(run_web())
