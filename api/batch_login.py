from __future__ import annotations

import json
import math
import os
from pathlib import Path
import subprocess
from threading import Lock
import time
from typing import Any, Literal
from urllib import error, request

from fastapi import APIRouter, Header, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api.support import require_admin
from services.account_directory import login_ip, login_socks5
from services.background_tasks import LoginTasks
from services.batch_import import persist_login_result


BASE_DIR = Path(__file__).resolve().parents[1]
LOGIN_BINARY = BASE_DIR / "bin" / "chatgpt-batch-login"
LOGIN_BASE_URL = "http://127.0.0.1:7100"
_LOGIN_START_LOCK = Lock()
_login_process: subprocess.Popen[bytes] | None = None
login_tasks = LoginTasks()


class BatchLoginAccount(BaseModel):
    email: str = ""
    password: str = ""
    totp_secret: str = ""
    otp_url: str = ""
    client_id: str = ""
    refresh_token: str = ""
    proxy: str = ""


class BatchLoginRequest(BaseModel):
    accounts: list[BatchLoginAccount] = Field(default_factory=list, max_length=500)
    proxy: str = ""
    concurrency: int = Field(default=5, ge=1, le=30)
    source_text: str = Field(default="", max_length=4_000_000)


def _login_service_ready() -> bool:
    try:
        with request.urlopen(f"{LOGIN_BASE_URL}/api/status", timeout=2) as response:
            return response.status == 200
    except (OSError, error.URLError):
        return False


