from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, StrictBool, field_validator, model_validator

from api.batch_login import BatchLoginAccount, BatchLoginRequest, _run_batch_login
from api.support import require_admin
from services.account_data import text as profile_text
from services.account_directory import (
    AccountSortField, ClaimStatus, MissingAPIField, claim_state, directory_sort_value,
    directory_timestamp, has_api_value, matches_directory, missing_amounts, network_record, search_terms,
)
from services.account_events import account_events
from services.account_service import account_service
from services.balance_refresh import balance_refresh
from services.account_status import (
    account_status_category,
    account_status_label,
    account_status_payload,
)
from services.config import config
from services.import_source import Original
from services.oauth_login_service import OAuthLoginError, oauth_login_service
from services.openai_api_key_service import (
    OpenAIAPIKeyError,
    account_identity,
    openai_api_key_service,
)
from services.openai_billing_service import OpenAIBillingError, openai_billing_service
from services import recharge_automation


class DirectoryFilters(BaseModel):
    keyword: str = ""
    api_missing: MissingAPIField | None = None
    status: str = "all"
    claim_status: ClaimStatus | Literal["all"] = "all"
    group_id: str = "all"
    emails: list[str] | None = Field(default=None, min_length=1, max_length=10000)
    created_from: int | None = Field(default=None, ge=0)
    created_until: int | None = Field(default=None, ge=0)
    sort_by: AccountSortField | None = None
    sort_order: Literal["asc", "desc"] = "desc"

    @field_validator("emails")
    @classmethod
    def unique_emails(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        unique = {}
        for value in values:
            email = value.strip()
            if len(email) > 320 or not re.fullmatch(r"[^\s@]+@[^\s@]+", email):
                raise ValueError("请每行填写一个完整邮箱")
            unique.setdefault(email.casefold(), email)
        return list(unique.values())

    @model_validator(mode="after")
    def check_range(self):
        if self.created_from is not None and self.created_until is not None and self.created_from >= self.created_until:
            raise ValueError("开始时间不能晚于结束时间")
        return self


class DirectoryQuery(DirectoryFilters):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=500, ge=1, le=500)


class DirectoryExport(DirectoryFilters, extra="forbid"):
    scope: Literal["selected", "filtered"]
    profile_ids: list[str] | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def check_selection(self):
        if (self.scope == "selected") != (self.profile_ids is not None):
            raise ValueError("导出范围与所选账号不一致")
        return self


class ClaimUpdate(BaseModel, extra="forbid"):
    profile_ids: list[str] = Field(min_length=1, max_length=500)
    claimed: StrictBool


class RestoreOriginals(BaseModel, extra="forbid"):
    profile_ids: list[str] = Field(min_length=1, max_length=10000)
    source_text: str = Field(min_length=1, max_length=4_000_000)


class AccountCreateRequest(BaseModel):
    tokens: list[str] = Field(default_factory=list)
    accounts: list[dict[str, Any]] = Field(default_factory=list)
    refresh: bool = True
    return_items: bool = True
    duplicate_mode: Literal["skip", "overwrite"] = "overwrite"


class AccountDeleteRequest(BaseModel):
    tokens: list[str] = Field(default_factory=list)


class AccountImportCleanupRequest(BaseModel):
    access_tokens: list[str] = Field(default_factory=list)
    remove: bool = False


class AccountRefreshRequest(BaseModel):
    access_tokens: list[str] = Field(default_factory=list)


class AccountAPIKeyRequest(BaseModel):
    access_token: str = ""
    # Optional one-time credentials for headless Platform re-authorization.
    # They are used by the protocol login core and are never persisted.
    password: str = ""
    totp_secret: str = ""
    otp_url: str = ""
    proxy: str = ""


class AccountAPIKeyAutoRequest(AccountAPIKeyRequest):
    enabled: bool = False


class AccountSummaryRequest(BaseModel):
    access_token: str = ""
    email: str = ""
    user_id: str = ""


class AccountUpdateRequest(BaseModel):
    login_ip: str | None = None
    login_socks5: str | None = None
    access_token: str = ""
    type: str | None = None
    source_type: str | None = None
    status: str | None = None
    proxy: str | None = None
    group_id: str | None = None


class AccountBatchUpdateRequest(BaseModel):
    access_tokens: list[str] = Field(default_factory=list)
    status: str | None = None


class AccountGroupBindRequest(BaseModel):
    access_tokens: list[str] = Field(default_factory=list)
    group_id: str = ""


class AccountGroupRequest(BaseModel):
    id: str = ""
    name: str = ""
    proxy: str = ""
    proxy_group_id: str = ""
    enabled: bool = True
    notes: str = ""
    create_only: bool = False


class OAuthLoginStartRequest(BaseModel):
    """起始 OAuth 桥。email_hint 可选，仅用于让 OpenAI 登录页预填邮箱。"""
    email_hint: str = ""


class OAuthLoginFinishRequest(BaseModel):
    """提交 callback。callback 既可以是完整 URL 也可以只填 code。"""
    session_id: str = ""
    callback: str = ""


def _account_payload_token(item: dict[str, Any]) -> str:
    return str(item.get("access_token") or item.get("accessToken") or "").strip()


def _unique_tokens(tokens: list[str]) -> list[str]:
    return list(dict.fromkeys(str(token or "").strip() for token in tokens if str(token or "").strip()))


