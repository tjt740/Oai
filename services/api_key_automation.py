"""Decide when a saved account can use the automatic Key and balance workflow."""
from __future__ import annotations

from services.account_directory import CLAIM_WAIT_SECONDS, directory_timestamp, latest_payment, subscription_deadline


def due_for_check(account: dict, record: dict, now: float, refresh_seconds: int) -> bool:
    if account.get("login_failed") or account.get("status") == "禁用":
        return False
    if not (record.get("platform_access_token") or record.get("platform_refresh_token")):
        return False
    if (directory_timestamp(record.get("auto_retry_at")) or 0) > now:
        return False
    if account.get("deferred_key"):
        if not record.get("auto_extract"):
            return False
        # Missing billing data may be retried, but never authorizes a Key.
        info = account.get("recharge_info")
        due = subscription_deadline(info)
        if due is None:
            checked = directory_timestamp(info.get("checked_at")) if isinstance(info, dict) else None
            return not checked or checked + refresh_seconds <= now
    else:
        # Existing accounts keep the original countdown and never create a Key.
        paid = latest_payment(account)
        if not paid:
            return False
        due = paid + CLAIM_WAIT_SECONDS
    if now < due:
        return False
    if account.get("deferred_key") and not record.get("api_key"):
        return True
    if account.get("deferred_key") and not (record.get("credit_benefit") or {}).get("received"):
        attempted = directory_timestamp((record.get("credit_benefit") or {}).get("checked_at")) or 0
        return not attempted or now - attempted >= 300
    checked = directory_timestamp(record.get("last_checked_at")) or 0
    return checked < due or now - checked >= refresh_seconds
