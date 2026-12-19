"""Save completed login results independently of the browser's lifetime."""
from time import time
from services.account_service import account_service
from services.import_source import Original
from services.openai_api_key_service import openai_api_key_service
from services import recharge_automation


def persist_login_result(result: dict, creator: str = "系统", *, original: Original | None = None,
                         skip_existing: bool = False) -> None:
    result.setdefault("attempted_at", time())
    saved = account_service.save_login_result(result, creator, original=original, skip_existing=skip_existing)
    if skip_existing and saved.get("last_login_at") != result["attempted_at"]:
        result.update(imported=True, skipped=True, saved_account_id=saved["profile_id"])
        result.pop("import_error", None)
        return
    is_latest_login = result.get("ok") and saved.get("last_login_at") == result["attempted_at"]
    if is_latest_login:
        openai_api_key_service.import_credentials(result, deferred=bool(saved.get("deferred_key")))
    result.update(imported=True, saved_account_id=saved["profile_id"])
    result.pop("import_error", None)
    if result.get("ok"):
        try:
            account_service.fetch_remote_info(saved["access_token"], "batch_import", remove_invalid=False, retain=True)
        except Exception:
            # A metadata request can fail after the account has been saved successfully.
            result["profile_error"] = "账号已保存，部分资料暂未读取"
    if is_latest_login:
        try:
            billing = recharge_automation.query_and_save(saved["access_token"])
            if billing.get("subscription_error"):
                result["recharge_error"] = billing["subscription_error"]
        except Exception as exc:
            # Billing is supplementary data. Never roll back a successful login
            # or invent a payment timestamp when the upstream query fails.
            result["recharge_error"] = str(exc)[:300]
