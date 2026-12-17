from __future__ import annotations

import os
from contextlib import asynccontextmanager
from threading import Event

from anyio.to_thread import current_default_thread_limiter
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from api import account_data, accounts, batch_login, overview, system
from api.support import resolve_web_asset, start_limited_account_watcher
from services.backup_service import backup_service
from services.config import config
from services.log_service import cleanup_old_logs, start_log_cleanup_scheduler
from services.openai_api_key_service import openai_api_key_service
from utils.log import logger


def _env_int(name: str, default: int, minimum: int = 1, maximum: int | None = None) -> int:
    try:
        value = int(str(os.getenv(name, "") or default).strip())
    except (TypeError, ValueError):
        value = default
    value = max(value, minimum)
    if maximum is not None:
        value = min(value, maximum)
    return value


def _configure_threadpool() -> None:
    tokens = _env_int("CHATGPT2API_THREAD_TOKENS", 80, 1)
    limiter = current_default_thread_limiter()
    previous = int(getattr(limiter, "total_tokens", 0) or 0)
    if previous != tokens:
        limiter.total_tokens = tokens
    logger.info({
        "event": "runtime_threadpool_configured",
        "previous_tokens": previous,
        "tokens": tokens,
    })


def create_app() -> FastAPI:
    app_version = config.app_version

    @asynccontextmanager
    async def lifespan(_host_app: FastAPI):
        _configure_threadpool()
        stop_event = Event()
        account_thread = start_limited_account_watcher(stop_event)
        log_cleanup_thread = start_log_cleanup_scheduler(stop_event)
        openai_api_key_thread = openai_api_key_service.start_scheduler(stop_event)
        backup_service.start()
        cleanup_old_logs()
        try:
            yield
        finally:
            stop_event.set()
            account_thread.join(timeout=1)
            log_cleanup_thread.join(timeout=1)
            openai_api_key_service.stop_scheduler()
            openai_api_key_thread.join(timeout=1)
            backup_service.stop()

    app = FastAPI(title="Oai", version=app_version, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(overview.create_router())
    app.include_router(accounts.create_router())
    app.include_router(account_data.create_router())
    app.include_router(batch_login.create_router())
    app.include_router(system.create_router(app_version))

    @app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def serve_web(full_path: str):
        asset = resolve_web_asset(full_path)
        if asset is None:
            raise HTTPException(status_code=404, detail="Not Found")
        response = FileResponse(asset)
        if asset.name == "index.html":
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        elif full_path.startswith("assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response

    return app
