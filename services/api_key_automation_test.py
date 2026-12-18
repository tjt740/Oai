from __future__ import annotations

import unittest
from unittest.mock import patch

from services import api_key_automation


class ApiKeyAutomationTest(unittest.TestCase):
    def test_imported_account_uses_existing_platform_extractor(self) -> None:
        account = {"access_token": "account-token", "email": "person@example.test"}
        with patch.object(
            api_key_automation.account_service, "get_account", return_value=account
        ), patch.object(
            api_key_automation.openai_api_key_service, "extract", return_value={"created": True}
        ) as extract:
            result = api_key_automation.extract_and_save("account-token")

        self.assertEqual(result, {"created": True})
        extract.assert_called_once_with(account)

    def test_schedule_deduplicates_the_same_import_token(self) -> None:
        with patch.object(api_key_automation._executor, "submit") as submit:
            self.assertTrue(api_key_automation.schedule("same-token"))
            self.assertFalse(api_key_automation.schedule("same-token"))
        api_key_automation._pending.discard("same-token")
        submit.assert_called_once_with(api_key_automation._run_scheduled, "same-token")


if __name__ == "__main__":
    unittest.main()
