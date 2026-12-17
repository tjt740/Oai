"""Public account directory fields used for search and login audit records."""
from __future__ import annotations

import ipaddress
import re
import unicodedata
from urllib.parse import urlsplit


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
