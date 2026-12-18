"""Extract an OpenAI API key once after importing Platform credentials."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from services.account_service import account_service
from services.openai_api_key_service import OpenAIAPIKeyError, openai_api_key_service


_executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="api-key-import")
_pending: set[str] = set()
_lock = Lock()


def extract_and_save(access_token: str) -> dict:
    token = str(access_token or "").strip()
    if not token:
        raise OpenAIAPIKeyError("账号缺少登录凭证，无法提取 API Key")
    account = account_service.get_account(token)
    if account is None or account.get("login_failed"):
        raise OpenAIAPIKeyError("账号不存在或登录未成功，无法提取 API Key")
    # The service reads Platform credentials from its encrypted archive and
    # persists only the resulting key record; do not return it in login tasks.
    return openai_api_key_service.extract(account)


def _run_scheduled(token: str) -> None:
    try:
        extract_and_save(token)
    except Exception:
        # Extraction errors are recorded by OpenAIAPIKeyService. The account
        # import stays successful and the row action can be used to retry.
        pass
    finally:
        with _lock:
            _pending.discard(token)


def schedule(access_token: str) -> bool:
    token = str(access_token or "").strip()
    if not token:
        return False
    with _lock:
        if token in _pending:
            return False
        _pending.add(token)
    try:
        _executor.submit(_run_scheduled, token)
    except RuntimeError:
        with _lock:
            _pending.discard(token)
        return False
    return True


__all__ = ["extract_and_save", "schedule"]
