from __future__ import annotations

import time
import uuid
import hashlib
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from typing import Any

from services.account_data import AccountArchive, group_paths, profile
from services.account_events import account_events
from services.config import DATA_DIR, config
from services.import_source import Original, OriginalStore, parse_originals
from services.log_service import (
    LOG_TYPE_ACCOUNT,
    log_service,
)
from services.storage.base import StorageBackend
from utils.helper import anonymize_token


class AccountService:
    """账号池服务，使用 token -> account 的 dict 保存账号。"""

    _ACCESS_TOKEN_REFRESH_SKEW_SECONDS = 24 * 60 * 60
    _REFRESH_TOKEN_KEEPALIVE_SECONDS = 3 * 24 * 60 * 60
    _REFRESH_TOKEN_KEEPALIVE_ERROR_BACKOFF_SECONDS = 6 * 60 * 60
    _REFRESH_TOKEN_KEEPALIVE_BATCH_SIZE = 3
    _TOKEN_REFRESH_ERROR_BACKOFF_SECONDS = 5 * 60
    _OAUTH_TOKEN_URL = "https://auth.openai.com/oauth/token"
    _OAUTH_CLIENT_ID = "app_2SKx67EdpoN0G6j64rFvigXD"
    _OAUTH_USER_AGENT = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/145.0.0.0 Safari/537.36"
    )

    # 刷新进度追踪
    _refresh_progress: dict[str, dict] = {}
    _refresh_progress_lock = Lock()

    def __init__(self, storage_backend: StorageBackend):
        self.storage = storage_backend
        self._lock = Lock()
        self._token_refresh_lock = Lock()
        self._accounts = self._load_accounts()
        self._token_aliases: dict[str, str] = {}
        storage_path = getattr(self.storage, "file_path", None)
        archive_dir = storage_path.parent if isinstance(storage_path, Path) else DATA_DIR
        self._archive = AccountArchive(archive_dir / "account_data_archive.db")
        self._originals = OriginalStore(archive_dir / "account_originals.key")

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _decode_jwt_payload(token: str) -> dict:
        try:
            payload = str(token or "").split(".")[1]
            payload += "=" * ((4 - len(payload) % 4) % 4)
            import base64
            import json
            data = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    @staticmethod
    def _parse_time(value: object) -> datetime | None:
        raw = str(value or "").strip()
        if not raw:
            return None
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except Exception:
            try:
                parsed = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
            except Exception:
                return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _load_accounts(self) -> dict[str, dict]:
        accounts = self.storage.load_accounts()
        return {
            normalized["access_token"]: normalized
            for item in accounts
            if (normalized := self._normalize_account(item)) is not None
        }

    def _save_accounts(self) -> None:
        self.storage.save_accounts(list(self._accounts.values()))
        account_events.publish()

    def account_profiles(self, ids: set[str] | None = None) -> list[dict]:
        with self._lock:
            live = [dict(item) for item in self._accounts.values() if ids is None or item["profile_id"] in ids]
            archived = self._archive.read(ids)
        paths = group_paths()
        return [profile(item, paths) for item in live] + archived

    @staticmethod
    def _normalize_source_type(value: object) -> str:
        return str(value or "web").strip().lower() or "web"

    def _normalize_account(self, item: dict) -> dict | None:
        if not isinstance(item, dict):
            return None
        access_token = item.get("access_token") or item.get("accessToken") or ""
        if not access_token:
            return None
        normalized = dict(item)
        normalized.pop("accessToken", None)
        normalized["access_token"] = access_token
        if not normalized.get("profile_id"):
            normalized["profile_id"] = uuid.uuid4().hex
        if str(normalized.get("type") or "").strip().lower() == "codex":
            normalized["export_type"] = "codex"
            normalized.pop("type", None)
        normalized["type"] = normalized.get("type") or "free"
        normalized["status"] = normalized.get("status") or "正常"
        normalized["email"] = normalized.get("email") or None
        normalized["user_id"] = normalized.get("user_id") or None
        normalized["proxy"] = str(normalized.get("proxy") or "").strip()
        source_type = normalized.get("source_type")
        if not source_type and str(normalized.get("export_type") or "").strip().lower() == "codex":
            source_type = "codex"
        normalized["source_type"] = self._normalize_source_type(source_type)
        normalized["invalid_count"] = int(normalized.get("invalid_count") or 0)
        normalized["last_used_at"] = normalized.get("last_used_at")
        normalized["last_invalid_at"] = normalized.get("last_invalid_at") or None
        normalized["last_refresh_error"] = normalized.get("last_refresh_error") or None
        normalized["last_refresh_error_at"] = normalized.get("last_refresh_error_at") or None
        normalized["last_remote_checked_at"] = normalized.get("last_remote_checked_at") or None
        normalized["last_remote_check_attempt_at"] = normalized.get("last_remote_check_attempt_at") or None
        normalized["last_remote_check_error"] = normalized.get("last_remote_check_error") or None
        normalized["last_remote_check_error_at"] = normalized.get("last_remote_check_error_at") or None
        normalized["last_remote_check_event"] = normalized.get("last_remote_check_event") or None
        normalized["last_remote_check_result"] = normalized.get("last_remote_check_result") or None
        normalized["last_token_refresh_at"] = normalized.get("last_token_refresh_at") or None
        normalized["last_token_refresh_error"] = normalized.get("last_token_refresh_error") or None
        normalized["last_token_refresh_error_at"] = normalized.get("last_token_refresh_error_at") or None
        normalized["created_at"] = normalized.get("created_at") or AccountService._now()
        return normalized

    @staticmethod
    def _jwt_exp(access_token: str) -> int:
        try:
            return int(AccountService._decode_jwt_payload(access_token).get("exp") or 0)
        except (TypeError, ValueError):
            return 0

    @classmethod
    def _token_expires_in(cls, access_token: str) -> int | None:
        exp = cls._jwt_exp(access_token)
        if exp <= 0:
            return None
        return exp - int(time.time())

    @classmethod
    def _token_needs_refresh(cls, access_token: str, *, force: bool = False) -> bool:
        if force:
            return True
        remaining = cls._token_expires_in(access_token)
        return remaining is not None and remaining <= cls._ACCESS_TOKEN_REFRESH_SKEW_SECONDS

    @classmethod
    def _token_issued_at(cls, access_token: str) -> datetime | None:
        try:
            iat = int(cls._decode_jwt_payload(access_token).get("iat") or 0)
        except (TypeError, ValueError):
            return None
        if iat <= 0:
            return None
        return datetime.fromtimestamp(iat, tz=timezone.utc)

    @staticmethod
    def _safe_response_text(response: object, limit: int = 300) -> str:
        try:
            return str(getattr(response, "text", "") or "")[:limit]
        except Exception:
            return ""

    def _resolve_access_token_locked(self, access_token: str) -> str:
        token = str(access_token or "").strip()
        seen: set[str] = set()
        while token and token not in self._accounts and token in self._token_aliases and token not in seen:
            seen.add(token)
            token = self._token_aliases.get(token, token)
        return token

    def resolve_access_token(self, access_token: str) -> str:
        if not access_token:
            return ""
        with self._lock:
            return self._resolve_access_token_locked(access_token)

    def _get_account_for_token(self, access_token: str) -> tuple[str, dict | None]:
        with self._lock:
            resolved = self._resolve_access_token_locked(access_token)
            account = self._accounts.get(resolved)
            return resolved, dict(account) if account else None

    def _record_token_refresh_error(self, access_token: str, event: str, error: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            resolved = self._resolve_access_token_locked(access_token)
            current = self._accounts.get(resolved)
            if current is None:
                return
            next_item = dict(current)
            next_item["last_token_refresh_error"] = str(error or "refresh token failed")
            next_item["last_token_refresh_error_at"] = now
            account = self._normalize_account(next_item)
            if account is not None:
                self._accounts[resolved] = account
                self._save_accounts()
        log_service.add(
            LOG_TYPE_ACCOUNT,
            "refresh_token 刷新 access_token 失败",
            {"source": event, "token": anonymize_token(access_token), "error": str(error or "")},
        )

    def _recent_token_refresh_error(self, account: dict) -> bool:
        last_error_at = self._parse_time(account.get("last_token_refresh_error_at"))
        if last_error_at is None:
            return False
        return (datetime.now(timezone.utc) - last_error_at).total_seconds() < self._TOKEN_REFRESH_ERROR_BACKOFF_SECONDS

    def _recent_refresh_token_keepalive_error(self, account: dict, now: datetime) -> bool:
        last_error_at = self._parse_time(account.get("last_token_refresh_error_at"))
        if last_error_at is None:
            return False
        return (now - last_error_at).total_seconds() < self._REFRESH_TOKEN_KEEPALIVE_ERROR_BACKOFF_SECONDS

    def _refresh_token_keepalive_anchor(self, account: dict) -> datetime | None:
        return (
            self._parse_time(account.get("last_token_refresh_at"))
            or self._token_issued_at(str(account.get("access_token") or ""))
            or self._parse_time(account.get("created_at"))
        )

    def _refresh_token_keepalive_due_at(self, account: dict, now: datetime) -> datetime | None:
        # ChatGPT web sessions are issued for the ChatGPT browser client.  They
        # must not be refreshed with the legacy Platform OAuth client below.
        if self._normalize_source_type(account.get("source_type")) == "chatgpt_web":
            return None
        if not str(account.get("refresh_token") or "").strip():
            return None
        if account.get("status") == "禁用":
            return None
        if self._recent_refresh_token_keepalive_error(account, now):
            return None
        anchor = self._refresh_token_keepalive_anchor(account)
        if anchor is None:
            return now
        due_at = anchor + timedelta(seconds=self._REFRESH_TOKEN_KEEPALIVE_SECONDS)
        return due_at if due_at <= now else None

    def _request_access_token_refresh(self, refresh_token: str, account: dict | None = None) -> dict[str, str]:
        from curl_cffi import requests

        from services.proxy_service import proxy_settings

        session = requests.Session(**proxy_settings.build_session_kwargs(account=account, impersonate="chrome110", verify=True))
        try:
            response = session.post(
                self._OAUTH_TOKEN_URL,
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/x-www-form-urlencoded",
                    "User-Agent": self._OAUTH_USER_AGENT,
                },
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                    "client_id": self._OAUTH_CLIENT_ID,
                },
                timeout=60,
            )
            data = response.json() if response.text else {}
            if response.status_code != 200 or not isinstance(data, dict) or not data.get("access_token"):
                detail = ""
                if isinstance(data, dict):
                    detail = str(data.get("error_description") or data.get("error") or data.get("message") or "")
                detail = detail or self._safe_response_text(response)
                raise RuntimeError(f"oauth_refresh_http_{response.status_code}{': ' + detail if detail else ''}")
            return {
                "access_token": str(data.get("access_token") or "").strip(),
                "refresh_token": str(data.get("refresh_token") or refresh_token).strip(),
                "id_token": str(data.get("id_token") or "").strip(),
            }
        finally:
            session.close()

    def _apply_refreshed_tokens(self, old_access_token: str, token_data: dict, event: str) -> str:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            old_token = self._resolve_access_token_locked(old_access_token)
            current = self._accounts.get(old_token)
            if current is None:
                return old_token
            new_token = str(token_data.get("access_token") or old_token).strip()
            if not new_token:
                return old_token

            next_item = dict(current)
            next_item["access_token"] = new_token
            if token_data.get("refresh_token"):
                next_item["refresh_token"] = str(token_data.get("refresh_token") or "").strip()
            if token_data.get("id_token"):
                next_item["id_token"] = str(token_data.get("id_token") or "").strip()
            next_item["last_token_refresh_at"] = now
            next_item["last_token_refresh_error"] = None
            next_item["last_token_refresh_error_at"] = None
            next_item["invalid_count"] = 0
            next_item["last_invalid_at"] = None
            next_item["last_refresh_error"] = None
            next_item["last_refresh_error_at"] = None

            account = self._normalize_account(next_item)
            if account is None:
                return old_token

            rotated = new_token != old_token
            if rotated:
                self._accounts.pop(old_token, None)
                self._token_aliases[old_token] = new_token
            self._accounts[new_token] = account
            self._save_accounts()

        log_service.add(
            LOG_TYPE_ACCOUNT,
            "refresh_token 已刷新 access_token",
            {"source": event, "token": anonymize_token(new_token), "rotated": rotated},
        )
        return new_token

    def refresh_access_token(self, access_token: str, *, force: bool = False, event: str = "refresh_access_token") -> str:
        if not access_token:
            return ""
        with self._token_refresh_lock:
            resolved_token, account = self._get_account_for_token(access_token)
            if not account:
                return access_token
            active_token = str(account.get("access_token") or resolved_token or access_token)
            if self._normalize_source_type(account.get("source_type")) == "chatgpt_web":
                return active_token
            if not self._token_needs_refresh(active_token, force=force):
                return active_token
            refresh_token = str(account.get("refresh_token") or "").strip()
            if not refresh_token:
                return active_token
            if not force and self._recent_token_refresh_error(account):
                return active_token
            try:
                token_data = self._request_access_token_refresh(refresh_token, account)
            except Exception as exc:
                error_str = str(exc or "")
                self._record_token_refresh_error(active_token, event, error_str)
                return active_token
            return self._apply_refreshed_tokens(active_token, token_data, event)

    def list_expiring_access_tokens(self) -> list[str]:
        with self._lock:
            return [
                token
                for account in self._accounts.values()
                if self._normalize_source_type(account.get("source_type")) != "chatgpt_web"
                if str(account.get("refresh_token") or "").strip()
                and (token := str(account.get("access_token") or "").strip())
                and self._token_needs_refresh(token)
            ]

    def list_refresh_token_keepalive_tokens(self) -> list[str]:
        now = datetime.now(timezone.utc)
        due_items: list[tuple[datetime, str]] = []
        with self._lock:
            for account in self._accounts.values():
                due_at = self._refresh_token_keepalive_due_at(account, now)
                token = str(account.get("access_token") or "").strip()
                if due_at is not None and token:
                    due_items.append((due_at, token))
        due_items.sort(key=lambda item: item[0])
        return [token for _, token in due_items[: self._REFRESH_TOKEN_KEEPALIVE_BATCH_SIZE]]

    def keepalive_refresh_tokens(self, access_tokens: list[str]) -> dict[str, Any]:
        access_tokens = list(dict.fromkeys(token for token in access_tokens if token))
        if not access_tokens:
            return {"refreshed": 0, "errors": [], "items": self.list_accounts()}

        refreshed = 0
        errors = []
        for access_token in access_tokens:
            before = self.resolve_access_token(access_token)
            after = self.refresh_access_token(before, force=True, event="refresh_token_keepalive")
            account = self.get_account(after)
            if account and str(account.get("last_token_refresh_error") or "").strip():
                errors.append({
                    "token": anonymize_token(before),
                    "error": str(account.get("last_token_refresh_error") or "refresh token failed"),
                })
                continue
            if account:
                refreshed += 1

        return {
            "refreshed": refreshed,
            "errors": errors,
            "items": self.list_accounts(),
        }

    def list_tokens(self) -> list[str]:
        with self._lock:
            return list(self._accounts)

    def remove_invalid_token(
        self,
        access_token: str,
        event: str,
        quiet: bool = False,
        remove: bool | None = None,
        error: str | None = None,
    ) -> bool:
        return self.handle_invalid_token(
            access_token,
            event,
            error=error,
            quiet=quiet,
            remove=remove,
        )

    def handle_invalid_token(
        self,
        access_token: str,
        event: str,
        error: str | None = None,
        quiet: bool = False,
        remove: bool | None = None,
    ) -> bool:
        """统一处理鉴权异常账号。

        口径固定为：先记录异常，再按“自动移除异常账号”配置删除或保留异常状态。
        """
        self._record_invalid_token_seen(access_token, event, str(error or "invalid access token"))
        should_remove = config.auto_remove_invalid_accounts if remove is None else remove
        if not should_remove:
            return False
        removed = bool(self.delete_accounts([access_token], return_items=False)["removed"])
        if removed:
            log_service.add(LOG_TYPE_ACCOUNT, "自动移除异常账号",
                            {"source": event, "token": anonymize_token(access_token), "error": str(error or "")})
        elif access_token:
            self.update_account(access_token, {"status": "异常"}, quiet=quiet)
        return removed

    def get_account(self, access_token: str) -> dict | None:
        if not access_token:
            return None
        with self._lock:
            access_token = self._resolve_access_token_locked(access_token)
            account = self._accounts.get(access_token)
            return dict(account) if account else None

    def list_accounts(self) -> list[dict]:
        with self._lock:
            return [dict(item) for item in self._accounts.values()]

    def list_limited_tokens(self) -> list[str]:
        with self._lock:
            return [
                token
                for item in self._accounts.values()
                if item.get("status") == "限流"
                   and (token := item.get("access_token") or "")
            ]

    def _auto_remove_tokens_locked(
        self,
        *,
        remove_invalid: bool,
        remove_rate_limited: bool,
    ) -> tuple[list[str], list[str]]:
        invalid_tokens = [
            token
            for item in self._accounts.values()
            if remove_invalid
               and item.get("status") == "异常"
               and not item.get("login_failed")
               and (token := item.get("access_token") or "")
        ]
        rate_limited_tokens = [
            token
            for item in self._accounts.values()
            if remove_rate_limited
               and item.get("status") == "限流"
               and (token := item.get("access_token") or "")
        ]
        return invalid_tokens, rate_limited_tokens

    def preview_auto_remove_accounts(
        self,
        *,
        remove_invalid: bool | None = None,
        remove_rate_limited: bool | None = None,
    ) -> dict[str, Any]:
        remove_invalid = config.auto_remove_invalid_accounts if remove_invalid is None else bool(remove_invalid)
        remove_rate_limited = (
            config.auto_remove_rate_limited_accounts
            if remove_rate_limited is None
            else bool(remove_rate_limited)
        )
        with self._lock:
            invalid_tokens, rate_limited_tokens = self._auto_remove_tokens_locked(
                remove_invalid=remove_invalid,
                remove_rate_limited=remove_rate_limited,
            )
        invalid = len(invalid_tokens)
        rate_limited = len(rate_limited_tokens)
        return {
            "dry_run": True,
            "invalid": invalid,
            "rate_limited": rate_limited,
            "total_removed": invalid + rate_limited,
            "auto_remove_invalid_accounts": remove_invalid,
            "auto_remove_rate_limited_accounts": remove_rate_limited,
        }

    def cleanup_auto_remove_accounts(
        self,
        *,
        remove_invalid: bool | None = None,
        remove_rate_limited: bool | None = None,
    ) -> dict[str, Any]:
        remove_invalid = config.auto_remove_invalid_accounts if remove_invalid is None else bool(remove_invalid)
        remove_rate_limited = (
            config.auto_remove_rate_limited_accounts
            if remove_rate_limited is None
            else bool(remove_rate_limited)
        )
        with self._lock:
            invalid_tokens, rate_limited_tokens = self._auto_remove_tokens_locked(
                remove_invalid=remove_invalid,
                remove_rate_limited=remove_rate_limited,
            )

        target_tokens = list(dict.fromkeys([*invalid_tokens, *rate_limited_tokens]))
        result = self.delete_accounts(target_tokens, return_items=False) if target_tokens else {"removed": 0}
        removed = int(result.get("removed") or 0)
        if removed:
            log_service.add(
                LOG_TYPE_ACCOUNT,
                "按账号自动移除策略清理账号",
                {
                    "removed": removed,
                    "invalid": len(invalid_tokens),
                    "rate_limited": len(rate_limited_tokens),
                },
            )
        return {
            "dry_run": False,
            "invalid": len(invalid_tokens),
            "rate_limited": len(rate_limited_tokens),
            "total_removed": removed,
            "auto_remove_invalid_accounts": remove_invalid,
            "auto_remove_rate_limited_accounts": remove_rate_limited,
        }

    def list_normal_tokens(self) -> list[str]:
        with self._lock:
            return [
                token
                for item in self._accounts.values()
                if item.get("status") == "正常" and not item.get("login_failed")
                   and (token := item.get("access_token") or "")
            ]

    @staticmethod
    def _account_payload_token(item: dict) -> str:
        return str(item.get("access_token") or item.get("accessToken") or "").strip()

    @staticmethod
    def _prepare_account_payload(item: dict) -> dict | None:
        if not isinstance(item, dict):
            return None
        access_token = AccountService._account_payload_token(item)
        if not access_token:
            return None
        payload = dict(item)
        payload.pop("accessToken", None)
        payload["access_token"] = access_token

        # Browser/session exports commonly use camelCase. Normalize the token
        # family before persisting so imported accounts retain refresh support.
        for camel_key, snake_key in (
            ("refreshToken", "refresh_token"),
            ("idToken", "id_token"),
            ("sessionToken", "session_token"),
            ("expiresAt", "expired"),
        ):
            if not payload.get(snake_key) and payload.get(camel_key):
                payload[snake_key] = payload[camel_key]
            payload.pop(camel_key, None)
        # 历史导入文件里的 `type=codex` 是导出格式，不是号池套餐类型。
        if str(payload.get("type") or "").strip().lower() == "codex":
            payload["export_type"] = "codex"
            payload["source_type"] = "codex"
            payload.pop("type", None)
        if str(payload.get("export_type") or "").strip().lower() == "codex":
            payload["source_type"] = "codex"
        if payload.get("plan_type") and not payload.get("type"):
            payload["type"] = str(payload.get("plan_type") or "").strip()
        return payload

    def add_account_items(self, items: list[dict], return_items: bool = True) -> dict:
        payloads = [
            payload
            for item in items
            if (payload := self._prepare_account_payload(item)) is not None
        ]
        return self._add_account_payloads(payloads, return_items=return_items)

    def _seal_original_locked(self, original: Original) -> str:
        # Never generate a replacement key over an existing encrypted collection.
        create = not self._originals.key_path.exists() and not any(
            row.get("import_original") for row in self._accounts.values())
        return self._originals.seal(original, create=create)

    def export_originals(self, rows: list[dict]) -> str:
        return self._originals.export(rows)

    def restore_originals(self, profile_ids: list[str], source: str) -> int:
        parsed = parse_originals(source)
        originals = dict(parsed)
        if len(originals) != len(parsed):
            raise ValueError("原文中有重复邮箱，请每个邮箱只保留一条")
        ids = set(profile_ids)
        with self._lock:
            targets = {k: v for k, v in self._accounts.items() if v["profile_id"] in ids}
            if len(targets) != len(ids) or any(v.get("import_original") for v in targets.values()):
                raise ValueError("账号或原文已变更，请重新导出")
            emails = {k: str(v.get("email") or "").strip().casefold() for k, v in targets.items()}
            if len(set(emails.values())) != len(ids) or set(emails.values()) != originals.keys():
                raise ValueError("请只粘贴缺少原文的账号资料，每个邮箱一条。此次未保存。")
            updated = dict(self._accounts)
            for key, email in emails.items():
                updated[key] = {**targets[key], "import_original": self._seal_original_locked(originals[email])}
            self.storage.save_accounts(list(updated.values()))
            self._accounts = updated
            return len(targets)

    def save_login_result(self, result: dict, creator: str = "系统", *, original: Original | None = None,
                          skip_existing: bool = False) -> dict:
        """Persist one login outcome atomically, keeping the account's existing identity."""
        email = str(result.get("email") or "").strip().lower()
        if not email:
            raise ValueError("Login result has no email")
        ok = bool(result.get("ok"))
        token = str(result.get("access_token") or "").strip()
        if ok and not token:
            raise ValueError("Successful login has no access token")
        # Failed records use a local identifier and are excluded from token operations.
        key = token if ok else "batch-login-failed:" + hashlib.sha256(email.encode()).hexdigest()
        with self._lock:
            matching = {k: v for k, v in self._accounts.items() if str(v.get("email") or "").strip().lower() == email}
            existing = next((v for v in matching.values() if not v.get("login_failed")), next(iter(matching.values()), {}))
            attempted_at = float(result.get("attempted_at") or time.time())
            if (skip_existing and existing) or float(existing.get("last_login_at") or 0) > attempted_at:
                return dict(existing)
            error = re.sub(r"(?:https?|socks5h?)://\S+", "[链接已隐藏]", str(result.get("error") or "登录失败"))[:1000]
            current = dict(existing)
            if not existing:
                current["deferred_key"] = True
            if original is not None and (ok or not existing or existing.get("login_failed")):
                current["import_original"] = self._seal_original_locked(original)
            current.update(email=email, last_login_at=attempted_at, last_login_error="" if ok else error)
            if ok:
                if "login_socks5" in result:
                    current["login_socks5"] = result["login_socks5"]
                for field in ("account_id", "proxy", "login_ip", "login_ip_source", "login_network_at", "session_token", "cookie_header"):
                    if result.get(field):
                        current[field] = result[field]
                current.update(access_token=key, type=result.get("plan") or current.get("type") or "free",
                               status="正常", source_type="batch-login", login_failed=False,
                               last_refresh_error=None, last_token_refresh_error=None, invalid_count=0)
            elif not existing or existing.get("login_failed"):
                current.update(access_token=key, type=current.get("type") or "未读取",
                               status="异常", source_type="batch-login", login_failed=True,
                               last_refresh_error=error, last_refresh_error_at=self._now())
            else:
                # A failed retry must not replace an existing working token or its status.
                key = current["access_token"]
            current.setdefault("created_by_admin", creator)
            normalized = self._normalize_account(current)
            if normalized is None:
                raise ValueError("Invalid saved account")
            updated = {k: v for k, v in self._accounts.items() if k not in matching}
            updated[key] = normalized
            self.storage.save_accounts(list(updated.values()))
            self._accounts = updated
            account_events.publish()
            for old in matching:
                if old != key:
                    self._token_aliases[old] = key
            return dict(normalized)

    def add_accounts(self, tokens: list[str], source_type: str = "web", return_items: bool = True,
                     *, created_by_admin: str = "系统") -> dict:
        tokens = list(dict.fromkeys(token for token in tokens if token))
        if not tokens:
            return {"added": 0, "skipped": 0, "items": self.list_accounts() if return_items else []}
        return self._add_account_payloads([
            {"access_token": token, "source_type": self._normalize_source_type(source_type),
             "created_by_admin": created_by_admin, "_original": Original(token, time.time_ns())}
            for token in tokens
        ], return_items=return_items)

    def _add_account_payloads(self, payloads: list[dict], return_items: bool = True) -> dict:
        deduped: dict[str, dict] = {}
        for payload in payloads:
            if not isinstance(payload, dict):
                continue
            access_token = self._account_payload_token(payload)
            if not access_token:
                continue
            current = deduped.get(access_token, {})
            deduped[access_token] = {**current, **payload, "access_token": access_token}

        if not deduped:
            return {"added": 0, "skipped": 0, "items": self.list_accounts() if return_items else []}

        with self._lock:
            added = 0
            skipped = 0
            for payload in deduped.values():
                original = payload.pop("_original", None)
                if isinstance(original, Original):
                    payload["import_original"] = self._seal_original_locked(original)
            by_email = {
                row["email"].strip().casefold(): row
                for row in self._accounts.values() if isinstance(row.get("email"), str) and row["email"].strip()
            }
            for access_token, payload in deduped.items():
                current = self._accounts.get(access_token)
                if current is None:
                    added += 1
                    email = str(payload.get("email") or "").strip().casefold()
                    # A replacement login must retain the original account's policy.
                    previous = by_email.get(email)
                    current = {"created_at": self._now(), "created_by_admin": payload.get("created_by_admin", "系统"),
                               "deferred_key": previous is None or bool(previous.get("deferred_key"))}
                else:
                    skipped += 1
                incoming = dict(payload)
                # Imported copies must never inherit an archived record's identity.
                incoming.pop("profile_id", None)
                incoming.pop("deferred_key", None)
                incoming.pop("created_by_admin", None)
                if not incoming.get("created_at"):
                    incoming.pop("created_at", None)
                account = self._normalize_account(
                    {
                        **current,
                        **incoming,
                        "access_token": access_token,
                        "type": str(incoming.get("type") or current.get("type") or "free"),
                    }
                )
                if account is not None:
                    self._accounts[access_token] = account
            self._save_accounts()
            items = [dict(item) for item in self._accounts.values()] if return_items else []
            log_service.add(LOG_TYPE_ACCOUNT, f"新增 {added} 个账号，跳过 {skipped} 个",
                            {"added": added, "skipped": skipped})
        return {"added": added, "skipped": skipped, "items": items}

    def _remove_locked(self, targets: dict[str, dict], *, archive: bool = True) -> None:
        remaining = {key: item for key, item in self._accounts.items() if key not in targets}
        with self._archive.stage(list(targets.values()) if archive else []):
            self.storage.save_accounts(list(remaining.values()))
        self._accounts = remaining
        self._token_aliases = {
            old: new for old, new in self._token_aliases.items() if old not in targets and new not in targets
        }
        account_events.publish()

    def delete_accounts(self, tokens: list[str], return_items: bool = True, *, archive: bool = True) -> dict:
        target_set = set(token for token in tokens if token)
        if not target_set:
            return {"removed": 0, "items": self.list_accounts() if return_items else []}
        with self._lock:
            target_set = {self._resolve_access_token_locked(token) for token in target_set if token}
            targets = {token: self._accounts[token] for token in target_set if token in self._accounts}
            removed = len(targets)
            if removed:
                self._remove_locked(targets, archive=archive)
                log_service.add(LOG_TYPE_ACCOUNT, f"删除 {removed} 个账号", {"removed": removed})
            items = [dict(item) for item in self._accounts.values()] if return_items else []
        return {"removed": removed, "items": items}

    def set_claimed(self, profile_ids: list[str], claimed: bool, actor: str) -> int:
        """Validate the entire selection before saving a single immutable snapshot."""
        ids = set(profile_ids)
        with self._lock:
            targets = {key: row for key, row in self._accounts.items() if row["profile_id"] in ids}
            if not ids or len(targets) != len(ids) or {row["profile_id"] for row in targets.values()} != ids:
                raise ValueError("所选账号已变更，请刷新列表后重新选择")
            stamp = datetime.now(timezone.utc).isoformat()
            changes = {}
            for key, row in targets.items():
                if bool(row.get("claimed_at")) == claimed:
                    continue
                updated = dict(row)
                if claimed:
                    updated.update(claimed_at=stamp, claimed_by=actor)
                else:
                    updated.pop("claimed_at", None)
                    updated.pop("claimed_by", None)
                changes[key] = updated
            if changes:
                snapshot = {**self._accounts, **changes}
                self.storage.save_accounts(list(snapshot.values()))
                self._accounts = snapshot
                account_events.publish()
            return len(changes)

    def update_account(self, access_token: str, updates: dict, quiet: bool = False, *, retain: bool = False) -> dict | None:
        if not access_token:
            return None
        with self._lock:
            access_token = self._resolve_access_token_locked(access_token)
            current = self._accounts.get(access_token)
            if current is None:
                return None
            next_updates = dict(updates)
            next_updates.pop("import_original", None)
            next_updates.pop("profile_id", None)
            next_updates.pop("created_by_admin", None)
            account = self._normalize_account({**current, **next_updates, "access_token": access_token})
            if account is None:
                return None
            if account.get("status") == "限流" and config.auto_remove_rate_limited_accounts and not retain:
                self._remove_locked({access_token: account})
                log_service.add(LOG_TYPE_ACCOUNT, "自动移除限流账号", {"token": anonymize_token(access_token)})
                return None
            self._accounts[access_token] = account
            self._save_accounts()
            if not quiet:
                log_service.add(LOG_TYPE_ACCOUNT, "更新账号",
                                {"token": anonymize_token(access_token), "status": account.get("status")})
            return dict(account)
        return None

    def _record_refresh_success(self, access_token: str, event: str = "fetch_remote_info") -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            access_token = self._resolve_access_token_locked(access_token)
            current = self._accounts.get(access_token)
            if current is None:
                return
            next_item = dict(current)
            next_item["invalid_count"] = 0
            next_item["last_invalid_at"] = None
            next_item["last_refresh_error"] = None
            next_item["last_refresh_error_at"] = None
            next_item["last_remote_checked_at"] = now
            next_item["last_remote_check_attempt_at"] = now
            next_item["last_remote_check_error"] = None
            next_item["last_remote_check_error_at"] = None
            next_item["last_remote_check_event"] = event
            next_item["last_remote_check_result"] = "ok"
            account = self._normalize_account(next_item)
            if account is not None:
                self._accounts[access_token] = account

    def _record_remote_check_error(
        self,
        access_token: str,
        event: str,
        error: str,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            access_token = self._resolve_access_token_locked(access_token)
            current = self._accounts.get(access_token)
            if current is None:
                return
            next_item = dict(current)
            next_item["last_remote_check_attempt_at"] = now
            next_item["last_remote_check_error"] = str(error or "remote check failed")
            next_item["last_remote_check_error_at"] = now
            next_item["last_remote_check_event"] = event
            next_item["last_remote_check_result"] = "error"
            account = self._normalize_account(next_item)
            if account is not None:
                self._accounts[access_token] = account
                self._save_accounts()

    def _record_invalid_token_seen(
        self,
        access_token: str,
        event: str,
        error: str,
    ) -> bool:
        now = datetime.now(timezone.utc)
        with self._lock:
            access_token = self._resolve_access_token_locked(access_token)
            current = self._accounts.get(access_token)
            if current is None:
                return True
            next_item = dict(current)
            next_item["status"] = "异常"
            next_item["invalid_count"] = int(next_item.get("invalid_count") or 0) + 1
            next_item["last_invalid_at"] = now.isoformat()
            next_item["last_refresh_error"] = str(error or "invalid access token")
            next_item["last_refresh_error_at"] = now.isoformat()
            next_item["last_remote_checked_at"] = now.isoformat()
            next_item["last_remote_check_attempt_at"] = now.isoformat()
            next_item["last_remote_check_error"] = str(error or "invalid access token")
            next_item["last_remote_check_error_at"] = now.isoformat()
            next_item["last_remote_check_event"] = event
            next_item["last_remote_check_result"] = "invalid"
            account = self._normalize_account(next_item)
            if account is not None:
                self._accounts[access_token] = account
                self._save_accounts()
            log_service.add(
                LOG_TYPE_ACCOUNT,
                "标记异常账号",
                {"source": event, "token": anonymize_token(access_token), "error": str(error or "")},
            )
        return True

    def fetch_remote_info(
        self,
        access_token: str,
        event: str = "fetch_remote_info",
        remove_invalid: bool | None = None,
        *, retain: bool = False,
    ) -> dict[str, Any] | None:
        if not access_token:
            raise ValueError("access_token is required")

        account = self.get_account(access_token)
        if account and account.get("login_failed"):
            return account

        active_token = self.refresh_access_token(access_token, event=f"{event}:preflight") or access_token
        try:
            from services.openai_backend_api import (
                InvalidAccessTokenError,
                OpenAIBackendAPI,
            )
            with OpenAIBackendAPI(active_token) as backend:
                result = backend.get_user_info()
        except InvalidAccessTokenError as exc:
            refreshed_token = self.refresh_access_token(active_token, force=True, event=f"{event}:invalid_access_token")
            if refreshed_token and refreshed_token != active_token:
                try:
                    with OpenAIBackendAPI(refreshed_token) as backend:
                        result = backend.get_user_info()
                except InvalidAccessTokenError as retry_exc:
                    self.handle_invalid_token(
                        refreshed_token,
                        event,
                        error=str(retry_exc),
                        remove=remove_invalid,
                    )
                    raise
                except Exception as retry_exc:
                    self._record_remote_check_error(refreshed_token, event, str(retry_exc))
                    raise
                active_token = refreshed_token
            else:
                self.handle_invalid_token(
                    active_token,
                    event,
                    error=str(exc),
                    remove=remove_invalid,
                )
                raise
        except Exception as exc:
            self._record_remote_check_error(active_token, event, str(exc))
            raise
        self._record_refresh_success(active_token, event)
        updated = self.update_account(active_token, result, retain=True) if retain else self.update_account(active_token, result)
        if updated is not None:
            return updated
        # update_account 可能因为“自动移除限流账号”删除了远程确认限流的账号。
        # 调用方仍需要知道本次预检的真实结果，不能把它混成普通预检失败。
        return {**result, "access_token": active_token, "_removed_after_refresh": True}

    # ---- 刷新进度追踪 ----

    def init_refresh_progress(self, progress_id: str, total: int) -> None:
        """初始化刷新进度记录。"""
        with self._refresh_progress_lock:
            self._refresh_progress[progress_id] = {
                "total": total,
                "processed": 0,
                "done": False,
                "error": None,
                "status_counts": {"正常": 0, "限流": 0, "异常": 0, "禁用": 0},
            }

    def update_refresh_progress(self, progress_id: str, token: str) -> None:
        """刷新单个账号后，更新进度计数。"""
        account = self.get_account(token)
        status = str(account.get("status") or "正常").strip() if account else "异常"

        with self._refresh_progress_lock:
            progress = self._refresh_progress.get(progress_id)
            if progress is None:
                return
            progress["processed"] += 1
            progress["status_counts"][status] = progress["status_counts"].get(status, 0) + 1

    def finish_refresh_progress(self, progress_id: str, result: dict | None = None, error: str | None = None) -> None:
        """标记刷新完成。"""
        with self._refresh_progress_lock:
            progress = self._refresh_progress.get(progress_id)
            if progress is None:
                return
            progress["done"] = True
            progress["result"] = result
            if error:
                progress["error"] = error

    def get_refresh_progress(self, progress_id: str) -> dict | None:
        """查询刷新进度。"""
        with self._refresh_progress_lock:
            progress = self._refresh_progress.get(progress_id)
            return dict(progress) if progress else None

    def clean_refresh_progress(self, progress_id: str) -> None:
        """清理过期进度记录。"""
        with self._refresh_progress_lock:
            self._refresh_progress.pop(progress_id, None)
    def refresh_accounts(
        self,
        access_tokens: list[str],
        progress_id: str | None = None,
        remove_invalid: bool | None = None,
    ) -> dict[str, Any]:
        access_tokens = list(dict.fromkeys(
            token for token in access_tokens
            if token and not (self.get_account(token) or {}).get("login_failed")
        ))
        if not access_tokens:
            items = self.list_accounts()
            result = {"refreshed": 0, "errors": [], "items": items}
            if progress_id:
                self.finish_refresh_progress(progress_id, result)
            return result

        refreshed = 0
        errors = []
        max_workers = min(10, len(access_tokens))

        if progress_id:
            self.init_refresh_progress(progress_id, len(access_tokens))

        executor = ThreadPoolExecutor(max_workers=max_workers)
        try:
            futures = {
                executor.submit(self.fetch_remote_info, token, "refresh_accounts", remove_invalid): token
                for token in access_tokens
            }
            for future in as_completed(futures):
                token = futures[future]
                try:
                    account = future.result()
                except (KeyboardInterrupt, SystemExit):
                    executor.shutdown(wait=False, cancel_futures=True)
                    raise
                except Exception as exc:
                    error_str = str(exc)
                    # TLS/代理连接错误是网络问题，不计入账号失败
                    from utils.diagnostics import is_tls_connection_error
                    if not is_tls_connection_error(error_str):
                        errors.append({"token": anonymize_token(token), "error": error_str})
                else:
                    if account is not None:
                        refreshed += 1

                if progress_id:
                    self.update_refresh_progress(progress_id, token)
        except (KeyboardInterrupt, SystemExit):
            if progress_id:
                self.finish_refresh_progress(progress_id, error="cancelled")
            executor.shutdown(wait=False, cancel_futures=True)
            raise
        else:
            executor.shutdown(wait=True, cancel_futures=True)

        result = {
            "refreshed": refreshed,
            "errors": errors,
            "items": self.list_accounts(),
        }

        if progress_id:
            self.finish_refresh_progress(progress_id, result)

        return result


account_service = AccountService(config.get_storage_backend())
