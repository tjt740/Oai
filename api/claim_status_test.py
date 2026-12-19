import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api import accounts
from services.account_directory import claim_state, directory_timestamp
from services.account_service import AccountService


class ClaimStatusTest(unittest.TestCase):
    path = "/api/accounts/claim-status"

    def setUp(self):
        self.now = directory_timestamp("2026-01-08T00:00:00Z")
        self.storage = Mock()
        self.storage.load_accounts.return_value = [
            {"profile_id": str(i), "access_token": f"fixture-{i}", "email": f"team{i}@example.test",
             "recharge_info": {"latest_credit": {"paid_at": date}}}
            for i, date in enumerate([None, "2026-01-01T00:00:00Z", "2026-01-01T08:00:01+08:00", "bad"])
        ]
        self.service = AccountService(self.storage)
        self.enterContext(patch.object(accounts, "account_service", self.service))
        self.enterContext(patch.object(accounts, "require_admin", return_value={"name": "operator"}))
        self.enterContext(patch.object(accounts.openai_api_key_service, "directory_summaries", return_value={}))
        self.events = self.enterContext(patch("services.account_service.account_events.publish"))
        app = FastAPI()
        app.include_router(accounts.create_router())
        self.client = TestClient(app)

    def query(self, **params):
        with patch.object(accounts, "time") as clock:
            clock.time.return_value = self.now
            return self.client.post("/api/accounts/search", json=params).json()

    def mark(self, ids, claimed=True):
        return self.client.post(self.path, json={"profile_ids": ids, "claimed": claimed})

    def test_eligibility_at_exact_deadline_and_latest_valid_bill(self):
        self.assertEqual([r["claim_status"] for r in self.query()["items"]],
                         ["unclaimed", "available", "unavailable", "unclaimed"])
        item = {"recharge_info": {"latest_credit": {"paid_at": "2025-12-30 00:00:00"},
                                  "latest_subscription": {"paid_at": "2026-01-01 00:00:00"}}}
        self.assertEqual(claim_state(item, self.now - .001), ("unavailable", self.now))
        self.assertEqual(claim_state(item, self.now), ("available", self.now))
        self.assertIsNone(self.query(claim_status="claimed")["claim_refresh_ms"])
        query = {"claim_status": "available", "emails": ["team2@example.test"]}
        result = self.query(**query)
        self.assertEqual(result["items"], [])
        self.assertEqual(result["claim_refresh_ms"], 1001)
        self.now += 1
        self.assertEqual(self.query(**query)["total"], 1)
        self.assertEqual(self.query(claim_status="unavailable")["total"], 0)

    def test_inactive_subscription_does_not_break_other_countdowns(self):
        self.service.update_account("fixture-0", {"deferred_key": True, "recharge_info": {
            "latest_subscription": {"paid_at": "2026-01-01T00:00:00Z", "status": "paid"},
            "subscription_active": False,
        }}, quiet=True)
        for result in (self.query(), self.query(claim_status="unavailable")):
            row = next(item for item in result["items"] if item["profile_id"] == "0")
            self.assertEqual(row["claim_status"], "unavailable")
            self.assertIsNone(row["claim_available_at"])
            self.assertEqual(result["claim_refresh_ms"], 1001)

    def test_batch_and_single_changes_are_persistent_idempotent_and_reversible(self):
        original = deepcopy(self.service.list_accounts())
        self.assertEqual(self.mark(["0", "1", "2", "2"]).json(), {"updated": 3})
        self.assertEqual(self.mark(["0", "1"]).json(), {"updated": 0})
        self.storage.save_accounts.assert_called_once()
        self.events.assert_called_once()
        self.storage.load_accounts.return_value = self.storage.save_accounts.call_args.args[0]
        rows = AccountService(self.storage).list_accounts()
        self.assertEqual([row.get("claimed_by") for row in rows], ["operator"] * 3 + [None])
        self.assertEqual(self.query(claim_status="claimed", page_size=1)["total"], 3)
        self.assertEqual(self.mark(["1"], False).json(), {"updated": 1})
        self.assertEqual(self.query(claim_status="available")["items"][0]["profile_id"], "1")
        self.assertEqual(self.mark(["0", "2"], False).json(), {"updated": 2})
        self.assertEqual(self.service.list_accounts(), original)

    def test_filter_intersects_search_and_export_before_paging(self):
        self.mark(["1"])
        args = {"claim_status": "claimed", "emails": ["team0@example.test", "team1@example.test"]}
        result = self.query(**args, page_size=1)
        self.assertEqual(result["batch"]["unmatched"], ["team0@example.test"])
        self.assertEqual(result["total"], 1)
        self.assertEqual(self.client.get("/api/accounts?claim_status=claimed").json()["total"], 1)
        export = self.client.post("/api/accounts/profile-export", json={**args, "scope": "filtered"})
        self.assertEqual([r["email"] for r in export.json()["items"]], ["team1@example.test"])
        self.assertEqual(self.client.get("/api/accounts?claim_status=invalid").status_code, 422)

    def test_stale_invalid_or_unauthorized_batch_never_partially_mutates(self):
        before = self.service.list_accounts()
        self.assertEqual(self.mark(["0", "gone"]).status_code, 409)
        self.assertEqual(self.mark([]).status_code, 422)
        self.assertEqual(self.mark(["1"], "true").status_code, 422)
        with patch.object(accounts, "require_admin", side_effect=HTTPException(403)):
            self.assertEqual(self.mark(["0"]).status_code, 403)
        self.storage.save_accounts.assert_not_called()
        self.storage.save_accounts.side_effect = OSError("test disk full")
        with self.assertRaises(OSError):
            self.service.set_claimed(["1", "0"], True, "operator")
        self.assertEqual(self.service.list_accounts(), before)
        self.events.assert_not_called()
