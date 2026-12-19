"""Activate a verified subscription benefit for the existing API organization."""
from decimal import Decimal, InvalidOperation
from time import time
from uuid import uuid4

from services.account_directory import subscription_current, subscription_deadline
from services.credit_browser import CreditBrowser
from services.openai_billing_service import openai_billing_service
from services.proxy_service import proxy_settings

ROOT = "https://chatgpt.com/backend-api/"


def activate(service, account, *, browser_factory=CreditBrowser):
    from services.openai_api_key_service import OpenAIAPIKeyError, account_identity, _parse_timestamp, _now_iso
    identity = account_identity(account)
    if account.get("login_failed") or account.get("status") == "禁用":
        raise OpenAIAPIKeyError("账号不可用，无法领取订阅额度")
    source = str(account.get("account_id") or "")
    if not source:
        raise OpenAIAPIKeyError("缺少订阅账号标识")
    saved = service._record(account)
    known = saved.get("credit_benefit") or {}
    inspect_only = (known.get("status") == "active" and known.get("source_account_id") == source
                    and known.get("organization_id") == saved.get("organization_id"))
    if not inspect_only:
        info = openai_billing_service.query(account)
        due = subscription_deadline(info)
        if not due or due > time() or not subscription_current(info, time()):
            raise OpenAIAPIKeyError("订阅须核验有效且已付款满 7 天，才能领取额度")

    with service._account_lock(identity):
        remaining = service.rate_limit_remaining()
        if remaining:
            from services.openai_api_key_service import OpenAIRateLimitError
            raise OpenAIRateLimitError("OpenAI 请求限流", remaining)
        record = service._record(account)
        prior = record.get("credit_benefit") or {}
        with service._session_factory(account) as session:
            record, sensitive_id, org, _ = service._onboard(session, account)
            headers = {"Authorization": "Bearer " + record["platform_access_token"],
                       "ChatGPT-Account-ID": source, "Accept": "application/json"}
            authorization_refreshed = False

            def call(path, *, body=None, token=None):
                nonlocal authorization_refreshed
                h = dict(headers)
                if token:
                    h["OpenAI-Sentinel-Token"] = token
                kwargs = dict(headers=h, timeout=30, allow_redirects=False)
                response = session.get(ROOT + path, **kwargs) if body is None else session.post(ROOT + path, json=body, **kwargs)
                if response.status_code == 401 and not authorization_refreshed and record.get("platform_refresh_token"):
                    authorization_refreshed = True
                    renewed = service._refresh_platform(session, account)
                    headers["Authorization"] = h["Authorization"] = "Bearer " + renewed["platform_access_token"]
                    response = session.get(ROOT + path, **kwargs) if body is None else session.post(ROOT + path, json=body, **kwargs)
                if response.status_code not in (200, 201):
                    raise service._request_error(response, "订阅额度领取失败")
                return service._response_json(response)

            def save(**values):
                nonlocal prior
                prior = {**prior, **values, "checked_at": _now_iso()}
                service._update(identity, {"credit_benefit": prior})

            status = call("product-account-links/organizations/" + org)
            link = status.get("link")
            if link:
                if link.get("source_account_id") != source:
                    raise OpenAIAPIKeyError("API 组织已关联其他订阅，未修改现有绑定")
                if link.get("state") == "active":
                    save(status="active", organization_id=org, source_account_id=source, link_id=link["id"])
                    if not prior.get("operation_id") and not prior.get("received"):
                        payload = call("product-account-links/accounts/" + source +
                                       "/benefits/chatgpt_api_credits_promo?destination_type=api_org")
                        benefit = payload.get("benefit") or {}
                        try:
                            period = Decimal(str(benefit.get("period_credit_amount_usd")))
                            valid = period.is_finite() and period > 0
                        except InvalidOperation:
                            valid = False
                        if (payload.get("ineligibility_reason") != "already_linked" or not valid
                                or benefit.get("currency") != "USD" or not _parse_timestamp(benefit.get("expires_at"))):
                            raise OpenAIAPIKeyError("已有关联，但历史赠送额度信息尚未核实")
                        save(receipt_source="existing_link", period_credit_amount_usd=str(period),
                             expires_at=benefit["expires_at"])
                    return prior
            if inspect_only:
                raise OpenAIAPIKeyError("原订阅关联状态已变化，未提交新的领取申请")
            if prior.get("organization_id") and prior["organization_id"] != org:
                raise OpenAIAPIKeyError("领取目标组织已变化，请核对之前的领取记录")
            if prior.get("source_account_id") and prior["source_account_id"] != source:
                raise OpenAIAPIKeyError("领取来源账号已变化，请核对之前的领取记录")
            if not link and status.get("can_link") is not True:
                raise OpenAIAPIKeyError("当前 API 组织暂不允许关联订阅")
            accounts = call("accounts/check/v4-2023-04-27").get("accounts", {})
            matches = [v for v in accounts.values() if isinstance(v, dict) and (v.get("account") or {}).get("account_id") == source]
            if not matches or not any((v.get("account") or {}).get("account_user_role") == "account-owner"
                                      and v.get("can_access_with_session") and not (v.get("account") or {}).get("is_deactivated") for v in matches):
                raise OpenAIAPIKeyError("未能核实当前订阅所有者，未发起领取")
            links = call("product-account-links/accounts/" + source + "?destination_types=api_org").get("links")
            if not isinstance(links, list):
                raise OpenAIAPIKeyError("订阅绑定状态返回不完整")
            if any(l.get("destination_account_id") != org for l in links):
                raise OpenAIAPIKeyError("订阅已关联其他组织，未修改现有绑定")
            destination = call("product-account-links/discovery?account_id=" + source + "&destination_type=api_org")
            eligible_orgs = [d for d in destination.get("destinations", []) if d.get("destination_account_id") == org]
            if not eligible_orgs or any((_parse_timestamp(d.get("destination_reserved_until")) or 0) > time() for d in eligible_orgs):
                raise OpenAIAPIKeyError("当前 API 组织暂不允许关联此订阅")
            with browser_factory(proxy_settings.get_profile(account=account).proxy_url) as browser:
                if not prior.get("operation_id") and not link:
                    preview = call("product-account-links/accounts/" + source +
                                   "/benefits/chatgpt_api_credits_promo?destination_type=api_org", token=browser.token())
                    offer = preview.get("offer") or {}
                    try:
                        amount = Decimal(str(offer.get("claimable_credit_amount_usd")))
                        period = Decimal(str(offer.get("period_credit_amount_usd")))
                        valid = amount.is_finite() and period.is_finite() and 0 < amount <= period
                    except (InvalidOperation, TypeError):
                        valid = False
                    if not preview.get("eligible") or preview.get("ineligibility_reason") or not valid or offer.get("currency") != "USD" or (_parse_timestamp(offer.get("expires_at")) or 0) <= time():
                        reason = str(preview.get("ineligibility_reason") or "unverified_offer")
                        save(status="ineligible", reason=reason if reason.replace("_", "").isalnum() else "unverified_offer")
                        raise OpenAIAPIKeyError("官方暂未允许领取订阅额度")
                    from services.openai_api_key_service import PLATFORM_CREDITS_URL, _credit_grants
                    before = session.get(PLATFORM_CREDITS_URL, headers={
                        "Authorization": "Bearer " + sensitive_id, "OpenAI-Organization": org}, timeout=30)
                    if before.status_code != 200:
                        raise service._request_error(before, "领取前额度核验失败")
                    grant_ids = [g["id"] for g in _credit_grants(service._response_json(before)) if g.get("id")]
                    save(status="prepared", operation_id=str(uuid4()), source_account_id=source,
                         organization_id=org, amount_usd=str(amount), expires_at=offer["expires_at"],
                         prior_grant_ids=grant_ids)
                if not prior.get("operation_id"):
                    # The official pending link belongs to this exact source and organization.
                    save(status="prepared", operation_id=str(uuid4()), source_account_id=source, organization_id=org)
                token = browser.token()
                save(status="submitting", attempted_at=_now_iso())
                result = call("product-account-links/accounts/" + source,
                              body={"operation_id": prior["operation_id"], "destination_type": "api_org", "destination_account_id": org},
                              token=token)
                if result.get("source_account_id") != source or result.get("destination_account_id") != org or result.get("state") not in ("pending", "active"):
                    raise OpenAIAPIKeyError("领取回执与目标账号或组织不一致，需核对")
                save(status=result["state"], link_id=result.get("id"), linked_at=_now_iso())
                return prior
