from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from services import openai_api_key_service as keys
from services.account_directory import claim_state, directory_timestamp
from services.openai_api_key_service import OpenAIAPIKeyService, OpenAIRateLimitError
from services.openai_billing_service import OpenAIBillingService


class SubscriptionTests(unittest.TestCase):
    def test_matches_workspace_and_verifies_expiry(self):
        session = Mock()
        paid = {"status": "paid", "amount": 10000, "currency": "USD", "created_at": "2026-01-01T00:00:00Z",
                "product": {"type": "subscription", "plan": "chatgptpromax"}}
        profile = {"account_id": "correct", "plan_type": "promax"}
        entitlement = {"subscription_plan": "chatgptpromax", "expires_at": "2099-02-01T00:00:00Z", "has_active_subscription": True}
        service = OpenAIBillingService(session_factory=lambda a: session)
        for active, pid, expires, plan, expected in [
            (True, "correct", entitlement["expires_at"], "chatgptpromax", True),
            (False, "correct", entitlement["expires_at"], "chatgptpromax", False),
            (True, "other", entitlement["expires_at"], "chatgptpromax", None),
            (True, "correct", "bad", "chatgptpromax", None),
            (True, "correct", "2000-01-01T00:00:00Z", "chatgptpromax", False),
            (True, "correct", entitlement["expires_at"], "different", None),
        ]:
            with self.subTest(active=active, pid=pid, expires=expires, plan=plan):
                first, second = Mock(status_code=200), Mock(status_code=200)
                first.json.return_value = {"transactions": [paid]}
                second.json.return_value = {"accounts": {
                    "default": {"account": {"account_id": "other"}, "entitlement": entitlement},
                    "selected": {"account": {**profile, "account_id": pid}, "entitlement": {
                        **entitlement, "expires_at": expires, "has_active_subscription": active, "subscription_plan": plan}},
                }}
                session.get.side_effect = [first, second]
                info = service.query({"access_token": "fixture", "account_id": "correct"})
                self.assertIs(info["subscription_active"], expected)
                self.assertEqual(info["latest_subscription"]["status"], "paid")
                if expected:
                    self.assertEqual(info["subscription_expires_at"], "2099-02-01T00:00:00+00:00")
                self.assertNotIn("fixture", str(info))


class AutomaticBalanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.service = OpenAIAPIKeyService(Path(self.tmp))
        self.info = {"latest_subscription": {"status": "paid", "paid_at": "2026-01-01T08:00:00+08:00"},
                     "latest_credit": {"paid_at": "2026-01-05T00:00:00Z"}, "subscription_active": True,
                     "subscription_expires_at": "2026-02-01T00:00:00Z"}
        self.row = {"email": "account@example.invalid", "deferred_key": True, "access_token": "a",
                    "recharge_info": self.info, "platform_access_token": "p"}
        self.service.import_credentials(self.row, deferred=True)
        self.accounts = self.enterContext(patch.object(keys, "account_service"))
        self.accounts.list_accounts.return_value = [self.row]
        self.accounts.get_account.return_value = self.row
        self.billing = self.enterContext(patch.object(keys.recharge_automation, "query_and_save", return_value=self.info))
        self.refresh = self.enterContext(patch.object(self.service, "refresh", return_value={"created": False}))
        self.extract = self.enterContext(patch.object(self.service, "claim_subscription_credits", return_value={"created": True}))
        self.now = directory_timestamp("2026-01-08T00:00:00Z")
        self.clock = self.enterContext(patch.object(keys.time, "time", return_value=self.now))

    def tick(self, delta=0):
        self.clock.return_value = self.now + delta
        return self.service.run_auto_once()

    def test_new_waits_for_subscription_to_exact_second_and_rechecks(self):
        self.assertEqual(self.tick(-.001)["checked"], 0)
        self.billing.assert_not_called()
        self.extract.assert_not_called()
        self.refresh.assert_not_called()
        self.assertEqual(claim_state(self.row, self.now), ("available", self.now))
        self.assertEqual(self.tick()["created"], 1)
        self.billing.assert_called_once_with("a")
        self.extract.assert_called_once_with(self.row)
        self.refresh.assert_not_called()

    def test_existing_accounts_only_query_after_original_countdown(self):
        self.row.pop("deferred_key")
        self.assertEqual(self.tick()["checked"], 0)
        self.assertEqual(self.tick(4*86400)["checked"], 1)
        self.service.set_auto(self.row, False)
        self.assertEqual(self.tick(4*86400)["checked"], 1)
        self.assertEqual(self.refresh.call_count, 2)
        self.extract.assert_not_called()
        self.billing.assert_not_called()
        self.row.pop("recharge_info")
        self.assertEqual(self.tick(4*86400)["checked"], 0)

    def test_pre_deadline_query_does_not_delay_first_due_check(self):
        self.service._update(keys.account_identity(self.row), {"api_key": "saved", "last_checked_at": self.now - 1})
        self.assertEqual(self.tick()["checked"], 1)
        self.extract.assert_called_once()
        self.refresh.assert_not_called()
        self.service._update(keys.account_identity(self.row), {"last_checked_at": self.now, "credit_benefit": {"received": True}})
        self.assertEqual(self.tick(1)["checked"], 0)

    def test_invalid_expired_or_unverified_billing_never_authorizes(self):
        for patch_info in ({"subscription_active": False}, {"subscription_active": None},
                           {"subscription_expires_at": "2026-01-08T00:00:00Z"},
                           {"latest_subscription": None}, {"latest_subscription": {"status": "void", "paid_at": "2026-01-01"}},
                           {"latest_subscription": {"status": "paid", "paid_at": "2026-01-02"}}):
            with self.subTest(patch_info=patch_info):
                self.service._update(keys.account_identity(self.row), {"auto_retry_at": None})
                self.billing.return_value = {**self.info, **patch_info}
                self.assertEqual(self.tick()["checked"], 0)
        self.extract.assert_not_called()
        self.refresh.assert_not_called()

    def test_existing_key_with_missing_benefit_still_claims_after_seven_days(self):
        self.service._update(keys.account_identity(self.row), {"api_key": "sk-existing", "last_checked_at": self.now})
        self.assertEqual(self.tick()["checked"], 1)
        self.extract.assert_called_once_with(self.row)

    def test_pending_receipt_waits_then_checks_without_rechecking_payment(self):
        self.service._update(keys.account_identity(self.row), {"api_key": "sk-existing", "credit_benefit": {
            "status": "active", "received": False, "checked_at": self.now}})
        self.assertEqual(self.tick(299)["checked"], 0)
        self.assertEqual(self.tick(300)["checked"], 1)
        self.billing.assert_not_called()
        self.extract.assert_called_once_with(self.row)

    def test_removed_or_disabled_while_checking_does_not_create(self):
        self.accounts.get_account.side_effect = [self.row, None]
        self.assertEqual(self.tick()["checked"], 0)
        self.accounts.get_account.side_effect = None
        self.service.set_auto(self.row, False)
        self.service.import_credentials(self.row, deferred=True)
        self.assertEqual(self.tick()["checked"], 0)
        self.extract.assert_not_called()

    def test_no_credentials_or_failed_login_no_calls(self):
        self.row["login_failed"] = True
        self.assertEqual(self.tick()["checked"], 0)
        self.row.pop("login_failed")
        self.service._update(keys.account_identity(self.row), {"platform_access_token": ""})
        self.assertEqual(self.tick()["checked"], 0)
        self.billing.assert_not_called()
        self.extract.assert_not_called()
        self.refresh.assert_not_called()

    def test_billing_failure_retries_later_after_restart(self):
        self.billing.side_effect = RuntimeError("bad response")
        self.assertEqual(self.tick()["errors"], 1)
        self.extract.assert_not_called()
        restarted = OpenAIAPIKeyService(Path(self.tmp))
        self.assertEqual(restarted.run_auto_once()["checked"], 0)
        self.billing.assert_called_once()
        self.billing.side_effect = None
        self.assertEqual(self.tick(3601)["created"], 1)

    def test_rate_limit_stops_the_batch(self):
        self.row.pop("deferred_key")
        self.accounts.list_accounts.return_value = [self.row, self.row]
        self.refresh.side_effect = OpenAIRateLimitError("余额读取失败", 120)
        self.assertEqual(self.tick(4*86400)["errors"], 1)
        self.refresh.assert_called_once()


