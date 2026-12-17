"""Status classification shared by account management and archived profiles."""
from __future__ import annotations

from typing import Any, Literal


def _clean_text(value: object) -> str:
    return str(value or "").strip()


def _truthy_value(value: object, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    raw = _clean_text(value).lower()
    if raw in {"1", "true", "yes", "y", "on"}:
        return True
    if raw in {"0", "false", "no", "n", "off", "none", "null", ""}:
        return False
    return default


def _int_value(value: object) -> int:
    try:
        return int(float(str(value or "0").strip()))
    except (TypeError, ValueError):
        return 0


def account_status_category(account: dict[str, Any]) -> Literal["normal", "limited", "abnormal", "disabled"]:
    status = _clean_text(account.get("status"))
    status_key = status.lower()
    reason_code = _clean_text(account.get("status_reason_code")).lower()
    error_kind = _clean_text(account.get("last_error_kind")).lower()

    if (
        status in {"禁用"}
        or status_key in {"disabled", "auto_disabled"}
        or reason_code == "disabled"
        or _truthy_value(account.get("auto_disabled"))
        or (account.get("enabled") is not None and not _truthy_value(account.get("enabled"), True))
    ):
        return "disabled"

    if status in {"限流"} or status_key in {"limited", "rate_limited", "cooling", "backoff"}:
        return "limited"
    if status in {"异常"} or status_key in {"abnormal", "invalid", "error", "incomplete"}:
        return "abnormal"

    if error_kind == "quota_exhausted":
        return "limited"

    abnormal_reason_codes = {
        "account_invalid",
        "parse_failure",
        "upstream_error",
    }
    abnormal_error_kinds = {"auth_invalid", "parse_failure", "upstream_error"}
    if (
        reason_code in abnormal_reason_codes
        or error_kind in abnormal_error_kinds
        or _int_value(account.get("invalid_count")) > 0
        or _clean_text(account.get("last_refresh_error"))
        or _clean_text(account.get("last_token_refresh_error"))
    ):
        return "abnormal"

    return "normal"


def account_status_label(
        category: Literal["normal", "limited", "abnormal", "disabled"],
) -> str:
    return {
        "normal": "正常",
        "limited": "限流",
        "abnormal": "异常",
        "disabled": "禁用",
    }[category]


def account_status_payload(account: dict[str, Any]) -> dict[str, str]:
    category = account_status_category(account)
    return {
        "status_category": category,
        "status_label": account_status_label(category),
    }