def _clean_text(value: object) -> str:
    return str(value or "").strip()


def _slug_id(value: object) -> str:
    raw = _clean_text(value).lower()
    chars: list[str] = []
    for char in raw:
        if char.isalnum() or char in {"-", "_"}:
            chars.append(char)
        elif char.isspace():
            chars.append("-")
    return "".join(chars).strip("-_")


def _config_dict_list(key: str) -> list[dict[str, Any]]:
    raw = config.get().get(key)
    if not isinstance(raw, list):
        return []
    return [dict(item) for item in raw if isinstance(item, dict)]


def _account_group_id(value: object) -> str:
    return _slug_id(value)


def _account_group_proxy_reference(proxy: object, proxy_group_id: object = "") -> str:
    raw = _clean_text(proxy)
    if raw.lower() == "global":
        return ""
    if raw:
        return raw
    legacy_group_id = _clean_text(proxy_group_id)
    return f"group:{legacy_group_id}" if legacy_group_id else ""


def _proxy_group_id_from_reference(proxy: object) -> str:
    raw = _clean_text(proxy)
    if raw.lower().startswith("group:"):
        return _clean_text(raw.split(":", 1)[1])
    return ""


def _account_group_payload(groups: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    accounts = account_service.list_accounts()
    counts: dict[str, int] = {}
    for account in accounts:
        group_id = _clean_text(account.get("group_id"))
        if group_id:
            counts[group_id] = counts.get(group_id, 0) + 1
    normalized_groups = []
    for group in groups if groups is not None else _config_dict_list("account_groups"):
        group_id = _account_group_id(group.get("id"))
        if not group_id:
            continue
        proxy = _account_group_proxy_reference(group.get("proxy"), group.get("proxy_group_id"))
        normalized_groups.append(
            {
                "id": group_id,
                "name": _clean_text(group.get("name")) or group_id,
                "proxy": proxy,
                "proxy_group_id": _proxy_group_id_from_reference(proxy),
                "enabled": bool(group.get("enabled", True)),
                "notes": _clean_text(group.get("notes")),
                "account_count": counts.get(group_id, 0),
            }
        )
    return {
        "groups": normalized_groups,
        "proxy_groups": _config_dict_list("proxy_groups"),
    }


def _upsert_account_group(body: AccountGroupRequest) -> dict[str, Any]:
    group_id = _account_group_id(body.id or body.name)
    if not group_id:
        raise ValueError("account group id is required")
    groups = _config_dict_list("account_groups")
    exists = any(_account_group_id(group.get("id")) == group_id for group in groups)
    if body.create_only and exists:
        raise ValueError("account group already exists")
    proxy = _account_group_proxy_reference(body.proxy, body.proxy_group_id)
    item = {
        "id": group_id,
        "name": body.name.strip() or group_id,
        "proxy": proxy,
        "proxy_group_id": _proxy_group_id_from_reference(proxy),
        "enabled": body.enabled,
        "notes": body.notes.strip(),
    }
    next_groups = [group for group in groups if _account_group_id(group.get("id")) != group_id]
    next_groups.append(item)
    updated = config.update({"account_groups": next_groups})
    return {"group": item, **_account_group_payload(updated.get("account_groups", []))}


def _account_for_api(account: dict[str, Any], *, summary: dict[str, Any] | None = None) -> dict[str, Any]:
    # Old records remain intact on disk. Omit retired metadata from the UI.
    item = {
        key: value for key, value in account.items()
        if not key.startswith(("checkout_", "image_", "pix_", "upi_"))
        and key not in {"quota", "limits_progress", "restore_at", "default_model_slug"}
    }
    for key in (
        "import_original",
        "original_text",
        "password",
        "totp_secret",
        "otp_url",
        "cookie_header",
        "session_token",
        "refresh_token",
        "id_token",
        "platform_access_token",
        "platform_refresh_token",
        "platform_id_token",
        "platform_error",
        "api_key",
    ):
        item.pop(key, None)
    return {
        **item,
        **network_record(item),
        "openai_api_key": summary if summary is not None else openai_api_key_service.summary_for_account(item),
        **account_status_payload(item),
    }


def _accounts_for_api(items: object) -> list[dict[str, Any]]:
    return [_account_for_api(item) for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _status_matches_filter(account: dict[str, Any], status_filter: str) -> bool:
    status_filter = status_filter.strip().lower()
    if not status_filter or status_filter == "all":
        return True
    if status_filter in {"normal", "limited", "abnormal", "disabled"}:
        return account_status_category(account) == status_filter
    status = _clean_text(account.get("status"))
    status_map = {
        "normal": "\u6b63\u5e38",
        "limited": "\u9650\u6d41",
        "abnormal": "\u5f02\u5e38",
        "disabled": "\u7981\u7528",
    }
    expected = status_map.get(status_filter)
    return status == expected if expected else status.lower() == status_filter


def _directory_matches(items, filters: DirectoryFilters, labels, *, now: float, pending: list[float] | None = None):
    terms = search_terms(filters.keyword)
    emails = {email.casefold() for email in filters.emails or []}
    start, end = filters.created_from, filters.created_until
    groups = {
        _account_group_id(g.get("id")): g.get("name", "") for g in _config_dict_list("account_groups")
    } if terms else {}
    for item in items:
        if emails and _clean_text(item.get("email")).casefold() not in emails:
            continue
        if start is not None or end is not None:
            created = directory_timestamp(item.get("created_at"))
            if created is None or (start is not None and created < start) or (end is not None and created >= end):
                continue
        if not _status_matches_filter(item, filters.status) or not _account_matches_group(item, filters.group_id):
            continue
        label = labels.get(account_identity(item), {}) if terms or filters.api_missing else {}
        if filters.api_missing and has_api_value(label, filters.api_missing):
            continue
        if terms:
            group = _clean_text(item.get("group_id"))
            if not matches_directory(
                item, terms, groups.get(group, "") if group else "未分组",
                label.get("masked_key", "") + " " + label.get("api_key", ""), account_status_label(account_status_category(item)),
            ):
                continue
        state, deadline = claim_state(item, now)
        if pending is not None and state == "unavailable" and deadline is not None:
            pending.append(deadline)
        if filters.claim_status != "all" and filters.claim_status != state:
            continue
        yield {**item, "claim_status": state, "claim_available_at": deadline}


def _checked_network(item: dict) -> dict:
    try:
        return network_record(item, strict=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc


def _account_matches_group(account: dict[str, Any], group_id: str) -> bool:
    group_id = group_id.strip()
    if not group_id or group_id == "all":
        return True
    current = _clean_text(account.get("group_id"))
    if group_id == "__ungrouped__":
        return not current
    return current == group_id


def _directory_rows(items: list[dict], filters: DirectoryFilters, summaries: dict, *,
                    now: float, pending: list[float] | None = None) -> list[dict]:
    rows = list(_directory_matches(items, filters, summaries, now=now, pending=pending))
    field = filters.sort_by
    if field is not None:
        def sort_key(item: dict) -> tuple[bool, float]:
            value = directory_sort_value(item, summaries.get(account_identity(item), {}), field)
            if value is None:
                return True, 0
            return False, -value if filters.sort_order == "desc" else value

        rows.sort(key=sort_key)
    elif filters.emails:
        positions = {email.casefold(): i for i, email in enumerate(filters.emails)}
        rows.sort(key=lambda item: positions[_clean_text(item.get("email")).casefold()])
    return rows


def _accounts_page(query: DirectoryQuery) -> dict[str, Any]:
    items = account_service.list_accounts()
    summaries = openai_api_key_service.directory_summaries()
    empty_summary = openai_api_key_service.summary({})
    now = time.time()
    # A pending account can enter an empty "available" result without a write or event.
    pending = [] if query.claim_status in ("available", "unavailable") else None
    filtered = _directory_rows(items, query, summaries, now=now, pending=pending)
    batch = None
    if query.emails:
        found = {_clean_text(item.get("email")).casefold() for item in filtered}
        batch = {
            "matched": len(found), "total": len(query.emails),
            "unmatched": [email for email in query.emails if email.casefold() not in found],
        }
    start = (query.page - 1) * query.page_size
    page_rows = filtered[start:start + query.page_size]
    if pending is None:
        pending = [row["claim_available_at"] for row in page_rows
                   if row["claim_status"] == "unavailable" and row["claim_available_at"] is not None]
    return {
        "items": [_account_for_api(item, summary=summaries.get(account_identity(item), empty_summary))
                  for item in page_rows],
        "claim_refresh_ms": int((min(pending) - now) * 1000) + 1 if pending else None,
        "total": len(filtered),
        "all_total": len(items),
        "page": query.page,
        "page_size": query.page_size,
        "batch": batch,
    }


def _import_abnormal_tokens(access_tokens: list[str]) -> list[str]:
    tokens = _unique_tokens(access_tokens)
    result: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        account = account_service.get_account(token)
        if not account or not _status_matches_filter(account, "abnormal"):
            continue
        current_token = _clean_text(account.get("access_token")) or token
        if current_token and current_token not in seen:
            seen.add(current_token)
            result.append(current_token)
    return result


def _headless_reauthorize(account: dict[str, Any], body: AccountAPIKeyRequest) -> dict[str, Any]:
    """Refresh one existing account through the browser-free protocol core."""
    email = _clean_text(account.get("email"))
    if not email:
        raise HTTPException(status_code=400, detail={"error": "账号缺少邮箱，无法无头重新登录"})
    if not body.password.strip() and not body.otp_url.strip():
        raise HTTPException(status_code=400, detail={"error": "请输入账号密码或收码 API"})

    saved_proxy = account.get("proxy") if isinstance(account.get("proxy"), str) else ""
    proxy = body.proxy.strip() or (saved_proxy if "://" in saved_proxy else "")
    login_request = BatchLoginRequest(
        accounts=[BatchLoginAccount(
            email=email,
            password=body.password,
            totp_secret=body.totp_secret,
            otp_url=body.otp_url,
            proxy=proxy,
        )],
        proxy=proxy,
        concurrency=1,
    )
    response = _run_batch_login(login_request)
    results = response.get("results") or []
    item = results[0] if results and isinstance(results[0], dict) else {}
    if not item.get("ok"):
        detail = _clean_text(item.get("error")) or "无头登录失败，请检查账号信息和网络代理"
        raise HTTPException(status_code=400, detail={"error": detail})
    new_token = _clean_text(item.get("access_token"))
    if not new_token:
        raise HTTPException(status_code=502, detail={"error": "无头登录成功，但登录核心没有返回账号会话"})
    if not _clean_text(item.get("platform_access_token")) or not _clean_text(item.get("platform_refresh_token")):
        detail = _clean_text(item.get("platform_error")) or "登录核心未返回 Platform 授权"
        raise HTTPException(status_code=400, detail={"error": f"无头登录成功，但 Platform 授权失败：{detail}"})

    old_token = _account_payload_token(account)
    cleaned = {
        **account,
        "email": email,
        "access_token": new_token,
        "account_id": _clean_text(item.get("account_id")) or _clean_text(account.get("account_id")),
        "type": _clean_text(item.get("plan")) or _clean_text(account.get("type")) or "free",
        "source_type": "batch-login",
        "status": "正常",
        "proxy": proxy,
        "session_token": _clean_text(item.get("session_token")),
        "cookie_header": _clean_text(item.get("cookie_header")),
        "login_ip": _clean_text(item.get("login_ip")),
        "login_socks5": _clean_text(item.get("login_socks5")),
        "login_ip_source": _clean_text(item.get("login_ip_source")),
        "login_network_at": _clean_text(item.get("login_network_at")),
    }
    for key in ("platform_access_token", "platform_refresh_token", "platform_id_token", "platform_error"):
        cleaned.pop(key, None)
    account_service.add_account_items([cleaned], return_items=False)
    if old_token and old_token != new_token:
        account_service.delete_accounts([old_token], return_items=False, archive=False)
    openai_api_key_service.import_credentials({**item, "email": email})
    updated = account_service.get_account(new_token)
    if updated is None:
        raise HTTPException(status_code=500, detail={"error": "无头登录成功，但账号更新失败，请刷新列表后重试"})
    return updated


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/accounts/events")
    async def account_change_events(request: Request, authorization: str | None = Header(default=None)):
        require_admin(authorization)

        async def stream():
            revision = account_events.snapshot()
            yield f'event: ready\ndata: {{"revision":{revision}}}\n\n'
            while not await request.is_disconnected():
                changed = await run_in_threadpool(account_events.wait_for_change, revision, 15)
                if changed == revision:
                    yield ': keepalive\n\n'
                    continue
                revision = changed
                yield f'event: accounts\ndata: {{"revision":{revision}}}\n\n'

        return StreamingResponse(stream(), media_type='text/event-stream', headers={
            'Cache-Control': 'no-cache, no-transform',
            'X-Accel-Buffering': 'no',
        })

    @router.get("/api/accounts")
    def get_accounts(query: DirectoryQuery = Query(), authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return _accounts_page(query)

    @router.post("/api/accounts/search")
    def search_accounts(body: DirectoryQuery, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return JSONResponse(_accounts_page(body), headers={"Cache-Control": "no-store"})

    @router.post("/api/accounts/claim-status")
    def set_claim_status(body: ClaimUpdate, authorization: str | None = Header(default=None)):
        admin = require_admin(authorization)
        try:
            updated = account_service.set_claimed(body.profile_ids, body.claimed, str(admin["name"]))
        except ValueError as exc:
            raise HTTPException(409, detail={"error": str(exc)}) from exc
        return {"updated": updated}

    def export_rows(body: DirectoryExport):
        summaries = openai_api_key_service.directory_summaries() if body.keyword or body.sort_by or body.api_missing else {}
        rows = _directory_rows(account_service.list_accounts(), body, summaries, now=time.time())
        if body.scope == "selected":
            ids = set(body.profile_ids or [])
            rows = [item for item in rows if item.get("profile_id") in ids]
            if not ids or {item["profile_id"] for item in rows} != ids or len(rows) != len(ids):
                raise HTTPException(409, detail={"error": "所选账号已变更，请刷新后重新选择"})
        return rows

    @router.post("/api/accounts/original-export")
    def export_originals(body: DirectoryExport, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        rows = export_rows(body)
        if not rows:
            raise HTTPException(409, detail={"error": "当前范围没有可导出的账号"})
        headers = {"Cache-Control": "no-store"}
        missing = [{"id": row["profile_id"], "email": profile_text(row.get("email"))}
                   for row in rows if not row.get("import_original")]
        if missing:
            return JSONResponse({"missing": missing}, headers=headers)
        try:
            text = account_service.export_originals(rows)
        except ValueError as exc:
            raise HTTPException(409, detail={"error": str(exc)}) from exc
        return JSONResponse({"text": text, "count": len(rows)}, headers=headers)

    @router.post("/api/accounts/restore-originals")
    def restore_originals(body: RestoreOriginals, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            saved = account_service.restore_originals(body.profile_ids, body.source_text)
        except ValueError as exc:
            raise HTTPException(409, detail={"error": str(exc)}) from exc
        except OSError as exc:
            raise HTTPException(500, detail={"error": "原文保存失败，请检查存储和原文密钥"}) from exc
        return JSONResponse({"saved": saved}, headers={"Cache-Control": "no-store"})

    @router.post("/api/accounts/profile-export")
    def export_profiles(body: DirectoryExport, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        rows = export_rows(body)
        # Project only fields used by the profile file, never the full directory payload.
        fields = ("email", "account_id", "user_id", "type")
        items = [{key: profile_text(row.get(key)) for key in fields} for row in rows]
        return JSONResponse({"items": items}, headers={"Cache-Control": "no-store"})

    @router.get("/api/accounts/key-labels")
    def key_labels(filters: DirectoryFilters = Query(), authorization: str | None = Header(default=None)):
        require_admin(authorization)
        labels = openai_api_key_service.directory_labels()
        matches = _directory_matches(account_service.list_accounts(), filters, labels, now=time.time())
        rows = []
        for account in matches:
            label = labels.get(account_identity(account))
            if label and label.get("masked_key"):
                rows.append({"email": _clean_text(account.get("email")),
                             **{k: label.get(k) for k in ("masked_key", "balance", "currency")}})
        return {"items": rows}

    @router.get("/api/accounts/key-export")
    def key_export(filters: DirectoryFilters = Query(), authorization: str | None = Header(default=None)):
        return filtered_keys(filters, authorization)

    @router.post("/api/accounts/key-export")
    def filtered_keys(filters: DirectoryFilters, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        labels = openai_api_key_service.directory_labels(include_keys=True)
        matches = _directory_matches(account_service.list_accounts(), filters, labels, now=time.time())
        rows = []
        for account in matches:
            label = labels.get(account_identity(account))
            if label and label.get("api_key"):
                rows.append({"email": _clean_text(account.get("email")),
                             **{k: label.get(k) for k in ("api_key", "masked_key", "balance", "currency")}})
        return JSONResponse({"items": rows}, headers={"Cache-Control": "no-store"})

    @router.post("/api/accounts/row-summary")
    async def row_summary(body: AccountSummaryRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        email, user_id = body.email.strip().casefold(), body.user_id.strip()
        if not email and not user_id:
            raise HTTPException(status_code=400, detail={"error": "该账号没有可用于定位的邮箱或用户 ID"})
        rows = [item for item in account_service.list_accounts()
                if (not email or _clean_text(item.get("email")).casefold() == email)
                and (not user_id or _clean_text(item.get("user_id")) == user_id)]
        if len(rows) != 1:
            raise HTTPException(status_code=409 if rows else 404, detail={"error": "无法唯一定位账号，请刷新列表"})
        account = rows[0]
        summary = openai_api_key_service.summary_for_account(account)
        public_fields = ("has_key", "masked_key", "key_name", "created_at", "key_expires_at", "key_never_expires",
                         "has_platform_credentials", "auto_extract", "balance", "total_granted", "total_used",
                         "credit_expires_at", "currency", "last_checked_at", "status")
        return {
            "openai_api_key": {key: summary[key] for key in public_fields if key in summary},
            **network_record(account),
        }

    @router.post("/api/accounts/balances/refresh", status_code=202)
    def refresh_balances(authorization: str | None = Header(default=None), missing_only: bool = False):
        owner = str(require_admin(authorization).get("id") or "admin")
        accounts = account_service.list_accounts()
        if missing_only:
            records = openai_api_key_service.overview_records()
            accounts = [
                account for account in accounts
                if missing_amounts(records.get(account_identity(account), {}))
            ]
            if not accounts:
                raise HTTPException(409, detail={"error": "已无缺失的额度数据，请刷新概览"})
        task = balance_refresh.start(
            owner, accounts, openai_api_key_service.refresh,
            openai_api_key_service.summary_for_account,
            lambda account: account_service.get_account(_account_payload_token(account)),
        )
        return JSONResponse(task, status_code=202, headers={"Cache-Control": "no-store"})

    @router.get("/api/accounts/balances/progress")
    async def balance_progress(authorization: str | None = Header(default=None)):
        owner = str(require_admin(authorization).get("id") or "admin")
        return JSONResponse({"task": balance_refresh.latest(owner)}, headers={"Cache-Control": "no-store"})

    @router.post("/api/accounts/refresh-key")
    async def refresh_key(body: AccountSummaryRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        if body.access_token:
            account = account_service.get_account(body.access_token)
            rows = [account] if account else []
        else:
            email, user_id = body.email.strip().casefold(), body.user_id.strip()
            if not email and not user_id:
                raise HTTPException(status_code=400, detail={"error": "缺少账号标识"})
            rows = [item for item in account_service.list_accounts()
                    if (not email or _clean_text(item.get("email")).casefold() == email)
                    and (not user_id or _clean_text(item.get("user_id")) == user_id)]
        if len(rows) != 1:
            raise HTTPException(status_code=409 if rows else 404, detail={"error": "无法唯一定位账号，请刷新列表"})
        account = rows[0]
        failure = ""
        try:
            result = await run_in_threadpool(openai_api_key_service.refresh, account)
            failure = _clean_text(result.get("warning")) if isinstance(result, dict) else ""
        except OpenAIAPIKeyError as exc:
            failure = str(exc)
        except Exception:
            failure = "上游连接失败，请稍后重试"
        return JSONResponse({
            "openai_api_key": openai_api_key_service.summary_for_account(account),
            "refresh_error": failure,
            **network_record(account),
        }, headers={"Cache-Control": "no-store"})

    @router.get("/api/account-groups")
    async def list_account_groups(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return _account_group_payload()

    @router.post("/api/account-groups")
    async def save_account_group(body: AccountGroupRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            return _upsert_account_group(body)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.delete("/api/account-groups/{group_id}")
    async def delete_account_group(group_id: str, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        normalized = _account_group_id(group_id)
        groups = _config_dict_list("account_groups")
        next_groups = [group for group in groups if _account_group_id(group.get("id")) != normalized]
        if len(next_groups) == len(groups):
            raise HTTPException(status_code=404, detail={"error": "account group not found"})
        updated = config.update({"account_groups": next_groups})
        for account in account_service.list_accounts():
            if _clean_text(account.get("group_id")) == normalized:
                account_service.update_account(account.get("access_token", ""), {"group_id": ""}, quiet=True)
        return {
            "deleted": normalized,
            **_account_group_payload(updated.get("account_groups", [])),
            "items": _accounts_for_api(account_service.list_accounts()),
        }

    @router.post("/api/accounts")
    async def create_accounts(body: AccountCreateRequest, authorization: str | None = Header(default=None)):
        creator = str(require_admin(authorization)["name"])
        existing_accounts = account_service.list_accounts()
        existing_tokens = {_account_payload_token(item) for item in existing_accounts}
        existing_emails = {_clean_text(item.get("email")).lower() for item in existing_accounts if _clean_text(item.get("email"))}
        duplicate_skipped = 0
        account_payloads = []
        credential_payloads = []
        for item in body.accounts:
            if not isinstance(item, dict):
                continue
            email = _clean_text(item.get("email")).lower()
            token = _account_payload_token(item)
            if body.duplicate_mode == "skip" and ((token and token in existing_tokens) or (email and email in existing_emails)):
                duplicate_skipped += 1
                continue
            cleaned = dict(item)
            cleaned.pop("import_original", None)
            cleaned.pop("_original", None)
            raw = cleaned.pop("original_text", None)
            if raw is not None:
                if not isinstance(raw, str) or not token or len(raw) > 4_000_000:
                    raise HTTPException(400, detail={"error": "请检查导入原文"})
                if raw.lstrip("\ufeff").strip() != token:
                    try:
                        session = json.loads(raw.lstrip("\ufeff"))
                    except (ValueError, RecursionError):
                        session = None
                    if not isinstance(session, dict) or _account_payload_token(session) != token:
                        raise HTTPException(400, detail={"error": "原文与导入账号不一致"})
                cleaned["_original"] = Original(raw, time.time_ns())
            cleaned.pop("recharge_info", None)
            # Manual claim records may only be set by the administrator action.
            for key in ("claim_status", "claim_available_at", "claimed_at", "claimed_by"):
                cleaned.pop(key, None)
            cleaned["created_by_admin"] = creator
            cleaned.update(_checked_network(item))
            for key in ("platform_access_token", "platform_refresh_token", "platform_id_token", "platform_error"):
                cleaned.pop(key, None)
            account_payloads.append(cleaned)
            if not cleaned.get("login_failed"):
                credential_payloads.append({k: v for k, v in item.items() if k != "original_text"})

        source_tokens = []
        for token in _unique_tokens(body.tokens):
            if body.duplicate_mode == "skip" and account_service.get_account(token):
                duplicate_skipped += 1
                continue
            source_tokens.append(token)

        replaced_tokens: list[str] = []
        for payload in account_payloads:
            email = _clean_text(payload.get("email")).lower()
            new_token = _account_payload_token(payload)
            if not email or not new_token:
                continue
            for existing in existing_accounts:
                old_token = _account_payload_token(existing)
                if _clean_text(existing.get("email")).lower() != email or not old_token or old_token == new_token:
                    continue
                replaced_tokens.append(old_token)
                payload["created_by_admin"] = existing.get("created_by_admin", "")
                for field in ("import_original", "proxy", "group_id", "created_at", "login_ip", "login_socks5", "login_network_at",
                              "login_ip_source", "claimed_at", "claimed_by", "recharge_info"):
                    if field.startswith("login_") and payload.get("login_network_at"):
                        continue
                    if payload.get(field) in (None, "") and existing.get(field) not in (None, ""):
                        payload[field] = existing[field]
        replaced_tokens = _unique_tokens(replaced_tokens)
        payload_tokens = [_account_payload_token(item) for item in account_payloads]
        tokens = _unique_tokens([*source_tokens, *payload_tokens])
        if not tokens:
            if duplicate_skipped:
                return {
                    "added": 0,
                    "skipped": duplicate_skipped,
                    "refreshed": 0,
                    "errors": [],
                    "items": _accounts_for_api(existing_accounts) if body.return_items else [],
                }
            raise HTTPException(status_code=400, detail={"error": "tokens is required"})
        if account_payloads:
            result = account_service.add_account_items(account_payloads, return_items=body.return_items)
            payload_token_set = set(_unique_tokens(payload_tokens))
            extra_tokens = [token for token in source_tokens if token not in payload_token_set]
            if extra_tokens:
                extra_result = account_service.add_accounts(extra_tokens, return_items=body.return_items, created_by_admin=creator)
                result["added"] = int(result.get("added") or 0) + int(extra_result.get("added") or 0)
                result["skipped"] = int(result.get("skipped") or 0) + int(extra_result.get("skipped") or 0)
        else:
            result = account_service.add_accounts(tokens, return_items=body.return_items, created_by_admin=creator)
        result["skipped"] = int(result.get("skipped") or 0) + duplicate_skipped
        for credential_payload in credential_payloads:
            saved = account_service.get_account(_account_payload_token(credential_payload))
            openai_api_key_service.import_credentials(credential_payload, deferred=bool(saved and saved.get("deferred_key")))
        if replaced_tokens:
            # Re-authentication replaces the ChatGPT token, not the logical
            # account. Keep the independent Platform/API-key archive intact.
            account_service.delete_accounts(replaced_tokens, return_items=False, archive=False)
        failed_tokens = {_account_payload_token(item) for item in account_payloads if item.get("login_failed")}
        refresh_tokens = [token for token in tokens if token not in failed_tokens]
        if not body.refresh or not refresh_tokens:
            response = {
                **result,
                "refreshed": 0,
                "errors": [],
                "items": _accounts_for_api(result.get("items", [])) if body.return_items else [],
            }
        else:
            refresh_result = account_service.refresh_accounts(
                refresh_tokens,
                remove_invalid=False,
            )
            response = {
                **result,
                "refreshed": refresh_result.get("refreshed", 0),
                "errors": refresh_result.get("errors", []),
                "items": _accounts_for_api(refresh_result.get("items", result.get("items", []))) if body.return_items else [],
            }
        for token in refresh_tokens:
            recharge_automation.schedule(token)
        return response

    @router.delete("/api/accounts")
    async def delete_accounts(body: AccountDeleteRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        tokens = [str(token or "").strip() for token in body.tokens if str(token or "").strip()]
        if not tokens:
            raise HTTPException(status_code=400, detail={"error": "tokens is required"})
        selected_accounts = [account for token in tokens if (account := account_service.get_account(token))]
        result = account_service.delete_accounts(tokens, return_items=False)
        for account in selected_accounts:
            openai_api_key_service.remove_credentials(account)
        return result

    @router.post("/api/accounts/import-cleanup")
    async def cleanup_imported_abnormal_accounts(
            body: AccountImportCleanupRequest,
            authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        tokens = _unique_tokens(body.access_tokens)
        if not tokens:
            raise HTTPException(status_code=400, detail={"error": "access_tokens is required"})
        abnormal_tokens = _import_abnormal_tokens(tokens)
        removed = 0
        if body.remove and abnormal_tokens:
            removed = int(account_service.delete_accounts(abnormal_tokens, return_items=False).get("removed") or 0)
        return {
            "checked": len(tokens),
            "abnormal": len(abnormal_tokens),
            "removed": removed,
        }

    @router.post("/api/accounts/refresh")
    async def refresh_accounts(body: AccountRefreshRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        access_tokens = [str(token or "").strip() for token in body.access_tokens if str(token or "").strip()]
        if not access_tokens:
            access_tokens = account_service.list_tokens()
        if not access_tokens:
            raise HTTPException(status_code=400, detail={"error": "access_tokens is required"})

        progress_id = str(uuid.uuid4())

        async def _do_refresh():
            try:
                await run_in_threadpool(account_service.refresh_accounts, access_tokens, progress_id)
            except Exception as e:
                account_service.finish_refresh_progress(progress_id, error=str(e))

        asyncio.create_task(_do_refresh())

        return {"progress_id": progress_id}

    @router.get("/api/accounts/refresh/progress/{progress_id}")
    async def get_refresh_progress(progress_id: str, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        progress = account_service.get_refresh_progress(progress_id)
        if progress is None:
            raise HTTPException(status_code=404, detail={"error": "progress not found"})
        result = progress.get("result") if isinstance(progress.get("result"), dict) else None
        if result is not None:
            progress = dict(progress)
            progress["result"] = {**result, "items": _accounts_for_api(result.get("items", []))}
        return progress

    @router.post("/api/accounts/recharge-info")
    async def query_recharge_info(
            body: AccountAPIKeyRequest,
            authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        token = body.access_token.strip()
        account = account_service.get_account(token) if token else None
        if account is None:
            raise HTTPException(status_code=404, detail={"error": "account not found"})
        try:
            return await run_in_threadpool(recharge_automation.query_and_save, token)
        except OpenAIBillingError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.post("/api/accounts/subscription-credits/claim")
    async def claim_subscription_credits(body: AccountAPIKeyRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        account = account_service.get_account(body.access_token.strip())
        if not account:
            raise HTTPException(status_code=404, detail={"error": "account not found"})
        try:
            return await run_in_threadpool(openai_api_key_service.claim_subscription_credits, account)
        except OpenAIAPIKeyError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.post("/api/accounts/openai-api-key/extract")
    async def extract_openai_api_key(
            body: AccountAPIKeyRequest,
            authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        token = body.access_token.strip()
        account = account_service.get_account(token) if token else None
        if account is None:
            raise HTTPException(status_code=404, detail={"error": "account not found"})
        if body.password.strip() or body.otp_url.strip():
            account = await run_in_threadpool(_headless_reauthorize, account, body)
        try:
            result = await run_in_threadpool(openai_api_key_service.extract, account)
        except OpenAIAPIKeyError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        return {**result, "account": _account_for_api(account)}

    @router.post("/api/accounts/openai-api-key/auto")
    async def set_openai_api_key_auto(
            body: AccountAPIKeyAutoRequest,
            authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        token = body.access_token.strip()
        account = account_service.get_account(token) if token else None
        if account is None:
            raise HTTPException(status_code=404, detail={"error": "account not found"})
        if body.enabled and (body.password.strip() or body.otp_url.strip()):
            account = await run_in_threadpool(_headless_reauthorize, account, body)
            recharge_automation.schedule(account["access_token"])
        try:
            item = await run_in_threadpool(openai_api_key_service.set_auto, account, body.enabled)
        except OpenAIAPIKeyError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        return {"item": item, "account": _account_for_api(account)}

    @router.post("/api/accounts/update")
    async def update_account(body: AccountUpdateRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        access_token = str(body.access_token or "").strip()
        if not access_token:
            raise HTTPException(status_code=400, detail={"error": "access_token is required"})
        updates = {
            key: value
            for key, value in {
                "type": body.type,
                "source_type": body.source_type,
                "status": body.status,
                "proxy": body.proxy,
                "group_id": body.group_id,
                **_checked_network({"login_ip": body.login_ip, "login_socks5": body.login_socks5}),
            }.items()
            if value is not None
        }
        if not updates:
            raise HTTPException(status_code=400, detail={"error": "还没有检测到改动，请修改后再保存"})
        account = account_service.update_account(access_token, updates)
        if account is None:
            raise HTTPException(status_code=404, detail={"error": "account not found"})
        return {"item": _account_for_api(account), "items": _accounts_for_api(account_service.list_accounts())}

    @router.post("/api/accounts/batch-update")
    async def batch_update_accounts(body: AccountBatchUpdateRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        access_tokens = _unique_tokens(body.access_tokens)
        if not access_tokens:
            raise HTTPException(status_code=400, detail={"error": "access_tokens is required"})
        updates = {key: value for key, value in {"status": body.status}.items() if value is not None}
        if not updates:
            raise HTTPException(status_code=400, detail={"error": "no updates provided"})
        updated = 0
        errors: list[str] = []
        for token in access_tokens:
            account = account_service.update_account(token, updates, quiet=True)
            if account is None:
                errors.append(f"{token[:6]}... not found")
            else:
                updated += 1
        return {"updated": updated, "errors": errors, "items": _accounts_for_api(account_service.list_accounts())}

    @router.post("/api/accounts/group")
    async def bind_accounts_group(body: AccountGroupBindRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        access_tokens = _unique_tokens(body.access_tokens)
        if not access_tokens:
            raise HTTPException(status_code=400, detail={"error": "access_tokens is required"})
        group_id = "" if body.group_id.strip() == "__ungrouped__" else _account_group_id(body.group_id)
        if group_id and not any(group.get("id") == group_id for group in _account_group_payload()["groups"]):
            raise HTTPException(status_code=404, detail={"error": "account group not found"})
        updated = 0
        errors: list[str] = []
        for token in access_tokens:
            account = account_service.update_account(token, {"group_id": group_id}, quiet=True)
            if account is None:
                errors.append(f"{token[:6]}... not found")
            else:
                updated += 1
        return {
            "updated": updated,
            "errors": errors,
            "group_id": group_id,
            **_account_group_payload(),
            "items": _accounts_for_api(account_service.list_accounts()),
        }

    @router.post("/api/accounts/oauth/start")
    async def start_oauth_login(
            body: OAuthLoginStartRequest,
            authorization: str | None = Header(default=None),
    ):
        """登记一次 PKCE 会话，返回可让用户浏览器打开的 authorize URL。"""
        require_admin(authorization)
        try:
            return await run_in_threadpool(oauth_login_service.start, body.email_hint)
        except OAuthLoginError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.post("/api/accounts/oauth/finish")
    async def finish_oauth_login(
            body: OAuthLoginFinishRequest,
            authorization: str | None = Header(default=None),
    ):
        """收用户从浏览器抓回的 callback URL / code，换出 token 三件套并落盘。"""
        creator = str(require_admin(authorization)["name"])
        # 入参日志：截断敏感字段，仅保留前几位，方便排错而不泄密
        cb_preview = (body.callback or "")[:80]
        sid_preview = (body.session_id or "")[:8]
        print(
            f"[oauth-login] finish called: session_id={sid_preview}..., callback_preview={cb_preview!r}",
            flush=True,
        )
        try:
            tokens = await run_in_threadpool(oauth_login_service.finish, body.session_id, body.callback)
        except OAuthLoginError as exc:
            print(f"[oauth-login] finish rejected: {exc}", flush=True)
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

        payload = {
            "access_token": tokens["access_token"],
            "refresh_token": tokens["refresh_token"],
            "id_token": tokens["id_token"],
            "source_type": "oauth_login",
            "created_by_admin": creator,
        }
        add_result = await run_in_threadpool(account_service.add_account_items, [payload])
        refresh_result = await run_in_threadpool(
            account_service.refresh_accounts, [tokens["access_token"]]
        )
        return {
            **add_result,
            "refreshed": refresh_result.get("refreshed", 0),
            "errors": refresh_result.get("errors", []),
            "items": _accounts_for_api(refresh_result.get("items", add_result.get("items", []))),
        }

    return router