class DeferredLoginIntegrationTest(unittest.TestCase):
    def test_login_restart_due_and_retry_after_partial_success(self):
        from services import batch_import, recharge_automation
        from services.account_service import AccountService
        from services.storage.json_storage import JSONStorageBackend

        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        storage = JSONStorageBackend(directory / "accounts.json")
        service = AccountService(storage)
        client = Mock()
        platform = OpenAIAPIKeyService(directory, session_factory=lambda _: client)
        result = {"email": "new@example.invalid", "ok": True, "access_token": "fixture",
                  "account_id": "chat", "platform_access_token": "platform"}
        billing = {"latest_subscription": {"status": "paid", "paid_at": "2026-01-01T00:00:00Z"},
                   "subscription_active": True, "subscription_expires_at": "2026-02-01T00:00:00Z"}
        for module in (keys, batch_import, recharge_automation):
            self.enterContext(patch.object(module, "account_service", service))
        self.enterContext(patch.object(service, "fetch_remote_info", return_value=None))
        self.enterContext(patch.object(batch_import, "openai_api_key_service", platform))
        query = self.enterContext(patch.object(recharge_automation.openai_billing_service, "query", return_value=billing))
        due = directory_timestamp("2026-01-08T00:00:00Z")
        clock = self.enterContext(patch.object(keys.time, "time", return_value=due-1))
        batch_import.persist_login_result(result)
        self.assertTrue(result["imported"])
        self.assertNotIn("api_key", result)
        self.assertTrue(platform.summary_for_account(result)["auto_extract"])
        self.assertEqual(platform.run_auto_once()["checked"], 0)
        query.assert_called_once()
        client.post.assert_not_called()
        client.get.assert_not_called()

        # Restart, then cross the exact deadline. Simulate a successful Key
        # creation followed by a temporary credit lookup failure.
        persisted = AccountService(storage)
        keys.account_service = recharge_automation.account_service = persisted
        platform = OpenAIAPIKeyService(directory, session_factory=lambda _: client)
        self.enterContext(patch.object(platform, "_onboard",
                                      side_effect=lambda s, a: (platform._record(a), "session", "org", "project")))
        self.enterContext(patch("services.subscription_credits.activate", return_value={"status":"active"}))
        clock.return_value = due
        client.post.return_value.status_code = 201
        client.post.return_value.json.return_value = {"sensitive_id": "sk-fixture-invalid"}
        bad, credit, usage = Mock(status_code=503, text="offline"), Mock(status_code=200), Mock(status_code=200)
        bad.json.return_value = {}
        credit.json.return_value = {"total_granted": 15, "total_available": 12}
        usage.json.return_value = {"total_usage": 300}
        client.get.side_effect = [bad, credit, usage]
        self.assertEqual(platform.run_auto_once()["created"], 1)
        self.assertEqual(query.call_count, 2)
        self.assertTrue(platform.summary_for_account(result)["has_key"])
        self.assertEqual(platform.run_auto_once()["created"], 0)
        client.post.assert_called_once()
        self.assertEqual(platform.summary_for_account(result)["balance"], 12)
        self.assertEqual(platform.summary_for_account(result)["total_used"], 3)
        self.assertEqual([c.args[0] for c in client.get.call_args_list],
                         [keys.PLATFORM_CREDITS_URL, keys.PLATFORM_CREDITS_URL, keys.PLATFORM_USAGE_URL])
