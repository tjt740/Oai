from unittest import TestCase
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from api import accounts


class ClaimRouteTest(TestCase):
    def test_claim_requires_admin_and_resolves_saved_account(self):
        app = FastAPI()
        app.include_router(accounts.create_router())
        client = TestClient(app)
        path = "/api/accounts/subscription-credits/claim"
        self.assertEqual(client.post(path, json={"access_token": "fixture"}).status_code, 401)
        with patch.object(accounts, "require_admin", return_value={"id": "admin"}), \
             patch.object(accounts.account_service, "get_account", return_value={"email": "fixture@example.invalid"}) as get, \
             patch.object(accounts.openai_api_key_service, "claim_subscription_credits", return_value={"item": {"balance": 23}}) as claim:
            self.assertEqual(client.post(path, json={"access_token": "fixture"}).json()["item"]["balance"], 23)
            get.assert_called_once_with("fixture")
            claim.assert_called_once_with({"email": "fixture@example.invalid"})
