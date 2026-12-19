from __future__ import annotations

import unittest
from unittest.mock import patch

from services import recharge_automation


class RechargeAutomationTest(unittest.TestCase):
    def test_query_refreshes_token_and_saves_real_billing_result(self) -> None:
        account = {"access_token": "new-token", "account_id": "account-id"}
        result = {
            "latest_subscription": {"paid_at": "2026-12-01T00:00:00Z", "status": "paid"},
            "latest_credit": None,
            "checked_at": "2026-12-18T00:00:00Z",
        }
        with patch.object(
            recharge_automation.account_service, "refresh_access_token", return_value="new-token"
        ), patch.object(
            recharge_automation.account_service, "get_account", return_value=account
        ), patch.object(
            recharge_automation.openai_billing_service, "query", return_value=result
        ) as query, patch.object(
            recharge_automation.account_service, "update_account", return_value=account
        ) as update:
            actual = recharge_automation.query_and_save("old-token")

        self.assertEqual(actual, result)
        query.assert_called_once_with(account)
        update.assert_called_once_with("new-token", {"recharge_info": result}, True, retain=True)

    def test_schedule_deduplicates_the_same_import_token(self) -> None:
        with patch.object(recharge_automation._executor, "submit") as submit:
            self.assertTrue(recharge_automation.schedule("same-token"))
            self.assertFalse(recharge_automation.schedule("same-token"))
        recharge_automation._pending.discard("same-token")
        submit.assert_called_once_with(recharge_automation._run_scheduled, "same-token")


if __name__ == "__main__":
    unittest.main()
