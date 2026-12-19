"""Aggregate current account metadata locally. No profile identifiers leave this route."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Header, Response

from api.support import require_admin
from services.account_data import beijing_time
from services.account_directory import API_AMOUNTS, missing_amounts
from services.account_service import account_service
from services.account_status import account_status_category
from services.openai_api_key_service import account_identity, openai_api_key_service
from utils.timezone import beijing_now

# Match the plan labels used by account management. Ignore custom names and identifiers.
_PLANS = {
    "free": "Free",
    "go": "Go",
    "plus": "Plus",
    "pro": "Pro 200",
    "pro200": "Pro 200",
    "pro100": "Pro 100",
    "prolite": "Pro 100",
    "pro500": "Pro 500",
    "promax": "Pro 500",
    "team": "Team",
    "business": "Business",
    "enterprise": "Enterprise",
    "edu": "Edu",
}


def _plan(value: object) -> str:
    slug = re.sub(r"[\s_-]+", "", str(value or "").casefold()).removeprefix("chatgpt")
    return _PLANS.get(slug, "其他" if slug else "未知")


def _expiry(value: object, now: datetime) -> str:
    stamp = beijing_time(value)
    if not stamp:
        return "unknown"
    seconds = (datetime.fromisoformat(stamp) - now).total_seconds()
    if seconds <= 0:
        return "expired"
    if seconds <= 7 * 86400:
        return "week"
    return "month" if seconds <= 30 * 86400 else "later"


def _empty(plan: str) -> dict:
    return {
        "plan": plan,
        "count": 0,
        "normal": 0,
        "limited": 0,
        "abnormal": 0,
        "disabled": 0,
        "keys": 0,
        "read": 0,
        "amounts": {},
        "today": 0,
        "week": 0,
        "month": 0,
        "last_created": "",
        "last_checked": "",
    }


def build_overview(accounts: list[dict], records: dict, now: datetime) -> dict:
    # Creation dates are calendar days in Beijing. Expiry windows use the exact time.
    now = now.replace(tzinfo=None, microsecond=0)
    today = now.date()
    days = {(today - timedelta(days=i)).isoformat(): 0 for i in reversed(range(30))}
    week_start = (today - timedelta(days=6)).isoformat()
    today_str = today.isoformat()
    totals = _empty("合计")
    missing = dict.fromkeys(API_AMOUNTS, 0)
    incomplete = 0
    plans: dict[str, dict] = {}
    expiries = {"keys": Counter(), "credits": Counter()}
    for account in accounts:
        raw = records.get(account_identity(account))
        record = raw if isinstance(raw, dict) else {}
        plan = _plan(account.get("type"))
        if plan not in plans:
            plans[plan] = _empty(plan)
        status = account_status_category(account)
        created = beijing_time(account.get("created_at"))
        checked = beijing_time(record.get("last_checked_at"))
        day = created[:10]
        if day in days:
            days[day] += 1
        has_key = bool(record.get("has_key"))
        absent = missing_amounts(record)
        values = {name: Decimal(str(record[name])) for name in API_AMOUNTS if name not in absent}
        if absent:
            incomplete += 1
            for name in absent:
                missing[name] += 1
        currency = str(record.get("currency") or "USD").strip().upper()
        if not re.fullmatch("[A-Z]{3}", currency):
            currency = "其他"
        if has_key:
            expiry = _expiry(record.get("key_expires_at"), now)
            if expiry == "unknown" and record.get("key_never_expires"):
                expiry = "permanent"
            expiries["keys"][expiry] += 1
        if values.get("balance", 0) > 0:
            expiries["credits"][_expiry(record.get("credit_expires_at"), now)] += 1
        for item in (plans[plan], totals):
            item["count"] += 1
            item[status] += 1
            item["keys"] += has_key
            item["read"] += "balance" in values
            item["last_created"] = max(item["last_created"], created)
            item["last_checked"] = max(item["last_checked"], checked)
            if day in days:
                item["today"] += day == today_str
                item["week"] += day >= week_start
                item["month"] += 1
            if values:
                amounts = item["amounts"].setdefault(currency, {})
                for key, amount in values.items():
                    amounts[key] = amounts.get(key, Decimal(0)) + amount
    return {
        "as_of": now.isoformat(sep=" "),
        "missing": missing,
        "incomplete": incomplete,
        "totals": totals,
        "plans": sorted(plans.values(), key=lambda item: (-item["count"], item["plan"])),
        "days": [{"date": day, "count": count} for day, count in days.items()],
        "expiry": expiries,
    }


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/accounts/overview")
    def account_overview(response: Response, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        response.headers["Cache-Control"] = "private, no-store"
        accounts = account_service.list_accounts()
        return build_overview(accounts, openai_api_key_service.overview_records(), beijing_now())

    return router
