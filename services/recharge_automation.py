"""Run one billing verification after a successful account import."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from services.account_service import account_service
from services.openai_billing_service import OpenAIBillingError, openai_billing_service


_executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="recharge-import")
_pending: set[str] = set()
_lock = Lock()


def query_and_save(access_token: str) -> dict:
    """Refresh the login if needed, then persist only real paid-bill results."""
    token = str(access_token or "").strip()
    if not token:
        raise OpenAIBillingError("账号缺少登录凭证，请重新登录后再试")
    active_token = account_service.refresh_access_token(token)
    account = account_service.get_account(active_token or token)
    if account is None or account.get("login_failed"):
        raise OpenAIBillingError("账号不存在或登录未成功，无法核验账单")
    result = openai_billing_service.query(account)
    account_service.update_account(account["access_token"], {"recharge_info": result}, True, retain=True)
    return result


def _run_scheduled(token: str) -> None:
    try:
        query_and_save(token)
    except Exception:
        # Import has already succeeded. A later manual query can retry a failed
        # network/token refresh without changing the account's saved status.
        pass
    finally:
        with _lock:
            _pending.discard(token)


def schedule(access_token: str) -> bool:
    """Queue a bounded background check, de-duplicating imports in the queue."""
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


__all__ = ["query_and_save", "schedule"]
