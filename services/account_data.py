"""Read-only account profiles. Only the fields below can reach the archive or UI."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from services.account_directory import network_record
from services.account_status import account_status_payload
from services.config import config

BEIJING = timezone(timedelta(hours=8))


def text(value: object) -> str:
    return str(value).strip() if isinstance(value, (str, int)) else ""


def beijing_time(value: object) -> str:
    try:
        stamp = datetime.fromisoformat(text(value).replace("Z", "+00:00"))
        if stamp.tzinfo is None:  # AccountService._now stores UTC without a suffix.
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(BEIJING).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OverflowError):
        return ""


def group_paths() -> dict[str, list[dict]]:
    groups = {
        text(item.get("id")): item for item in config.get().get("account_groups") or []
        if isinstance(item, dict) and text(item.get("id"))
    }
    paths = {}
    for key in groups:
        seen = set()
        path = []
        current = key
        while current in groups and current not in seen:
            seen.add(current)
            group = groups[current]
            path.append({"id": current, "name": text(group.get("name")) or current})
            current = text(group.get("parent_id"))
        paths[key] = list(reversed(path))
    return paths


def auth_type(item: dict) -> str:
    explicit = text(item.get("auth_type"))
    if explicit:
        return explicit.lower()
    source = item.get("source_type")
    if source in ("codex", "oauth_login") or item.get("oauth_refresh_token"):
        return "oauth"
    if source == "batch-login":
        return "batch-login"
    if source == "chatgpt_web" or item.get("session_token"):
        return "web"
    if item.get("refresh_token"):
        return "oauth"
    if item.get("password"):
        return "password"
    return "token"


def profile(item: dict, paths: dict, deleted_at: str = "") -> dict:
    group_id = text(item.get("group_id"))
    path = paths.get(group_id, [{"id": group_id, "name": group_id}] if group_id else [])
    network = network_record(item)
    return {
        "id": item["profile_id"],
        **{key: text(item.get(key)) for key in (
            "email", "username", "user_id", "account_id", "source_type", "type", "created_by_admin",
        )},
        **{key: beijing_time(item.get(key)) for key in (
            "created_at", "updated_at", "last_used_at", "last_remote_checked_at", "restore_at",
        )},
        **account_status_payload(item),
        "group_path": path,
        "auth_type": auth_type(item),
        "client_id": text(item.get("oauth_client_id") or item.get("client_id")),
        "has_password": bool(item.get("password")),
        "has_refresh_token": bool(item.get("oauth_refresh_token") or item.get("refresh_token")),
        "login_ip": network.get("login_ip", ""),
        "login_socks5": network.get("login_socks5", ""),
        "deleted_at": deleted_at,
    }


class AccountArchive:
    """Local history, separate from the live pool and its credential storage."""

    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def stage(self, accounts: list[dict]):
        if not accounts:
            yield
            return
        deleted = datetime.now(BEIJING).strftime("%Y-%m-%d %H:%M:%S")
        paths = group_paths()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS profiles (id TEXT PRIMARY KEY, snapshot TEXT NOT NULL)")
            db.executemany("INSERT INTO profiles VALUES (?, ?)", (
                (row["profile_id"], json.dumps(profile(row, paths, deleted), ensure_ascii=False))
                for row in accounts
            ))
            # If saving the live pool fails the insert rolls back as well.
            yield

    def read(self, ids: set[str] | None = None) -> list[dict]:
        if not self.path.exists():
            return []
        with closing(sqlite3.connect(self.path)) as db:
            if ids is None:
                return [json.loads(row[0]) for row in db.execute("SELECT snapshot FROM profiles")]
            result = []
            keys = list(ids)
            for i in range(0, len(keys), 500):
                chunk = keys[i:i + 500]
                placeholders = ",".join("?" for _ in chunk)
                rows = db.execute(f"SELECT snapshot FROM profiles WHERE id IN ({placeholders})", chunk)
                result.extend(json.loads(row[0]) for row in rows)
            return result
