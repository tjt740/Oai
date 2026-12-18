"""Save completed login results independently of the browser's lifetime."""
from time import time
from services.account_service import account_service
from services.openai_api_key_service import openai_api_key_service


def persist_login_result(result: dict, creator: str = "系统") -> None:
    result.setdefault("attempted_at", time())
    saved = account_service.save_login_result(result, creator)
    if result.get("ok") and saved.get("last_login_at") == result["attempted_at"]:
        openai_api_key_service.import_credentials(result)
    result.update(imported=True, saved_account_id=saved["profile_id"])
    result.pop("import_error", None)
    if result.get("ok"):
        try:
            account_service.fetch_remote_info(saved["access_token"], "batch_import", remove_invalid=False, retain=True)
        except Exception:
            # A metadata request can fail after the account has been saved successfully.
            result["profile_error"] = "账号已保存，部分资料暂未读取"
