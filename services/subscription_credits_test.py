from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, MagicMock, patch
from services import subscription_credits as claim
from services.openai_api_key_service import OpenAIAPIKeyService, OpenAIAPIKeyError, account_identity, _credit_grants, _credit_expiry


class CreditClaimTests(TestCase):
    def setUp(self):
        self.folder = self.enterContext(TemporaryDirectory())
        self.session = MagicMock()
        self.service = OpenAIAPIKeyService(Path(self.folder), session_factory=lambda _: self.session)
        self.row = {"email": "fixture@example.invalid", "account_id": "chat-fixture", "access_token": "chat-token"}
        self.service.import_credentials({**self.row, "platform_access_token": "platform-fixture"})
        self.identity = account_identity(self.row)
        self.enterContext(patch.object(self.service, "_onboard", side_effect=lambda *_:
            (self.service._record(self.row), "fixture", "org-fixture", "project-fixture")))
        self.billing = self.enterContext(patch.object(claim.openai_billing_service, "query", return_value={
            "latest_subscription": {"status": "paid", "paid_at": "2020-01-01T00:00:00Z"},
            "subscription_active": True, "subscription_expires_at": "2099-01-01T00:00:00Z"}))
        self.browser = MagicMock()
        self.browser.return_value.__enter__.return_value.token.return_value = "official-sdk-fixture"
        self.link = {"source_account_id": "chat-fixture", "destination_account_id": "org-fixture", "id": "link-fixture", "state": "active"}
        self.posts = []
        self.org_link = None
        self.account_links = []
        self.session.__enter__.return_value = self.session
        self.session.get.side_effect = self.get
        self.session.post.side_effect = self.post

    def response(self, body, status=200):
        result = Mock(status_code=status)
        result.json.return_value = body
        return result

    def get(self, url, **kwargs):
        if "credit_grants" in url:
            return self.response({"total_available": 0, "grants": {"data": []}})
        if "/organizations/" in url:
            return self.response({"can_link": True, "link": self.org_link})
        if "/benefits/" in url and self.org_link:
            return self.response({"eligible": False, "ineligibility_reason": "already_linked", "offer": None,
                "benefit": {"currency": "USD", "period_credit_amount_usd": "100", "expires_at": "2099-01-01T00:00:00Z"}})
        if "/benefits/" in url:
            return self.response({"eligible": True, "offer": {"currency": "USD", "claimable_credit_amount_usd": "40.50",
                "period_credit_amount_usd": "100", "expires_at": "2099-01-01T00:00:00Z"}})
        if "/discovery" in url:
            return self.response({"destinations": [{"destination_account_id": "org-fixture"}]})
        if "accounts/check/" in url:
            return self.response({"accounts": {"fixture": {"account": {"account_id": "chat-fixture", "account_user_role": "account-owner"}, "can_access_with_session": True}}})
        return self.response({"links": self.account_links})

    def post(self, url, **kwargs):
        self.posts.append(kwargs["json"])
        return self.response(self.link)

    def run_claim(self):
        return claim.activate(self.service, self.row, browser_factory=self.browser)

    def test_first_claim_and_recheck_active_link_do_not_submit_again(self):
        self.assertEqual(self.run_claim()["status"], "active")
        self.assertEqual(len(self.posts), 1)
        self.org_link = self.link
        self.assertEqual(self.run_claim()["status"], "active")
        self.assertEqual(len(self.posts), 1)

    def test_timeout_reuses_saved_operation_and_target(self):
        self.session.post.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.run_claim()
        pending = self.service._record(self.row)["credit_benefit"]
        self.assertEqual(pending["status"], "submitting")
        self.session.post.side_effect = self.post
        self.run_claim()
        self.assertEqual(self.posts[0]["operation_id"], pending["operation_id"])
        self.assertEqual(self.posts[0]["destination_account_id"], "org-fixture")

    def test_seven_day_gate_and_expired_subscription_do_not_submit(self):
        info = self.billing.return_value
        for change in ({"subscription_active": False}, {"latest_subscription": None},
                       {"latest_subscription": {"status": "paid", "paid_at": "2098-01-01T00:00:00Z"}}):
            self.billing.return_value = {**info, **change}
            with self.assertRaises(OpenAIAPIKeyError):
                self.run_claim()
        self.assertFalse(self.posts)
        self.browser.assert_not_called()

    def test_existing_other_organization_or_subscription_is_preserved(self):
        self.org_link = {**self.link, "source_account_id": "other"}
        with self.assertRaises(OpenAIAPIKeyError):self.run_claim()
        self.org_link = None
        self.account_links = [{**self.link, "destination_account_id": "other"}]
        with self.assertRaises(OpenAIAPIKeyError):self.run_claim()
        self.assertFalse(self.posts)

    def test_receipt_must_match_exact_source_and_destination(self):
        self.link["destination_account_id"] = "other"
        with self.assertRaises(OpenAIAPIKeyError):self.run_claim()
        self.assertEqual(self.service._record(self.row)["credit_benefit"]["status"], "submitting")

    def test_actual_grant_envelope_and_empty_or_spent_grants(self):
        grant = {"grant_amount": 50, "used_amount": 0, "expires_at": 4070908800}
        self.assertEqual(_credit_grants({"grants": {"data": [grant]}}), [grant])
        self.assertTrue(_credit_expiry({"grants": {"data": [grant]}}))
        self.assertEqual(_credit_expiry({"grants": {"data": [{**grant,"used_amount": 50}]}}), "")
        self.assertEqual(_credit_grants({"grants": {"data": []}}), [])

    def test_delayed_receipt_rechecks_balance_without_repeating_claim(self):
        self.service._update(self.identity, {"organization_id": "org-fixture", "credit_benefit": {
            "status": "active", "organization_id": "org-fixture", "source_account_id": "chat-fixture", "operation_id": "existing-op"}})
        pending = {"item": {"credit_benefit": {"status": "active", "received": False}}, "created": True, "api_key": "sk-new-fixture"}
        received = {"item": {"credit_benefit": {"status": "active", "received": True}}, "created": False, "api_key": ""}
        with patch.object(self.service, "_sync", side_effect=[pending, received]) as sync, \
             patch("services.openai_api_key_service.time.sleep"):
            result = self.service.claim_subscription_credits(self.row)
        self.billing.assert_not_called()
        self.assertTrue(result["item"]["credit_benefit"]["received"])
        self.assertEqual(result["api_key"], "sk-new-fixture")
        self.assertTrue(result["created"])
        self.assertEqual([c.kwargs["create_key"] for c in sync.call_args_list], [True, False])
        self.assertFalse(self.posts)

    def test_unrelated_or_existing_grants_are_not_claim_receipts(self):
        from services.openai_api_key_service import _benefit_received
        benefit = {"amount_usd": "40.5", "expires_at": "2099-01-01T00:00:00Z", "prior_grant_ids": ["old"]}
        grant = {"id": "new", "grant_amount": 40.5, "expires_at": "2099-01-01T00:00:00Z"}
        def check(g):return _benefit_received(benefit, {"grants": {"data": [g]}})
        self.assertTrue(check(grant))
        for change in ({"id": "old"}, {"grant_amount": 100}, {"expires_at": "2098-01-01"}, {"is_scheduled": True}):
            self.assertFalse(check({**grant, **change}))
        self.assertIsNone(self.service.summary({})["credit_benefit"])

    def test_existing_benefit_matches_historical_and_fully_used_grants(self):
        from services.openai_api_key_service import _benefit_received
        self.org_link = self.link
        benefit = self.run_claim()
        self.assertEqual(benefit["receipt_source"], "existing_link")
        self.assertFalse(self.posts)
        self.browser.assert_not_called()
        self.assertNotIn("operation_id", benefit)
        grant = {"id": "old", "grant_amount": 80, "used_amount": 80, "expires_at": "2099-01-01T00:00:00Z"}
        self.assertTrue(_benefit_received(benefit, {"grants": {"data": [grant]}}))
        for change in ({"grant_amount": 101}, {"expires_at": "2098-01-01"}, {"is_scheduled": True}):
            self.assertFalse(_benefit_received(benefit, {"grants": {"data": [{**grant, **change}]}}))

    def test_history_recovery_never_submits_when_link_disappears(self):
        self.service._update(self.identity, {"organization_id": "org-fixture", "credit_benefit": {
            "status": "active", "organization_id": "org-fixture", "source_account_id": "chat-fixture"}})
        with self.assertRaises(OpenAIAPIKeyError):self.run_claim()
        self.billing.assert_not_called()
        self.assertFalse(self.posts)
        self.browser.assert_not_called()

    def test_invalidated_authorization_refreshes_once_before_claim(self):
        self.service._update(self.identity, {"platform_refresh_token": "refresh-fixture"})
        original = self.get
        seen = []
        def get(url, **kwargs):
            seen.append(kwargs["headers"]["Authorization"])
            return self.response({}, 401) if len(seen) == 1 else original(url, **kwargs)
        self.session.get.side_effect = get
        with patch.object(self.service, "_refresh_platform", return_value={"platform_access_token": "renewed-fixture"}) as renew:
            self.assertEqual(self.run_claim()["status"], "active")
            renew.assert_called_once()
        self.assertEqual(seen[0], "Bearer platform-fixture")
        self.assertEqual(seen[1], "Bearer renewed-fixture")
        self.assertEqual(len(self.posts), 1)

    def test_invalidated_claim_reuses_operation_id_and_does_not_loop(self):
        self.service._update(self.identity, {"platform_refresh_token": "refresh-fixture"})
        def post(url, **kwargs):
            self.posts.append(dict(kwargs["json"]))
            return self.response({}, 401)
        self.session.post.side_effect = post
        with patch.object(self.service, "_refresh_platform", return_value={"platform_access_token": "renewed-fixture"}) as renew:
            with self.assertRaises(OpenAIAPIKeyError):self.run_claim()
            renew.assert_called_once()
        self.assertEqual(len(self.posts), 2)
        self.assertEqual(self.posts[0], self.posts[1])
