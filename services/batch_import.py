"""Save completed login results independently of the browser's lifetime."""
from time import time
from services.account_service import account_service
from services.openai_api_key_service import openai_api_key_service
from services import recharge_automation
from services import api_key_automation


def persist_login_result(result: dict, creator: str = "系统") -> None:
    result.setdefault("attempted_at", time())
    saved = account_service.save_login_result(result, creator)
    is_latest_login = result.get("ok") and saved.get("last_login_at") == result["attempted_at"]
    if is_latest_login:
        openai_api_key_service.import_credentials(result)
        if result.get("platform_access_token") or result.get("platform_refresh_token"):
            openai_api_key_service.set_auto(result, True)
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
            recharge_automation.query_and_save(saved["access_token"])
        except Exception as exc:
            # Billing is supplementary data. Never roll back a successful login
            # or invent a payment timestamp when the upstream query fails.
            result["recharge_error"] = str(exc)[:300]
        try:
            api_key_automation.extract_and_save(saved["access_token"])
        except Exception as exc:
            # Platform/API-key errors must not undo the saved ChatGPT login.
            result["api_key_error"] = str(exc)[:300]
