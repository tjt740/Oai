"""Account directory search, ordering and login audit fields."""
from __future__ import annotations

import ipaddress
import math
import re
import unicodedata
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlsplit


AccountSortField = Literal[
    "api_quota", "api_balance", "api_used", "created_at", "recharge_time",
    "claim_available_at", "claim_countdown", "last_checked_at", "credit_expiry", "key_expiry",
]
_AMOUNT_FIELDS = {"api_quota": "total_granted", "api_balance": "balance", "api_used": "total_used"}


def _timestamp(value: object) -> float | None:
    if type(value) in (int, float):
        if value <= 0 or not math.isfinite(value):
            return None
        return value / 1000 if value > 10_000_000_000 else value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        stamp = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if stamp.tzinfo is None:  # AccountService stores UTC creation times without a suffix.
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def directory_sort_value(item: dict, summary: dict, field: AccountSortField) -> float | None:
    if field in _AMOUNT_FIELDS:
        value = summary.get(_AMOUNT_FIELDS[field])
        return value if type(value) in (int, float) and math.isfinite(value) else None
    if field == "created_at":
        return _timestamp(item.get("created_at"))
    if field == "last_checked_at":
        return _timestamp(summary.get("last_checked_at"))
    if field == "credit_expiry":
        return _timestamp(summary.get("credit_expires_at"))
    if field == "key_expiry":
        if not summary.get("has_key"):
            return None
        expiry = _timestamp(summary.get("key_expires_at"))
        return math.inf if expiry is None and summary.get("key_never_expires") else expiry

    # The claim deadline adds seven days to the last payment for every row.
    # Subtracting the same current time for the countdown also preserves order.
    info = item.get("recharge_info")
    if not isinstance(info, dict):
        return None
    payments = (info.get("latest_subscription"), info.get("latest_credit"))
    times = (_timestamp(record.get("paid_at")) for record in payments if isinstance(record, dict))
    return max((stamp for stamp in times if stamp is not None), default=None)


def login_ip(value: object) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    if "%" not in raw:
        try:
            return str(ipaddress.ip_address(raw))
        except ValueError:
            pass
    raise ValueError("请填写有效的登录 IPv4 或 IPv6 地址")


def login_socks5(value: object) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlsplit(raw if "://" in raw else "socks5://" + raw)
        host, port = parsed.hostname, parsed.port
        if (parsed.scheme in {"socks5", "socks5h"} and host and port
                and re.fullmatch(r"[A-Za-z0-9.:_-]+", host)):
            address = f"[{host}]" if ":" in host else host
            return f"{address}:{port}"
    except ValueError:
        pass
    raise ValueError("请填写 SOCKS5 主机和端口，如 127.0.0.1:1080")


def network_record(item: dict, *, strict: bool = False) -> dict[str, str]:
    """Never persist or return authentication details with an audit endpoint."""
    result = {}
    for field, parse in (("login_ip", login_ip), ("login_socks5", login_socks5)):
        if item.get(field) is None:
            continue
        try:
            result[field] = parse(item[field])
        except ValueError:
            if strict:
                raise
            result[field] = ""
    for field in ("login_network_at", "login_ip_source"):
        if item.get(field) is not None:
            result[field] = str(item[field] or "")[:64]
    return result


def _fold(value: object) -> str:
    return unicodedata.normalize("NFKC", str(value or "")).casefold()


def _compact(value: str) -> str:
    return re.sub(r"[\W_]+", "", value)


def search_terms(keyword: str) -> list[tuple[str, str]]:
    return [(term, _compact(term)) for term in _fold(keyword).split()]


def matches_directory(item: dict, terms: list[tuple[str, str]], group_name: str, masked_key: str, status: str) -> bool:
    if not terms:
        return True
    network = network_record(item)
    values = [item.get(k) for k in ("email", "user_id", "account_id", "type", "source_type", "status", "group_id")]
    values.extend([group_name, status, masked_key, *network.values()])
    if network.get("login_socks5"):
        values.append("socks5")
    fields = [_fold(value) for value in values if value]
    compact = [_compact(value) for value in fields]
    return all(any(term in field for field in fields)
               or (part and any(part in field for field in compact)) for term, part in terms)
