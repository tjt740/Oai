from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Header, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from api.support import require_admin, require_identity
from services.backup_service import BackupError, backup_service
from services.config import config
from services.proxy_service import (
    proxy_settings,
    test_clearance,
    test_proxy,
    test_proxy_list_sample,
)


class LoginRequest(BaseModel):
    username: str = Field(default="", max_length=128)
    password: str = Field(default="", max_length=512)


class ProxyDefaults(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proxy: str
    fallback_proxy: str


class ProxyTestRequest(BaseModel):
    url: str = ""


class ProxySampleTestRequest(BaseModel):
    urls: str = Field(default="", max_length=500_000)


class ClearanceTestRequest(BaseModel):
    target_url: str = "https://chatgpt.com"


class ProxyProfileRequest(BaseModel):
    id: str = ""
    name: str = ""
    proxy: str = ""
    no_proxy: str = ""
    enabled: bool = True
    notes: str = ""
    create_only: bool = False


class ProxyProfileTestRequest(BaseModel):
    id: str = ""
    url: str = ""


class ProxyGroupRequest(BaseModel):
    id: str = ""
    name: str = ""
    strategy: str = "request_random"
    rotation_interval_minutes: float = 0
    enabled: bool = True
    notes: str = ""
    nodes: list[dict[str, Any]] = Field(default_factory=list)
    create_only: bool = False


class ProxyGroupTestRequest(BaseModel):
    id: str = ""
    node_id: str = ""
    url: str = ""


class BackupDeleteRequest(BaseModel):
    key: str = ""


def _clean_text(value: object) -> str:
    return str(value or "").strip()


def _coerce_proxy_group_rotation_minutes(value: object) -> float:
    try:
        minutes = float(value)
    except (OverflowError, TypeError, ValueError):
        minutes = 0.0
    return max(0.0, min(minutes, 1440.0))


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


def _config_write_error_message(exc: OSError) -> str:
    return (
        "保存配置失败：后端无法写入 config.json，"
        "请检查文件权限、Docker volume 挂载或文件是否被其它程序占用。"
        f"原始错误：{exc}"
    )


def _proxy_profile_id(value: object) -> str:
    raw = _clean_text(value)
    if raw.lower().startswith("profile:"):
        raw = raw.split(":", 1)[1]
    return _slug_id(raw)


def _proxy_group_id(value: object) -> str:
    raw = _clean_text(value)
    if raw.lower().startswith("group:"):
        raw = raw.split(":", 1)[1]
    return _slug_id(raw)


def _proxy_profiles_payload() -> dict[str, Any]:
    return {"profiles": _config_dict_list("proxy_profiles")}


def _proxy_groups_payload() -> dict[str, Any]:
    return {"groups": _config_dict_list("proxy_groups")}


def _upsert_proxy_profile(body: ProxyProfileRequest) -> dict[str, Any]:
    profile_id = _proxy_profile_id(body.id or body.name)
    if not profile_id:
        raise ValueError("profile id is required")
    profiles = _config_dict_list("proxy_profiles")
    exists = any(profile.get("id") == profile_id for profile in profiles)
    if body.create_only and exists:
        raise ValueError("proxy profile already exists")
    item = {
        "id": profile_id,
        "name": body.name or profile_id,
        "proxy": body.proxy,
        "no_proxy": body.no_proxy,
        "enabled": body.enabled,
        "notes": body.notes,
    }
    next_profiles = [profile for profile in profiles if profile.get("id") != profile_id]
    next_profiles.append(item)
    updated = config.update({"proxy_profiles": next_profiles})
    profiles = [dict(profile) for profile in updated.get("proxy_profiles", []) if isinstance(profile, dict)]
    return {"profile": item, "profiles": profiles}


def _upsert_proxy_group(body: ProxyGroupRequest) -> dict[str, Any]:
    group_id = _proxy_group_id(body.id or body.name)
    if not group_id:
        raise ValueError("proxy group id is required")
    groups = _config_dict_list("proxy_groups")
    exists = any(group.get("id") == group_id for group in groups)
    if body.create_only and exists:
        raise ValueError("proxy group already exists")
    nodes: list[dict[str, Any]] = []
    for index, node in enumerate(body.nodes):
        if not isinstance(node, dict):
            continue
        node_id = _slug_id(node.get("id") or node.get("name") or f"node-{index + 1}") or f"node-{index + 1}"
        nodes.append(
            {
                **node,
                "id": node_id,
                "name": _clean_text(node.get("name")) or node_id,
                "url": _clean_text(node.get("url")),
                "enabled": bool(node.get("enabled", True)),
            }
        )
    item = {
        "id": group_id,
        "name": body.name or group_id,
        "strategy": body.strategy or "request_random",
        "rotation_interval_minutes": _coerce_proxy_group_rotation_minutes(body.rotation_interval_minutes),
        "enabled": body.enabled,
        "notes": body.notes,
        "nodes": nodes,
    }
    next_groups = [group for group in groups if group.get("id") != group_id]
    next_groups.append(item)
    updated = config.update({"proxy_groups": next_groups})
    groups = [dict(group) for group in updated.get("proxy_groups", []) if isinstance(group, dict)]
    return {"group": item, "groups": groups}


def _resolve_profile_proxy(profile_id: str) -> str:
    normalized = _proxy_profile_id(profile_id)
    for profile in _config_dict_list("proxy_profiles"):
        if profile.get("id") == normalized and profile.get("enabled", True):
            return _clean_text(profile.get("proxy"))
    return ""


def create_router(app_version: str) -> APIRouter:
    router = APIRouter()

    @router.post("/auth/login")
    async def login(body: LoginRequest, authorization: str | None = Header(default=None)):
        identity = require_identity(authorization)
        if identity.get("role") != "admin":
            return {
                "ok": True,
                "authenticated": True,
                "version": app_version,
                "role": identity.get("role"),
                "subject_id": identity.get("id"),
                "name": identity.get("name"),
            }
        if body.username.strip() != config.admin_username or body.password != config.auth_key:
            raise HTTPException(status_code=401, detail={"error": "管理员账号或密码错误"})
        return {
            "ok": True,
            "authenticated": True,
            "version": app_version,
            "role": identity.get("role"),
            "subject_id": identity.get("id"),
            "name": config.admin_username,
        }

    @router.get("/auth/status")
    async def auth_status(authorization: str | None = Header(default=None)):
        try:
            identity = require_identity(authorization)
        except HTTPException:
            return {
                "ok": False,
                "authenticated": False,
                "version": app_version,
            }
        return {
            "ok": True,
            "authenticated": True,
            "version": app_version,
            "role": identity.get("role"),
            "subject_id": identity.get("id"),
            "name": identity.get("name"),
        }

    @router.get("/version")
    async def get_version():
        return {"version": app_version}

    @router.get("/api/proxy/defaults")
    async def get_proxy_defaults(authorization: str | None = Header(default=None)) -> ProxyDefaults:
        require_admin(authorization)
        config.reload_if_changed()
        return ProxyDefaults(proxy=config.get_proxy_settings(), fallback_proxy=config.get_proxy_fallback_settings())

    @router.post("/api/proxy/defaults")
    async def save_proxy_defaults(body: ProxyDefaults, authorization: str | None = Header(default=None)) -> ProxyDefaults:
        require_admin(authorization)
        try:
            updated = config.update(body.model_dump())
            return ProxyDefaults(proxy=updated.get("proxy") or "", fallback_proxy=updated.get("fallback_proxy") or "")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail={"error": _config_write_error_message(exc)}) from exc

    @router.post("/api/proxy/test")
    async def test_proxy_endpoint(body: ProxyTestRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        candidate = (body.url or "").strip() or config.get_proxy_settings()
        if not candidate:
            raise HTTPException(status_code=400, detail={"error": "proxy url is required"})
        return {"result": await run_in_threadpool(test_proxy, candidate)}

    @router.post("/api/proxy/sample-test")
    async def test_proxy_sample_endpoint(
        body: ProxySampleTestRequest,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        if not body.urls.strip():
            raise HTTPException(status_code=400, detail={"error": "proxy list is required"})
        return {"result": await run_in_threadpool(test_proxy_list_sample, body.urls)}

    @router.get("/api/proxy/profiles")
    async def list_proxy_profiles(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return _proxy_profiles_payload()

    @router.post("/api/proxy/profiles")
    async def save_proxy_profile(body: ProxyProfileRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            return _upsert_proxy_profile(body)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail={"error": _config_write_error_message(exc)}) from exc

    @router.delete("/api/proxy/profiles/{profile_id}")
    async def delete_proxy_profile(profile_id: str, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        normalized = _proxy_profile_id(profile_id)
        profiles = _config_dict_list("proxy_profiles")
        next_profiles = [profile for profile in profiles if profile.get("id") != normalized]
        if len(next_profiles) == len(profiles):
            raise HTTPException(status_code=404, detail={"error": "proxy profile not found"})
        try:
            updated = config.update({"proxy_profiles": next_profiles})
        except OSError as exc:
            raise HTTPException(status_code=500, detail={"error": _config_write_error_message(exc)}) from exc
        return {"deleted": normalized, "profiles": updated.get("proxy_profiles", [])}

    @router.post("/api/proxy/profiles/test")
    async def test_proxy_profile_endpoint(body: ProxyProfileTestRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        candidate = (body.url or "").strip()
        if not candidate and body.id.strip():
            candidate = _resolve_profile_proxy(body.id)
        if not candidate:
            raise HTTPException(status_code=400, detail={"error": "proxy url or profile id is required"})
        return {"result": await run_in_threadpool(test_proxy, candidate)}

    @router.get("/api/proxy/groups")
    async def list_proxy_groups(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return _proxy_groups_payload()

    @router.post("/api/proxy/groups")
    async def save_proxy_group(body: ProxyGroupRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            return _upsert_proxy_group(body)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail={"error": _config_write_error_message(exc)}) from exc

    @router.delete("/api/proxy/groups/{group_id}")
    async def delete_proxy_group(group_id: str, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        normalized = _proxy_group_id(group_id)
        groups = _config_dict_list("proxy_groups")
        next_groups = [group for group in groups if group.get("id") != normalized]
        if len(next_groups) == len(groups):
            raise HTTPException(status_code=404, detail={"error": "proxy group not found"})
        try:
            updated = config.update({"proxy_groups": next_groups})
        except OSError as exc:
            raise HTTPException(status_code=500, detail={"error": _config_write_error_message(exc)}) from exc
        return {"deleted": normalized, "groups": updated.get("proxy_groups", [])}

    @router.post("/api/proxy/groups/test")
    async def test_proxy_group_endpoint(body: ProxyGroupTestRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        explicit_url = (body.url or "").strip()
        if explicit_url:
            return {"result": await run_in_threadpool(test_proxy, explicit_url)}

        group_id = _proxy_group_id(body.id)
        if not group_id:
            raise HTTPException(status_code=400, detail={"error": "proxy group id or url is required"})
        group = next((item for item in _config_dict_list("proxy_groups") if item.get("id") == group_id), None)
        if group is None:
            raise HTTPException(status_code=404, detail={"error": "proxy group not found"})
        node_id = _slug_id(body.node_id)
        nodes = [
            node for node in group.get("nodes", [])
            if isinstance(node, dict)
            and node.get("enabled", True)
            and _clean_text(node.get("url"))
            and (not node_id or node.get("id") == node_id)
        ]
        if not nodes:
            raise HTTPException(status_code=400, detail={"error": "proxy group node url is required"})
        results = [
            {"node_id": str(node.get("id") or ""), "result": await run_in_threadpool(test_proxy, _clean_text(node.get("url")))}
            for node in nodes
        ]
        return {
            "results": results,
            "result": results[0]["result"] if len(results) == 1 else None,
            "groups": _config_dict_list("proxy_groups"),
        }

    @router.get("/api/proxy/runtime")
    async def get_proxy_runtime_endpoint(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return {
            "runtime": config.get_public_proxy_runtime_settings(),
            "status": proxy_settings.get_runtime_status(),
        }

    @router.post("/api/proxy/runtime")
    async def save_proxy_runtime_endpoint(body: dict[str, Any], authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            config.update({"proxy_runtime": body})
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail={"error": _config_write_error_message(exc)}) from exc
        return {
            "runtime": config.get_public_proxy_runtime_settings(),
            "status": proxy_settings.get_runtime_status(),
        }

    @router.post("/api/proxy/clearance/test")
    async def test_proxy_clearance_endpoint(body: ClearanceTestRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return {"result": await run_in_threadpool(test_clearance, body.target_url)}

    @router.get("/api/storage/info")
    async def get_storage_info(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        storage = config.get_storage_backend()
        return {
            "backend": storage.get_backend_info(),
            "health": storage.health_check(),
        }

    @router.post("/api/backup/test")
    async def test_backup_connection(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            return {"result": await run_in_threadpool(backup_service.test_connection)}
        except BackupError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.get("/api/backups")
    async def get_backups(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            return {
                "items": await run_in_threadpool(backup_service.list_backups),
                "state": backup_service.get_status(),
                "settings": backup_service.get_settings(),
            }
        except BackupError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.post("/api/backups/run")
    async def run_backup_endpoint(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            return {"result": await run_in_threadpool(backup_service.run_backup)}
        except BackupError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.post("/api/backups/delete")
    async def delete_backup_endpoint(body: BackupDeleteRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            await run_in_threadpool(backup_service.delete_backup, body.key)
            return {"ok": True}
        except BackupError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.get("/api/backups/detail")
    async def get_backup_detail(key: str = "", authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            return {"item": await run_in_threadpool(backup_service.get_backup_detail, key)}
        except BackupError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.get("/api/backups/download")
    async def download_backup_endpoint(key: str = "", authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            item = await run_in_threadpool(backup_service.download_backup, key)
        except BackupError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        filename = str(item.get("name") or "backup.bin")
        quoted = quote(filename)
        headers = {
            "Content-Disposition": f"attachment; filename*=UTF-8''{quoted}",
            "Content-Length": str(int(item.get("size") or 0)),
        }
        return Response(
            content=bytes(item.get("payload") or b""),
            media_type=str(item.get("content_type") or "application/octet-stream"),
            headers=headers,
        )

    @router.get("/health")
    async def health():
        storage = config.get_storage_backend()
        state = await run_in_threadpool(storage.health_check)
        healthy = state.get("status") == "healthy"
        return {"status": "ok" if healthy else "degraded", "healthy": healthy, "version": app_version}

    return router