def _ensure_login_service() -> None:
    global _login_process

    if _login_service_ready():
        return
    with _LOGIN_START_LOCK:
        if _login_service_ready():
            return
        if not LOGIN_BINARY.is_file():
            raise HTTPException(status_code=503, detail={"error": "协议登录核心不存在，请重新部署 bin/chatgpt-batch-login"})
        if _login_process is None or _login_process.poll() is not None:
            try:
                _login_process = subprocess.Popen(
                    [str(LOGIN_BINARY), "-web", "-addr", "127.0.0.1:7100"],
                    cwd=str(BASE_DIR),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except OSError as exc:
                raise HTTPException(status_code=503, detail={"error": f"协议登录核心启动失败：{exc}"}) from exc

        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            if _login_service_ready():
                return
            if _login_process.poll() is not None:
                break
            time.sleep(0.2)
        raise HTTPException(status_code=503, detail={"error": "协议登录核心未能启动，请检查本机 7100 端口"})


def _error_message(payload: bytes, fallback: str) -> str:
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return fallback
    if isinstance(data, dict):
        return str(data.get("error") or data.get("detail") or fallback)
    return fallback


def _validate_login_account(account: BatchLoginAccount, index: int) -> None:
    account.email = account.email.strip()
    account.client_id = account.client_id.strip()
    account.refresh_token = account.refresh_token.strip()
    if not account.email:
        raise HTTPException(status_code=400, detail={"error": f"第 {index} 个账号缺少邮箱"})
    has_client_id = bool(account.client_id)
    has_refresh_token = bool(account.refresh_token)
    if has_client_id != has_refresh_token:
        raise HTTPException(status_code=400, detail={"error": f"{account.email} 的 client_id 和 refresh_token 必须同时提供"})
    has_hotmail = has_client_id and has_refresh_token
    if not account.password.strip() and not account.otp_url.strip() and not has_hotmail:
        raise HTTPException(status_code=400, detail={"error": f"{account.email} 至少需要密码、收码 API 或完整的 Hotmail 收码凭据"})


def _run_batch_login(body: BatchLoginRequest) -> dict[str, Any]:
    if not body.accounts:
        raise HTTPException(status_code=400, detail={"error": "请先输入至少一个账号"})
    for index, account in enumerate(body.accounts, start=1):
        _validate_login_account(account, index)

    _ensure_login_service()
    payload = json.dumps(body.model_dump(exclude={"source_text"}), ensure_ascii=False).encode("utf-8")
    upstream_request = request.Request(
        f"{LOGIN_BASE_URL}/api/login",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    batches = math.ceil(len(body.accounts) / body.concurrency)
    timeout = min(1800, max(300, batches * 250 + 30))
    try:
        with request.urlopen(upstream_request, timeout=timeout) as response:
            response_payload = response.read(8 << 20)
    except error.HTTPError as exc:
        detail = _error_message(exc.read(1 << 20), f"登录核心返回 HTTP {exc.code}")
        status_code = exc.code if 400 <= exc.code < 500 else 502
        raise HTTPException(status_code=status_code, detail={"error": detail}) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail={"error": "协议登录等待超时，请减少账号数量后重试"}) from exc
    except error.URLError as exc:
        raise HTTPException(status_code=502, detail={"error": f"连接协议登录核心失败：{exc.reason}"}) from exc

    try:
        result = json.loads(response_payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail={"error": "协议登录核心返回了无法识别的数据"}) from exc
    if not isinstance(result, dict) or not isinstance(result.get("results"), list):
        raise HTTPException(status_code=502, detail={"error": "协议登录核心未返回登录结果"})
    by_email = {account.email.casefold(): account for account in body.accounts}
    for item in result["results"]:
        if not isinstance(item, dict) or not item.get("ok"):
            continue
        source = by_email.get(str(item.get("email") or "").strip().casefold())
        proxy = (source.proxy.strip() if source else "") or body.proxy.strip() or os.getenv("OAI_LOGIN_PROXY", "").strip()
        try:
            item["login_socks5"] = login_socks5(proxy) if proxy.lower().startswith(("socks5://", "socks5h://")) else ""
        except ValueError:
            item["login_socks5"] = ""
        try:
            item["login_ip"] = login_ip(item.get("login_ip"))
        except ValueError:
            item["login_ip"] = ""
        item["login_ip_source"] = "login_proxy_probe"
    return result


class PrivateJSONResponse(JSONResponse):
    def __init__(self, content: Any, status_code: int = 200, **kwargs):
        super().__init__(content, status_code=status_code, **kwargs)
        self.headers['Cache-Control'] = 'no-store'


def create_router() -> APIRouter:
    router = APIRouter(default_response_class=PrivateJSONResponse)

    @router.post('/api/batch-login/tasks', status_code=202)
    async def start_task(body: BatchLoginRequest, authorization: str | None = Header(default=None)):
        identity = require_admin(authorization)
        if not body.accounts:
            raise HTTPException(400, detail={'error': '请先输入至少一个账号'})
        for index, account in enumerate(body.accounts, start=1):
            _validate_login_account(account, index)
        return login_tasks.start(str(identity.get('id') or 'admin'), body, _run_batch_login,
                                 lambda result, original: persist_login_result(
                                     result, str(identity.get('name') or '管理员'), original=original))

    @router.post('/api/batch-login/tasks/{task_id}/import')
    async def retry_import(task_id: str, authorization: str | None = Header(default=None),
                           duplicate_mode: Literal['overwrite', 'skip'] = 'overwrite'):
        identity = require_admin(authorization)
        task = await run_in_threadpool(
            login_tasks.retry_import, task_id, str(identity.get('id') or 'admin'),
            lambda result, original: persist_login_result(
                result, str(identity.get('name') or '管理员'), original=original,
                skip_existing=duplicate_mode == 'skip'),
        )
        if task is None:
            raise HTTPException(404, detail={'error': '任务已过期或服务已重启'})
        return task

    @router.get('/api/batch-login/tasks/latest')
    async def latest_task(authorization: str | None = Header(default=None)):
        identity = require_admin(authorization)
        return {'task': login_tasks.latest(str(identity.get('id') or 'admin'))}

    @router.get('/api/batch-login/tasks/{task_id}/input')
    async def task_input(task_id: str, failed_only: bool = False, authorization: str | None = Header(default=None)):
        identity = require_admin(authorization)
        source = login_tasks.get_input(task_id, str(identity.get('id') or 'admin'), failed_only)
        if source is None:
            raise HTTPException(404, detail={'error': '任务已过期或服务已重启，原始输入已不在当前任务中'})
        return source

    @router.get('/api/batch-login/tasks/{task_id}')
    async def read_task(task_id: str, authorization: str | None = Header(default=None)):
        identity = require_admin(authorization)
        task = login_tasks.get(task_id, str(identity.get('id') or 'admin'))
        if task is None:
            raise HTTPException(404, detail={'error': '任务已过期或服务已重启'})
        return task

    @router.post("/api/batch-login")
    async def batch_login(
        body: BatchLoginRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        require_admin(authorization)
        return await run_in_threadpool(_run_batch_login, body)

    return router
