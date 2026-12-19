from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from curl_cffi.requests import Session

from services import recharge_automation
from services.account_directory import subscription_current, subscription_deadline
from services.account_events import account_events
from services.account_service import account_service
from services.api_key_automation import due_for_check
from services.config import DATA_DIR
from services.json_file import read_json_object, write_json_file
from services.proxy_service import proxy_settings
from utils.log import logger


PLATFORM_CLIENT_ID = "app_2SKx67EdpoN0G6j64rFvigXD"
PLATFORM_TOKEN_URL = "https://auth.openai.com/api/accounts/oauth/token"
PLATFORM_ONBOARDING_URL = "https://api.openai.com/v1/dashboard/onboarding/login"
PLATFORM_CREDITS_URL = "https://api.openai.com/v1/dashboard/billing/credit_grants"
PLATFORM_USAGE_URL = "https://api.openai.com/v1/dashboard/billing/usage"
PLATFORM_REDIRECT_URI = "https://platform.openai.com/auth/callback"
AUTO_REFRESH_SECONDS = 6 * 60 * 60
AUTO_ACCOUNT_DELAY_SECONDS = 1
DEFAULT_RATE_LIMIT_SECONDS = 15 * 60


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean(value: object) -> str:
    return str(value or "").strip()


def account_identity(account: dict[str, Any]) -> str:
    email = _clean(account.get("email")).lower()
    if email:
        return f"email:{email}"
    user_id = _clean(account.get("user_id") or account.get("account_id"))
    if user_id:
        return f"user:{user_id}"
    token = _clean(account.get("access_token"))
    return f"token:{hashlib.sha256(token.encode()).hexdigest()}" if token else ""


def _mask_key(value: object) -> str:
    key = _clean(value)
    return f"sk-...{key[-4:]}" if key.startswith("sk-") and len(key) >= 8 else ""


def _jwt_expiry(token: str) -> float:
    parts = _clean(token).split(".")
    if len(parts) != 3:
        return 0
    try:
        payload = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        return float(claims.get("exp") or 0)
    except (ValueError, TypeError, json.JSONDecodeError):
        return 0


def _parse_timestamp(value: object) -> float | None:
    if value in (None, ""):
        return None
    try:
        timestamp = float(value)
        if timestamp > 1_000_000_000_000:
            timestamp /= 1000
        return timestamp if timestamp > 0 else None
    except (TypeError, ValueError):
        pass
    raw = _clean(value)
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _iso_timestamp(value: float | None) -> str:
    return datetime.fromtimestamp(value, tz=timezone.utc).isoformat() if value else ""


