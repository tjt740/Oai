import unittest
from datetime import datetime, timezone

from services.account_service import AccountService


class AccountServiceSessionImportTests(unittest.TestCase):
    def test_prepare_account_payload_keeps_camel_case_session_tokens(self) -> None:
        payload = AccountService._prepare_account_payload(
            {
                "type": "codex",
                "accessToken": "access-token",
                "refreshToken": "refresh-token",
                "idToken": "id-token",
                "sessionToken": "session-token",
                "expiresAt": "2026-07-12T00:00:00Z",
            }
        )

        self.assertEqual(
            payload,
            {
                "access_token": "access-token",
                "refresh_token": "refresh-token",
                "id_token": "id-token",
                "session_token": "session-token",
                "expired": "2026-07-12T00:00:00Z",
                "export_type": "codex",
                "source_type": "codex",
            },
        )

    def test_prepare_account_payload_prefers_existing_snake_case_tokens(self) -> None:
        payload = AccountService._prepare_account_payload(
            {
                "access_token": "access-token",
                "refresh_token": "stored-refresh-token",
                "refreshToken": "browser-refresh-token",
            }
        )

        self.assertEqual(payload["refresh_token"], "stored-refresh-token")
        self.assertNotIn("refreshToken", payload)

    def test_chatgpt_web_session_is_not_scheduled_for_platform_oauth_refresh(self) -> None:
        service = object.__new__(AccountService)
        due_at = service._refresh_token_keepalive_due_at(
            {"source_type": "chatgpt_web", "refresh_token": "browser-session-refresh"},
            datetime.now(timezone.utc),
        )

        self.assertIsNone(due_at)
