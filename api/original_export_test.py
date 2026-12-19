"""Round-trip tests for authorized account imports, with no network or live data."""
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import accounts, batch_login
from services import batch_import
from services.account_service import AccountService
from services.background_tasks import LoginTasks
from services.import_source import parse_originals
from services.storage.json_storage import JSONStorageBackend

EXPORT = "/api/accounts/original-export"
RESTORE = "/api/accounts/restore-originals"


class OriginalExportTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.storage = JSONStorageBackend(self.folder / "accounts.json")
        self.pool = AccountService(self.storage)
        self.enterContext(patch.object(accounts, "account_service", self.pool))
        self.enterContext(patch.object(batch_import, "account_service", self.pool))
        self.enterContext(patch.object(batch_login, "login_tasks", LoginTasks()))
        admin = {"id": "admin-test", "name": "Tester", "role": "admin"}
        self.enterContext(patch.object(accounts, "require_admin", return_value=admin))
        self.enterContext(patch.object(batch_login, "require_admin", return_value=admin))
        self.enterContext(patch.object(self.pool, "fetch_remote_info"))
        self.enterContext(patch.object(batch_import.openai_api_key_service, "import_credentials"))
        self.enterContext(patch.object(batch_import.recharge_automation, "query_and_save", return_value={}))
        self.enterContext(patch.object(batch_import.recharge_automation, "schedule"))
        app = FastAPI()
        app.include_router(batch_login.create_router())
        app.include_router(accounts.create_router())
        self.client = TestClient(app)

    def run_batch(self, source, emails):
        def fake_run(body):
            email = body.accounts[0].email
            if email.startswith("bad"):
                return {"results": [{"ok": False, "error": "test only"}]}
            return {"results": [{"ok": True, "access_token": "fixture-" + email}]}

        with patch.object(batch_login, "_run_batch_login", side_effect=fake_run):
            response = self.client.post("/api/batch-login/tasks", json={
                "accounts": [{"email": e, "password": "test"} for e in emails], "source_text": source})
            self.assertEqual(response.status_code, 202, response.text)
            for _ in range(200):
                task = self.client.get("/api/batch-login/tasks/" + response.json()["id"]).json()
                if task["status"] == "completed":
                    return task
                time.sleep(.01)
        self.fail("Batch did not finish")

    def export(self, **kwargs):
        response = self.client.post(EXPORT, json={"scope": "filtered", **kwargs})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    def test_full_text_survives_restart_and_selection_never_includes_other_accounts(self):
        first = "  A@test----test----opaque  字段----https://example.test/a@b  "
        second = "bad@test\ttest\tsecond-only\t "
        raw = "\r\n" + first + "\r\n \r\n" + second + "\r\n"
        task = self.run_batch(raw, ["A@test", "bad@test"])
        self.assertTrue(all(i["result"]["imported"] for i in task["items"]))
        records = self.client.get("/api/accounts").json()["items"]
        self.assertEqual(len(records), 2)
        for value in (str(records), str(task), self.storage.file_path.read_text(), str(self.pool.account_profiles())):
            self.assertNotIn("opaque", value)
            self.assertNotIn("second-only", value)
        self.assertNotIn("import_original", str(records))
        self.assertEqual((self.folder / "account_originals.key").stat().st_mode & 0o777, 0o600)
        reopened = AccountService(self.storage)
        with patch.object(accounts, "account_service", reopened):
            self.assertEqual(self.export(emails=["bad@test", "a@test"]), {"count": 2, "text": raw})
            self.assertEqual(self.export(status="abnormal"), {"count": 1, "text": second})
            chosen = task["items"][0]["result"]["saved_account_id"]
            self.assertEqual(self.export(scope="selected", profile_ids=[chosen]), {"count": 1, "text": first})
            self.assertEqual(self.client.post(EXPORT, json={
                "scope": "selected", "profile_ids": [chosen], "emails": ["bad@test"]}).status_code, 409)
            reopened.delete_accounts(["fixture-A@test"], return_items=False)
            self.assertEqual(self.export()["text"], second)
            self.assertNotIn("opaque", str(reopened.account_profiles()))

    def test_json_preserves_spelling_escapes_precision_and_unknown_fields(self):
        obj = r'{"email":"A@test","note":"x,\u0061[}","n":1.0000,"nested":[2,3]}'
        raw = ' [ \n ' + obj + ',\n { "email":"B@test", "note":"other" }  ]\n'
        self.run_batch(raw, ["A@test", "B@test"])
        self.assertEqual(self.export()["text"], raw)
        self.assertEqual(self.export(emails=["a@test"])["text"], "[" + obj + "]")

    def test_across_pages_keeps_source_order_and_excludes_unmatched_groups(self):
        rows = [{"access_token": f"test-{i}", "email": f"{i}@test", "group_id": "batch"} for i in range(512)]
        self.pool.add_account_items([*rows, {"access_token": "unrelated", "email": "other@test"}])
        ids = [r["profile_id"] for r in self.pool.list_accounts() if r.get("group_id") == "batch"]
        raw = "\n".join(f"{i}@test----extra----{i}" for i in reversed(range(512)))
        restore = self.client.post(RESTORE, json={"source_text": raw, "profile_ids": ids})
        self.assertEqual(restore.json(), {"saved": 512})
        self.assertEqual(self.export(group_id="batch"), {"count": 512, "text": raw})
        self.assertEqual(self.export(group_id="batch", scope="selected", profile_ids=[ids[0], ids[511]]),
                         {"count": 2, "text": "511@test----extra----511\n0@test----extra----0"})

    def test_repeat_import_only_changes_original_for_a_saved_replacement(self):
        original = "person@test----first----other"
        self.run_batch(original, ["person@test"])
        second = parse_originals("person@test----second")[0][1]
        retry = {"email": "person@test", "access_token": "another-token", "ok": True}
        batch_import.persist_login_result(retry, original=second, skip_existing=True)
        self.assertTrue(retry["skipped"])
        self.assertEqual(self.export()["text"], original)
        self.run_batch("PERSON@test----next----extra", ["PERSON@test"])
        self.assertEqual(self.export(), {"count": 1, "text": "PERSON@test----next----extra"})

    def test_storage_retry_restores_exact_task_row_and_old_failures_do_not_overwrite(self):
        source = "a@test|test|private-extra"
        with patch.object(self.storage, "save_accounts", side_effect=OSError("failure")):
            task = self.run_batch(source, ["a@test"])
        self.assertFalse(task["items"][0]["result"]["imported"])
        retry = self.client.post("/api/batch-login/tasks/" + task["id"] + "/import")
        self.assertTrue(retry.json()["items"][0]["result"]["imported"])
        self.assertNotIn("private-extra", retry.text)
        old = parse_originals("a@test----different")[0][1]
        self.pool.save_login_result({"email": "a@test", "ok": False}, original=old)
        self.pool.save_login_result({"email": "a@test", "ok": True, "access_token": "new",
                                     "attempted_at": 1}, original=old)
        self.pool._apply_refreshed_tokens("fixture-a@test", {"access_token": "rotated"}, "test")
        self.assertEqual(self.export()["text"], source)
        self.pool.save_login_result({"email": "a@test", "ok": True, "access_token": "later"}, original=old)
        self.assertEqual(self.export()["text"], old.text)

    def test_legacy_missing_is_all_or_nothing_and_restoration_is_scoped(self):
        saved = self.pool.save_login_result({"email": "old@test", "ok": False})
        self.run_batch("new@test:test", ["new@test"])
        expected = [{"id": saved["profile_id"], "email": "old@test"}]
        self.assertEqual(self.export(), {"missing": expected})
        body = {"profile_ids": [saved["profile_id"]], "source_text": " OLD@test----test----原文 "}
        for other in ("new@test----x", "old@test----x\nOLD@test----y", "old@test----x\nextra@test----y"):
            self.assertEqual(self.client.post(RESTORE, json={**body, "source_text": other}).status_code, 409)
            self.assertEqual(self.export(), {"missing": expected})
        with patch.object(self.storage, "save_accounts", side_effect=OSError("failure")):
            self.assertEqual(self.client.post(RESTORE, json=body).status_code, 500)
        self.assertEqual(self.export(), {"missing": expected})
        self.assertEqual(self.client.post(RESTORE, json=body).json(), {"saved": 1})
        self.assertEqual(self.client.post(RESTORE, json=body).status_code, 409)
        self.assertEqual(self.export()["text"], "new@test:test\n" + body["source_text"])

    def test_unreadable_key_never_generates_partial_export_or_replaces_key(self):
        self.run_batch("a@test,test\nb@test test", ["a@test", "b@test"])
        key = self.folder / "account_originals.key"
        key.unlink()
        self.assertEqual(self.client.post(EXPORT, json={"scope": "filtered"}).status_code, 409)
        other = self.run_batch("c@test:test", ["c@test"])
        self.assertFalse(other["items"][0]["result"]["imported"])
        self.assertFalse(key.exists())

    def test_manual_import_keeps_raw_session_and_token_but_ignores_forged_ciphertext(self):
        raw = '  { "accessToken": "first", "extra":[1.2300] } \n'
        response = self.client.post("/api/accounts", json={"refresh": False, "accounts": [
            {"access_token": "first", "original_text": raw, "import_original": "fake"},
            {"access_token": "second", "original_text": " second "},
        ]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("original_text", response.text)
        self.assertNotIn("import_original", response.text)
        self.assertEqual(self.export()["text"], raw + " second ")

    def test_auth_and_source_validation(self):
        from api.support import require_admin
        with patch.object(accounts, "require_admin", require_admin):
            for path, body in ((EXPORT, {"scope": "filtered"}),
                               (RESTORE, {"profile_ids": ["a"], "source_text": "example@test----x"})):
                self.assertEqual(self.client.post(path, json=body).status_code, 401)
                with patch("api.support.require_identity", return_value={"role": "user"}):
                    self.assertEqual(self.client.post(path, json=body).status_code, 403)
        for source in ("b@test----test", "a@test----test\nb@test----test", '[{"email":"a@test"}] private'):
            res = self.client.post("/api/batch-login/tasks", json={
                "accounts": [{"email": "a@test", "password": "test"}], "source_text": source})
            self.assertEqual(res.status_code, 400)
        self.assertFalse(self.pool.list_accounts())