def _walk_dicts(value: object):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk_dicts(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_dicts(child)


def _find_api_key_entry(payload: object) -> dict[str, Any]:
    for item in _walk_dicts(payload):
        if any(isinstance(value, str) and value.strip().startswith("sk-") for value in item.values()):
            return item
    return {}


def _find_api_key(payload: object) -> str:
    entry = _find_api_key_entry(payload)
    preferred_names = ("key", "api_key", "secret", "value", "apikey", "sensitive_id")
    for name in preferred_names:
        value = entry.get(name)
        if isinstance(value, str) and value.strip().startswith("sk-"):
            return value.strip()
    return ""


def _credit_grants(payload: object) -> list[dict[str, Any]]:
    if isinstance(payload, dict) and isinstance(payload.get("grants"), dict):
        data = payload["grants"].get("data")
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
    if isinstance(payload, dict) and isinstance(payload.get("grants"), list):
        return [item for item in payload["grants"] if isinstance(item, dict)]
    for item in _walk_dicts(payload):
        grants = item.get("grants")
        if isinstance(grants, list):
            return [grant for grant in grants if isinstance(grant, dict)]
    return []


def _benefit_received(benefit: dict, payload: object) -> bool:
    if benefit.get("received"):
        return True
    if benefit.get("receipt_source") == "existing_link":
        try:
            limit = float(benefit["period_credit_amount_usd"])
        except (KeyError, TypeError, ValueError):
            return False
        expiry = _parse_timestamp(benefit.get("expires_at"))
        if not expiry or not math.isfinite(limit) or limit <= 0:
            return False
        return any(
            grant.get("id") and type(grant.get("grant_amount")) in (int, float)
            and 0 < grant["grant_amount"] <= limit and not grant.get("is_scheduled")
            and abs((_parse_timestamp(grant.get("expires_at")) or 0) - expiry) < 1
            for grant in _credit_grants(payload)
        )
    try:
        amount = float(benefit["amount_usd"])
    except (KeyError, TypeError, ValueError):
        return False
    expiry = _parse_timestamp(benefit.get("expires_at"))
    if not expiry or not math.isfinite(amount) or amount <= 0 or "prior_grant_ids" not in benefit:
        return False
    return any(
        grant.get("id") and grant["id"] not in benefit["prior_grant_ids"]
        and grant.get("grant_amount") == amount and not grant.get("is_scheduled")
        and abs((_parse_timestamp(grant.get("expires_at")) or 0) - expiry) < 1
        for grant in _credit_grants(payload)
    )


def _credit_expiry(payload: object, *, now: float | None = None) -> str:
    current = time.time() if now is None else now
    expiries: list[float] = []
    for grant in _credit_grants(payload):
        if grant.get("is_scheduled"):
            continue
        if isinstance(grant.get("grant_amount"), (int, float)) and isinstance(grant.get("used_amount"), (int, float)):
            if grant["grant_amount"] <= grant["used_amount"]:
                continue
        available = None
        for name in ("amount_available", "total_available", "balance", "remaining"):
            if grant.get(name) is not None:
                try:
                    available = float(grant[name])
                except (TypeError, ValueError):
                    pass
                break
        if available is not None and available <= 0:
            continue
        for name in ("expires_at", "expire_time", "expires_at_unix", "expiry_date"):
            expiry = _parse_timestamp(grant.get(name))
            if expiry and expiry > current:
                expiries.append(expiry)
                break
    return _iso_timestamp(min(expiries)) if expiries else ""


class OpenAIAPIKeyError(RuntimeError):
    pass


class OpenAIRateLimitError(OpenAIAPIKeyError):
    def __init__(self, action: str, retry_after: int) -> None:
        self.retry_after = max(1, int(retry_after))
        minutes = max(1, math.ceil(self.retry_after / 60))
        super().__init__(f"{action}：OpenAI 请求过于频繁，请约 {minutes} 分钟后再试")


class OpenAIAPIKeyService:
    """Platform credentials and project API keys, isolated from ChatGPT tokens."""

    def __init__(
        self,
        data_dir: Path = DATA_DIR,
        *,
        session_factory: Callable[[dict[str, Any]], Any] | None = None,
    ) -> None:
        self._data_dir = Path(data_dir)
        self._path = self._data_dir / "openai_api_keys.json"
        self._lock = threading.RLock()
        self._account_locks: dict[str, threading.Lock] = {}
        self._scheduler: threading.Thread | None = None
        self._wake = threading.Event()
        self._rate_limited_until = 0.0
        self._session_factory = session_factory or self._new_session
        self._data_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _new_session(account: dict[str, Any]) -> Session:
        return Session(**proxy_settings.build_session_kwargs(account=account, impersonate="chrome"))

    def _read(self) -> dict[str, Any]:
        raw = read_json_object(self._path, name="openai_api_keys.json")
        records = raw.get("accounts")
        return records if isinstance(records, dict) else {}

    def _write(self, records: dict[str, Any]) -> None:
        write_json_file(self._path, {"version": 1, "accounts": records})
        for path in (self._path, self._path.with_suffix(".json.bak")):
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass

    def _update(self, identity: str, patch: dict[str, Any]) -> dict[str, Any]:
        if not identity:
            raise OpenAIAPIKeyError("无法识别账号，请重新导入后再试")
        with self._lock:
            records = self._read()
            record = dict(records.get(identity) or {})
            record.update(patch)
            record["updated_at"] = _now_iso()
            records[identity] = record
            self._write(records)
            return record

    def import_credentials(self, account: dict[str, Any], *, deferred: bool = False) -> None:
        identity = account_identity(account)
        if not identity:
            return
        access_token = _clean(account.get("platform_access_token"))
        refresh_token = _clean(account.get("platform_refresh_token"))
        id_token = _clean(account.get("platform_id_token"))
        platform_error = _clean(account.get("platform_error"))
        if not any((access_token, refresh_token, id_token, platform_error)):
            return
        patch: dict[str, Any] = {
            "email": _clean(account.get("email")).lower(),
            "user_id": _clean(account.get("user_id") or account.get("account_id")),
            "platform_connected_at": _now_iso() if access_token else "",
            "platform_error": "" if access_token else platform_error,
            "last_error": "" if access_token else platform_error,
        }
        if access_token:
            patch["platform_access_token"] = access_token
        if refresh_token:
            patch["platform_refresh_token"] = refresh_token
        if id_token:
            patch["platform_id_token"] = id_token
        with self._lock:
            existing = self._record(account)
            if deferred and (access_token or refresh_token):
                if not (existing.get("platform_access_token") or existing.get("platform_refresh_token")):
                    patch["auto_extract"] = True
                patch["auto_retry_at"] = None
            self._update(identity, patch)

    def remove_credentials(self, account: dict[str, Any]) -> None:
        identity = account_identity(account)
        if not identity:
            return
        with self._lock:
            records = self._read()
            if identity in records:
                del records[identity]
                self._write(records)

    def _record(self, account: dict[str, Any]) -> dict[str, Any]:
        return dict(self._read().get(account_identity(account)) or {})

    @staticmethod
    def summary(record: dict[str, Any]) -> dict[str, Any]:
        key = _clean(record.get("api_key"))
        has_platform = bool(_clean(record.get("platform_access_token")) or _clean(record.get("platform_refresh_token")))
        status = _clean(record.get("status"))
        if not status:
            status = "ready" if key else "ready" if has_platform else "missing_credentials"
        return {
            "has_platform_credentials": has_platform,
            "platform_connected_at": _clean(record.get("platform_connected_at")),
            "platform_error": _clean(record.get("platform_error")),
            "has_key": bool(key),
            "masked_key": _mask_key(key),
            "api_key": key,
            "key_name": _clean(record.get("key_name")),
            "created_at": _clean(record.get("created_at")),
            "key_expires_at": _clean(record.get("key_expires_at")),
            "key_never_expires": bool(record.get("key_never_expires")),
            "auto_extract": bool(record.get("auto_extract")) and has_platform,
            "balance": record.get("balance") if isinstance(record.get("balance"), (int, float)) else None,
            "total_granted": record.get("total_granted") if isinstance(record.get("total_granted"), (int, float)) else None,
            "total_used": record.get("total_used") if isinstance(record.get("total_used"), (int, float)) else None,
            "currency": _clean(record.get("currency")) or "USD",
            "credit_expires_at": _clean(record.get("credit_expires_at")),
            "organization_id": _clean(record.get("organization_id")),
            "project_id": _clean(record.get("project_id")),
            "status": status,
            "last_error": _clean(record.get("last_error")),
            "last_checked_at": _clean(record.get("last_checked_at")),
            "last_attempt_at": _clean(record.get("last_attempt_at")),
            "credit_benefit": ({key: record["credit_benefit"].get(key) for key in
                                ("status", "received", "amount_usd", "expires_at", "checked_at", "reason")}
                               if record.get("credit_benefit") else None),
        }

    def overview_records(self) -> dict[str, dict[str, Any]]:
        """Read the local file once and keep only non-sensitive statistical fields."""
        fields = (
            "balance", "total_granted", "total_used", "currency", "key_expires_at",
            "key_never_expires", "credit_expires_at", "last_checked_at",
        )
        with self._lock:
            records = self._read()
        return {
            identity: {
                **{name: row.get(name) for name in fields},
                "has_key": bool(_clean(row.get("api_key"))),
            }
            for identity, row in records.items() if isinstance(row, dict)
        }

    def directory_summaries(self) -> dict[str, dict[str, Any]]:
        """Use one snapshot for filtering, ordering and rendering an account page."""
        with self._lock:
            records = self._read()
        return {identity: self.summary(record) for identity, record in records.items() if isinstance(record, dict)}

    def directory_labels(self, *, include_keys: bool = False) -> dict[str, dict[str, Any]]:
        """Read display and filter fields from the same snapshot."""
        with self._lock:
            records = self._read()
        return {
            identity: {
                "has_key": bool(_clean(record.get("api_key"))),
                "total_granted": record.get("total_granted"),
                "total_used": record.get("total_used"),
                "masked_key": _mask_key(record.get("api_key")),
                **({"api_key": _clean(record.get("api_key"))} if include_keys else {}),
                "balance": record.get("balance") if isinstance(record.get("balance"), (float, int)) else None,
                "currency": _clean(record.get("currency")) or "USD",
            }
            for identity, record in records.items() if isinstance(record, dict)
        }

    def summary_for_account(self, account: dict[str, Any]) -> dict[str, Any]:
        return self.summary(self._record(account))

    def set_auto(self, account: dict[str, Any], enabled: bool) -> dict[str, Any]:
        identity = account_identity(account)
        record = self._record(account)
        if enabled and not any(_clean(record.get(key)) for key in ("platform_access_token", "platform_refresh_token")):
            raise OpenAIAPIKeyError("请先无头登录获取 Platform 授权，再开启自动提取")
        patch: dict[str, Any] = {"auto_extract": bool(enabled), "auto_retry_at": None}
        if not record:
            patch.update({"email": _clean(account.get("email")).lower(), "user_id": _clean(account.get("user_id"))})
        updated = self._update(identity, patch)
        if enabled:
            self._wake.set()
        return self.summary(updated)

    @staticmethod
    def _response_json(response: Any) -> dict[str, Any]:
        try:
            payload = response.json()
        except Exception as exc:
            raise OpenAIAPIKeyError(f"OpenAI 返回了无法识别的响应（HTTP {response.status_code}）") from exc
        if not isinstance(payload, dict):
            raise OpenAIAPIKeyError("OpenAI 返回的数据结构不完整")
        return payload

    @staticmethod
    def _response_error(response: Any) -> str:
        try:
            payload = response.json()
        except Exception:
            payload = None
        if isinstance(payload, dict):
            error = payload.get("error")
            if isinstance(error, dict):
                message = _clean(error.get("message") or error.get("code"))
                if message:
                    return message[:300]
            message = _clean(payload.get("message") or payload.get("error"))
            if message:
                return message[:300]
        return _clean(getattr(response, "text", ""))[:300] or f"HTTP {response.status_code}"

    @staticmethod
    def _retry_after(response: Any) -> int:
        raw = _clean(getattr(response, "headers", {}).get("Retry-After"))
        try:
            return max(1, math.ceil(float(raw)))
        except (TypeError, ValueError):
            return DEFAULT_RATE_LIMIT_SECONDS

    def rate_limit_remaining(self) -> int:
        with self._lock:
            return max(0, math.ceil(self._rate_limited_until - time.time()))

    def _request_error(self, response: Any, action: str) -> OpenAIAPIKeyError:
        if response.status_code == 429:
            retry_after = self._retry_after(response)
            with self._lock:
                self._rate_limited_until = max(self._rate_limited_until, time.time() + retry_after)
            return OpenAIRateLimitError(action, retry_after)
        return OpenAIAPIKeyError(f"{action}：{self._response_error(response)}")

    def _refresh_platform(self, session: Any, account: dict[str, Any]) -> dict[str, Any]:
        identity = account_identity(account)
        record = self._record(account)
        refresh_token = _clean(record.get("platform_refresh_token"))
        if not refresh_token:
            raise OpenAIAPIKeyError("Platform 登录态已失效，请重新协议登录")
        response = session.post(
            PLATFORM_TOKEN_URL,
            json={
                "client_id": PLATFORM_CLIENT_ID,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "redirect_uri": PLATFORM_REDIRECT_URI,
            },
            headers={"Origin": "https://platform.openai.com"},
            timeout=30,
        )
        if response.status_code != 200:
            raise self._request_error(response, "Platform 登录态刷新失败")
        payload = self._response_json(response)
        access_token = _clean(payload.get("access_token"))
        if not access_token:
            raise OpenAIAPIKeyError("Platform 刷新响应缺少 access token")
        return self._update(identity, {
            "platform_access_token": access_token,
            "platform_refresh_token": _clean(payload.get("refresh_token")) or refresh_token,
            "platform_id_token": _clean(payload.get("id_token")) or _clean(record.get("platform_id_token")),
            "platform_error": "",
        })

    def _onboard(self, session: Any, account: dict[str, Any]) -> tuple[dict[str, Any], str, str, str]:
        record = self._record(account)
        token = _clean(record.get("platform_access_token"))
        if not token:
            if record.get("platform_refresh_token"):
                record = self._refresh_platform(session, account)
                token = _clean(record.get("platform_access_token"))
            else:
                raise OpenAIAPIKeyError("没有 Platform 授权，请通过协议登录重新导入该账号")
        if 0 < _jwt_expiry(token) <= time.time() + 60 and record.get("platform_refresh_token"):
            record = self._refresh_platform(session, account)
            token = _clean(record.get("platform_access_token"))

        def call(access_token: str):
            return session.post(
                PLATFORM_ONBOARDING_URL,
                json={"app": "api"},
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=30,
            )

        response = call(token)
        if response.status_code == 401 and record.get("platform_refresh_token"):
            record = self._refresh_platform(session, account)
            response = call(_clean(record.get("platform_access_token")))
        if response.status_code != 200:
            raise self._request_error(response, "Platform 会话建立失败")
        payload = self._response_json(response)
        user = payload.get("user") if isinstance(payload.get("user"), dict) else {}
        session_data = user.get("session") if isinstance(user.get("session"), dict) else {}
        sensitive_id = _clean(session_data.get("sensitive_id"))
        orgs = user.get("orgs", {}).get("data", []) if isinstance(user.get("orgs"), dict) else []
        organization: dict[str, Any] = {}
        project: dict[str, Any] = {}
        for candidate_org in orgs if isinstance(orgs, list) else []:
            if not isinstance(candidate_org, dict):
                continue
            projects = candidate_org.get("projects", {}).get("data", []) if isinstance(candidate_org.get("projects"), dict) else []
            candidate_projects = [item for item in projects if isinstance(item, dict) and _clean(item.get("id"))] if isinstance(projects, list) else []
            if candidate_projects and (not project or candidate_org.get("is_default")):
                organization, project = candidate_org, candidate_projects[0]
            if candidate_org.get("is_default") and candidate_projects:
                break
        saved_org = _clean(record.get("organization_id"))
        if saved_org:
            matches = [org for org in orgs if isinstance(org, dict) and _clean(org.get("id")) == saved_org]
            if not matches:
                raise OpenAIAPIKeyError("已保存 Key 的组织当前不可访问，请检查 Platform 授权")
            organization = matches[0]
            projects = organization.get("projects", {}).get("data", []) if isinstance(organization.get("projects"), dict) else []
            saved_project = _clean(record.get("project_id"))
            project = next((item for item in projects if isinstance(item, dict) and
                            (not saved_project or _clean(item.get("id")) == saved_project)), {})
        organization_id = _clean(organization.get("id"))
        project_id = _clean(project.get("id"))
        if not sensitive_id or not organization_id or not project_id:
            raise OpenAIAPIKeyError("Platform 账号没有可用的组织和项目，请先在 OpenAI Platform 创建项目")
        return record, sensitive_id, organization_id, project_id

    def _month_usage(self, session: Any, sensitive_id: str, organization_id: str) -> float:
        """Read this month's real API spend; the legacy endpoint returns cents."""
        now = datetime.now(timezone.utc)
        response = session.get(
            PLATFORM_USAGE_URL,
            params={
                "start_date": now.replace(day=1).date().isoformat(),
                "end_date": (now + timedelta(days=1)).date().isoformat(),
            },
            headers={
                "Authorization": f"Bearer {sensitive_id}",
                "OpenAI-Organization": organization_id,
            },
            timeout=30,
        )
        if response.status_code != 200:
            raise self._request_error(response, "API 用量读取失败")
        payload = self._response_json(response)
        cents = payload.get("total_usage")
        if type(cents) not in (int, float) or not math.isfinite(cents) or cents < 0:
            raise OpenAIAPIKeyError("API 用量响应缺少有效金额，本月用量显示为未读取")
        return cents / 100

    def _account_lock(self, identity: str) -> threading.Lock:
        with self._lock:
            if identity not in self._account_locks:
                self._account_locks[identity] = threading.Lock()
            return self._account_locks[identity]

    def refresh(self, account: dict[str, Any]) -> dict[str, Any]:
        return self._sync(account, create_key=False)

    def extract(self, account: dict[str, Any]) -> dict[str, Any]:
        return self._sync(account, create_key=True)

    def claim_subscription_credits(self, account: dict[str, Any]) -> dict[str, Any]:
        from services.subscription_credits import activate
        record = self._record(account)
        benefit = record.get("credit_benefit") or {}
        if (benefit.get("status") != "active" or benefit.get("organization_id") != record.get("organization_id")
                or benefit.get("source_account_id") != account.get("account_id")
                or (not benefit.get("received") and not benefit.get("operation_id")
                    and benefit.get("receipt_source") != "existing_link")):
            try:
                benefit = activate(self, account)
            except Exception as exc:
                from services.openai_billing_service import OpenAIBillingError
                message = str(exc) if isinstance(exc, (OpenAIAPIKeyError, OpenAIBillingError)) else "订阅额度领取失败：上游连接或页面验证异常，请稍后重试"
                self._update(account_identity(account), {"last_error": message, "status": "error", "last_attempt_at": _now_iso()})
                if isinstance(exc, OpenAIAPIKeyError):
                    raise
                raise OpenAIAPIKeyError(message) from exc
        result = self._sync(account, create_key=benefit.get("status") == "active")
        created, api_key = result.get("created"), result.get("api_key")
        for _ in range(2):
            state = result["item"].get("credit_benefit") or {}
            if benefit.get("status") != "active" or not state or state.get("received") or result.get("warning"):
                break
            time.sleep(3)
            result = self._sync(account, create_key=False)
        result.update(created=created, api_key=api_key)
        if benefit.get("status") != "active":
            result["warning"] = "领取申请尚在处理，稍后核对原申请"
        elif not (result["item"].get("credit_benefit") or {}).get("received"):
            result["warning"] = result.get("warning") or "订阅已关联，额度尚未确认到账"
        return result

    def _sync(self, account: dict[str, Any], *, create_key: bool) -> dict[str, Any]:
        identity = account_identity(account)
        lock = self._account_lock(identity)
        with lock:
            remaining = self.rate_limit_remaining()
            if remaining:
                raise OpenAIRateLimitError("OpenAI 请求限流", remaining)
            existing = self._record(account)
            if existing.get("api_key") or not create_key:
                created_key = ""
            else:
                created_key = "pending"
            session = self._session_factory(account)
            try:
                record, sensitive_id, organization_id, project_id = self._onboard(session, account)
                api_key = _clean(record.get("api_key"))
                if not api_key and create_key:
                    name = f"Oai-{int(time.time())}"
                    response = session.post(
                        f"https://api.openai.com/dashboard/organizations/{organization_id}/projects/{project_id}/api_keys",
                        json={"action": "create", "name": name, "scopes": [], "admin_key": False},
                        headers={
                            "Authorization": f"Bearer {sensitive_id}",
                            "OpenAI-Organization": organization_id,
                        },
                        timeout=30,
                    )
                    if response.status_code not in {200, 201}:
                        raise self._request_error(response, "创建 API Key 失败")
                    create_payload = self._response_json(response)
                    api_key = _find_api_key(create_payload)
                    if not api_key:
                        raise OpenAIAPIKeyError("创建接口成功，但响应中没有完整 API Key，请检查 Platform 项目")
                    key_entry = _find_api_key_entry(create_payload)
                    key_expiry = _parse_timestamp(key_entry.get("expires_at"))
                    record = self._update(identity, {
                        "api_key": api_key,
                        "key_name": name,
                        "created_at": _now_iso(),
                        "key_expires_at": _iso_timestamp(key_expiry),
                        "key_never_expires": "expires_at" in key_entry and key_entry.get("expires_at") is None,
                        "status": "ready",
                        "last_error": "",
                    })
                    created_key = api_key

                response = session.get(
                    PLATFORM_CREDITS_URL,
                    headers={
                        "Authorization": f"Bearer {sensitive_id}",
                        "OpenAI-Organization": organization_id,
                    },
                    timeout=30,
                )
                if response.status_code != 200:
                    raise self._request_error(response, "API 余额读取失败")
                credits = self._response_json(response)
                available = credits.get("total_available")
                if type(available) not in (int, float) or not math.isfinite(available):
                    raise OpenAIAPIKeyError("API 余额响应缺少有效金额，保留上次成功记录")
                usage = None
                usage_error = ""
                try:
                    usage = self._month_usage(session, sensitive_id, organization_id)
                except OpenAIRateLimitError:
                    raise
                except OpenAIAPIKeyError as exc:
                    usage_error = str(exc)
                except Exception:
                    usage_error = "API 用量读取失败：上游连接异常，本月用量显示为未读取"
                record = self._update(identity, {
                    "organization_id": organization_id,
                    "project_id": project_id,
                    "balance": available,
                    "total_granted": credits.get("total_granted") if isinstance(credits.get("total_granted"), (int, float)) else None,
                    "total_used": usage,
                    "currency": _clean(credits.get("currency")) or "USD",
                    "credit_expires_at": _credit_expiry(credits),
                    "status": "error" if usage_error else "ready",
                    "last_error": usage_error,
                    "last_checked_at": _now_iso(),
                    "usage_checked_at": "" if usage_error else _now_iso(),
                    **({"credit_benefit": {
                        **existing["credit_benefit"],
                        "received": _benefit_received(existing["credit_benefit"], credits),
                        "checked_at": _now_iso(),
                    }} if (existing.get("credit_benefit") or {}).get("status") == "active" else {}),
                })
                return {
                    "item": self.summary(record),
                    "created": bool(created_key and created_key != "pending"),
                    "api_key": created_key if created_key != "pending" else "",
                    "warning": usage_error,
                }
            except OpenAIAPIKeyError as exc:
                record = self._update(identity, {
                    "status": "error",
                    "last_error": str(exc),
                    "last_attempt_at": _now_iso(),
                })
                # Never hide a newly created secret just because the subsequent
                # balance request failed. The key is persisted before billing.
                if created_key and created_key != "pending":
                    return {
                        "item": self.summary(record),
                        "created": True,
                        "api_key": created_key,
                        "warning": str(exc),
                    }
                raise
            finally:
                close = getattr(session, "close", None)
                if callable(close):
                    close()

    def run_auto_once(self, stop_event: threading.Event | None = None) -> dict[str, int]:
        """Check due accounts. Only new, verified subscriptions may create a Key."""
        counts = {"checked": 0, "created": 0, "errors": 0, "skipped": 0}
        accounts = account_service.list_accounts()
        if self.rate_limit_remaining():
            counts["skipped"] = len(accounts)
            return counts
        with self._lock:
            records = self._read()
        for account in accounts:
            if (stop_event and stop_event.is_set()) or self.rate_limit_remaining():
                break
            identity = account_identity(account)
            record = records.get(identity) or {}
            if not due_for_check(account, record, time.time(), AUTO_REFRESH_SECONDS):
                counts["skipped"] += 1
                continue
            try:
                current = account_service.get_account(account["access_token"])
                if not current or account_identity(current) != identity:
                    counts["skipped"] += 1
                    continue
                record = self._record(current)
                if not due_for_check(current, record, time.time(), AUTO_REFRESH_SECONDS):
                    counts["skipped"] += 1
                    continue
                if current.get("deferred_key") and (record.get("credit_benefit") or {}).get("status") != "active":
                    # A subscription may have ended or been renewed since login.
                    billing = recharge_automation.query_and_save(current["access_token"])
                    due = subscription_deadline(billing)
                    now = time.time()
                    if not due or due > now or not subscription_current(billing, now):
                        if not due or due <= now:
                            self._update(identity, {"auto_retry_at": now + AUTO_REFRESH_SECONDS})
                        counts["skipped"] += 1
                        continue
                    current = account_service.get_account(current["access_token"])
                    if (not current or account_identity(current) != identity or not current.get("deferred_key")
                            or current.get("recharge_info") != billing or current.get("login_failed")
                            or current.get("status") == "禁用"):
                        counts["skipped"] += 1
                        continue
                    record = self._record(current)
                    if not record.get("auto_extract"):
                        counts["skipped"] += 1
                        continue
                counts["checked"] += 1
                result = (self.claim_subscription_credits(current) if current.get("deferred_key")
                          else self.refresh(current))
                counts["created"] += int(bool(result.get("created")))
                account_events.publish()
            except OpenAIRateLimitError as exc:
                counts["errors"] += 1
                logger.error({"event": "openai_balance_auto_refresh_rate_limited", "retry_after": exc.retry_after})
                break
            except Exception as exc:
                counts["errors"] += 1
                if account_service.get_account(account["access_token"]) and self._record(account):
                    self._update(identity, {"auto_retry_at": time.time() + 3600})
                logger.error({"event": "openai_balance_auto_refresh_failed", "error_type": type(exc).__name__})
            finally:
                if stop_event:
                    stop_event.wait(AUTO_ACCOUNT_DELAY_SECONDS)
        return counts

    def start_scheduler(self, stop_event: threading.Event) -> threading.Thread:
        with self._lock:
            if self._scheduler and self._scheduler.is_alive():
                return self._scheduler
            self._scheduler = threading.Thread(
                target=self._scheduler_loop,
                args=(stop_event,),
                name="openai-api-key-scheduler",
                daemon=True,
            )
            self._scheduler.start()
            return self._scheduler

    def stop_scheduler(self) -> None:
        self._wake.set()
        thread = self._scheduler
        if thread and thread.is_alive():
            thread.join(timeout=2)

    def _scheduler_loop(self, stop_event: threading.Event) -> None:
        if stop_event.wait(60):
            return
        while not stop_event.is_set():
            self._wake.clear()
            try:
                self.run_auto_once(stop_event)
            except Exception as exc:
                logger.error({"event": "auto_balance_check_failed", "error_type": type(exc).__name__})
            delay = self.rate_limit_remaining() or 60
            deadline = time.monotonic() + delay
            while not stop_event.is_set() and time.monotonic() < deadline:
                if self._wake.wait(timeout=min(5, max(0.1, deadline - time.monotonic()))):
                    break


openai_api_key_service = OpenAIAPIKeyService()


__all__ = ["OpenAIAPIKeyError", "OpenAIRateLimitError", "OpenAIAPIKeyService", "account_identity", "openai_api_key_service"]
