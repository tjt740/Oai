from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

from curl_cffi.requests import Session

from services.proxy_service import proxy_settings


ACCOUNT_CHECK_URL = "https://chatgpt.com/backend-api/accounts/check/v4-2023-04-27"
TRANSACTION_HISTORY_URL = "https://chatgpt.com/backend-api/payments/transaction-history"
_ZERO_DECIMAL_CURRENCIES = {
    "BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG", "RWF",
    "UGX", "UYI", "VND", "VUV", "XAF", "XOF", "XPF",
}
_THREE_DECIMAL_CURRENCIES = {"BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"}
_PLAN_NAMES = {
    "chatgptprolite": "ChatGPT Pro 100",
    "chatgptpromax": "ChatGPT Pro 500",
    "chatgptplus": "ChatGPT Plus",
    "chatgptfree": "ChatGPT Free",
}


def _clean(value: object) -> str:
    return str(value or "").strip()


def _paid_timestamp(value: object) -> datetime | None:
    raw = _clean(value)
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _amount_text(amount: object, currency: object) -> str:
    code = _clean(currency).upper()
    try:
        minor_units = Decimal(str(amount))
    except (InvalidOperation, ValueError):
        return ""
    exponent = 0 if code in _ZERO_DECIMAL_CURRENCIES else 3 if code in _THREE_DECIMAL_CURRENCIES else 2
    value = minor_units / (Decimal(10) ** exponent)
    formatted = f"{value:,.{exponent}f}"
    return f"{code} {formatted}" if code else formatted


class OpenAIBillingError(RuntimeError):
    pass


class OpenAIBillingService:
    """Read paid ChatGPT subscription and credit transactions for one account."""

    def __init__(self, *, session_factory: Callable[[dict[str, Any]], Any] | None = None) -> None:
        self._session_factory = session_factory or self._new_session

    @staticmethod
    def _new_session(account: dict[str, Any]) -> Session:
        return Session(**proxy_settings.build_session_kwargs(account=account, impersonate="chrome"))

    @staticmethod
    def _transaction(item: dict[str, Any]) -> dict[str, Any] | None:
        if _clean(item.get("status")).lower() != "paid":
            return None
        paid_at = _paid_timestamp(item.get("created_at"))
        if paid_at is None:
            return None
        product_data = item.get("product") if isinstance(item.get("product"), dict) else {}
        product_type = _clean(product_data.get("type")).lower()
        if product_type not in {"subscription", "credits"}:
            return None
        plan = _clean(product_data.get("plan"))
        product = "额度充值" if product_type == "credits" else _PLAN_NAMES.get(plan.lower(), "ChatGPT 订阅")
        return {
            "paid_at": paid_at.isoformat().replace("+00:00", "Z"),
            "product": product,
            "plan": plan,
            "amount_text": _amount_text(item.get("amount"), item.get("currency")),
            "status": "paid",
            "_timestamp": paid_at.timestamp(),
            "_kind": "credit" if product_type == "credits" else "subscription",
        }

    @staticmethod
    def _subscription(session, headers: dict, account_id: str, payment: dict | None) -> dict:
        """A paid transaction can outlive the subscription. Check the same workspace."""
        unknown = {"subscription_active": None, "subscription_expires_at": None}
        if not payment:
            return unknown
        try:
            response = session.get(ACCOUNT_CHECK_URL, headers=headers, timeout=20)
            if response.status_code != 200:
                return {**unknown, "subscription_error": f"订阅有效期查询失败（HTTP {response.status_code}）"}
            accounts = response.json()["accounts"]
            current = next(row for row in accounts.values()
                           if (row.get("account") or {}).get("account_id") == account_id)
            profile = current["account"]
            entitlement = current["entitlement"]
            active = entitlement.get("has_active_subscription")
            expiry = _paid_timestamp(entitlement.get("expires_at"))
            if (active is False or profile.get("is_deactivated")
                    or _clean(profile.get("plan_type")).lower() == "free"
                    or (expiry and expiry <= datetime.now(timezone.utc))):
                active = False
            elif active is not True or not expiry:
                return {**unknown, "subscription_error": "未能确认当前订阅有效期"}
            elif entitlement.get("is_active_subscription_gratis") or entitlement.get("is_delinquent"):
                active = False
            elif not payment.get("plan") or _clean(entitlement.get("subscription_plan")).lower() != payment["plan"].lower():
                return {**unknown, "subscription_error": "当前订阅与付款套餐不一致"}
            return {
                "subscription_active": active,
                "subscription_expires_at": expiry.isoformat() if expiry else None,
            }
        except Exception:
            return {**unknown, "subscription_error": "未能核实该账号的订阅有效期"}

    def query(self, account: dict[str, Any]) -> dict[str, Any]:
        access_token = _clean(account.get("access_token"))
        account_id = _clean(account.get("account_id") or account.get("user_id"))
        if not access_token:
            raise OpenAIBillingError("账号缺少登录凭证，请重新登录后再试")
        if not account_id:
            raise OpenAIBillingError("账号缺少 ChatGPT 账号 ID，请刷新账号信息后再试")

        session = self._session_factory(account)
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
            "Referer": "https://chatgpt.com/settings/billing",
            "chatgpt-account-id": account_id,
        }
        cookie_header = _clean(account.get("cookie_header"))
        session_token = _clean(account.get("session_token") or account.get("sessionToken"))
        if session_token and "__Secure-next-auth.session-token=" not in cookie_header:
            cookie_header = f"{cookie_header}; " if cookie_header else ""
            cookie_header += f"__Secure-next-auth.session-token={session_token}"
        if cookie_header:
            headers["Cookie"] = cookie_header
        try:
            try:
                response = session.get(
                    TRANSACTION_HISTORY_URL,
                    params={"account_id": account_id, "limit": 4},
                    headers=headers,
                    timeout=30,
                )
            except Exception as exc:
                raise OpenAIBillingError("无法连接 ChatGPT 账单服务，请检查网络或代理后重试") from exc

            status_code = int(getattr(response, "status_code", 0) or 0)
            if status_code in {401, 403}:
                raise OpenAIBillingError("ChatGPT 登录状态已失效，请重新登录或导入账号")
            if status_code != 200:
                raise OpenAIBillingError(f"账单查询失败（HTTP {status_code or '未知'}）")
            try:
                payload = response.json()
            except Exception as exc:
                raise OpenAIBillingError("ChatGPT 返回了无法识别的账单数据") from exc
            transactions = payload.get("transactions") if isinstance(payload, dict) else None
            if not isinstance(transactions, list):
                raise OpenAIBillingError("ChatGPT 返回的账单数据不完整")

            records = [
                record
                for item in transactions
                if isinstance(item, dict)
                for record in [self._transaction(item)]
                if record is not None
            ]
            records.sort(key=lambda record: record["_timestamp"], reverse=True)
            latest_subscription = next((record for record in records if record["_kind"] == "subscription"), None)
            latest_credit = next((record for record in records if record["_kind"] == "credit"), None)

            def public(record: dict[str, Any] | None) -> dict[str, Any] | None:
                if record is None:
                    return None
                return {key: value for key, value in record.items() if not key.startswith("_")}

            return {
                "latest_subscription": public(latest_subscription),
                "latest_credit": public(latest_credit),
                **self._subscription(session, headers, account_id, latest_subscription),
                "checked_at": datetime.now(timezone.utc).isoformat(),
            }
        finally:
            close = getattr(session, "close", None)
            if callable(close):
                close()


openai_billing_service = OpenAIBillingService()


__all__ = ["OpenAIBillingError", "OpenAIBillingService", "openai_billing_service"]
