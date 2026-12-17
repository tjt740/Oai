from __future__ import annotations

import re
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, Field

from api.support import require_admin
from services.account_service import account_service


class ProfileQuery(BaseModel):
    search: str = Field(default="", max_length=3_200_000)
    owner: str | None = None
    group_id: str | None = None
    auth_type: str = ""
    status: Literal["normal", "limited", "abnormal", "disabled", "all"] | None = None
    start_date: date | None = None
    end_date: date | None = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=100, ge=1, le=10000)


class ProfileSelection(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=5000)


def _admin_only(response: Response, authorization: str | None = Header(default=None)):
    require_admin(authorization)
    response.headers["Cache-Control"] = "private, no-store"


def _summary(row: dict) -> dict:
    return {key: row[key] for key in (
        "id", "email", "username", "user_id", "account_id", "type", "created_by_admin", "created_at",
        "auth_type", "client_id", "has_password", "has_refresh_token", "group_path",
        "status_category", "status_label", "deleted_at",
    )}


def _metadata(rows: list[dict]) -> dict:
    groups = {}
    for row in rows:
        names = []
        for group in row["group_path"]:
            names.append(group["name"])
            groups.setdefault(group["id"], " / ".join(names))
    return {
        "owners": sorted({row["created_by_admin"] for row in rows}),
        "auth_types": sorted({row["auth_type"] for row in rows}),
        "groups": [{"value": key, "label": name} for key, name in sorted(groups.items(), key=lambda pair: pair[1])],
    }


def _search(query: ProfileQuery) -> dict:
    if query.start_date and query.end_date and query.start_date > query.end_date:
        raise HTTPException(400, detail={"error": "开始日期不能晚于结束日期"})
    search = query.search.strip()
    parts = re.findall(r"[^\s\\,，;；、]+", search) if "@" in search else []
    emails = {}
    if len(parts) > 1:
        for part in parts:
            emails.setdefault(part.casefold(), part)
        if len(emails) > 10000:
            raise HTTPException(400, detail={"error": "一次最多查找 10000 个邮箱"})
    keyword = (parts[0] if parts else search).casefold()
    status = query.status or ("all" if emails else "normal")
    start = query.start_date.isoformat() if query.start_date else ""
    end = query.end_date.isoformat() if query.end_date else ""
    rows = account_service.account_profiles()
    matches = []
    for row in rows:
        if status != "all" and row["status_category"] != status:
            continue
        if query.owner is not None and row["created_by_admin"] != query.owner:
            continue
        if query.auth_type and query.auth_type != row["auth_type"]:
            continue
        if query.group_id == "" and row["group_path"]:
            continue
        if query.group_id and not any(group["id"] == query.group_id for group in row["group_path"]):
            continue
        created = row["created_at"][:10]
        if (start and created < start) or (end and (not created or created > end)):
            continue
        if emails:
            if row["email"].casefold() not in emails:
                continue
        elif keyword and not any(keyword in row[key].casefold() for key in ("email", "username", "user_id", "account_id")):
            continue
        matches.append(row)

    matches.sort(key=lambda row: (row["created_at"], not row["deleted_at"], row["deleted_at"], row["id"]), reverse=True)
    batch = None
    if emails:
        positions = {email: i for i, email in enumerate(emails)}
        matches.sort(key=lambda row: positions[row["email"].casefold()])
        found = {row["email"].casefold() for row in matches}
        batch = {"matched": len(found), "total": len(emails),
                 "unmatched": [original for key, original in emails.items() if key not in found]}

    page = min(query.page, max(1, (len(matches) + query.page_size - 1) // query.page_size))
    offset = (page - 1) * query.page_size
    return {
        "items": [_summary(row) for row in matches[offset:offset + query.page_size]],
        "total": len(matches), "page": page, "page_size": query.page_size,
        "batch": batch, "filters": _metadata(rows),
    }


def create_router() -> APIRouter:
    router = APIRouter(prefix="/api/account-data", dependencies=[Depends(_admin_only)])

    @router.post("")
    def search_profiles(body: ProfileQuery):
        return _search(body)

    @router.post("/copy")
    def copy_profiles(body: ProfileSelection):
        ids = list(dict.fromkeys(body.ids))
        records = {row["id"]: row for row in account_service.account_profiles(set(ids))}
        if any(key not in records for key in ids):
            raise HTTPException(404, detail={"error": "所选账号已变更，请刷新后重新选择"})
        return {"items": [_summary(records[key]) for key in ids]}

    @router.get("/{profile_id}")
    def get_profile(profile_id: str):
        records = account_service.account_profiles({profile_id})
        if not records:
            raise HTTPException(404, detail={"error": "找不到该账号资料，请刷新列表"})
        return records[0]

    return router
