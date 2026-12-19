import tempfile
import threading
import time
import unittest
from unittest.mock import PropertyMock
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from api import accounts, batch_login
from services import batch_import
from services.account_service import AccountService
from services.background_tasks import LoginTasks
from services.storage.json_storage import JSONStorageBackend
from services.config import config


class BatchImportTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        directory = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.storage = JSONStorageBackend(Path(directory) / 'accounts.json')
        self.service = AccountService(self.storage)
        self.tasks = LoginTasks()
        for module in (accounts, batch_import):
            self.stack.enter_context(patch.object(module, 'account_service', self.service))
        self.stack.enter_context(patch.object(batch_login, 'login_tasks', self.tasks))
        for module in (accounts, batch_login):
            self.stack.enter_context(patch.object(module, 'require_admin', return_value={'id':'admin-test','name':'Tester'}))
        self.metadata = self.stack.enter_context(patch.object(self.service, 'fetch_remote_info', return_value=None))
        self.credentials = self.stack.enter_context(patch.object(batch_import.openai_api_key_service, 'import_credentials'))
        self.auto_extract = self.stack.enter_context(patch.object(batch_import.openai_api_key_service, 'set_auto'))
        self.billing = self.stack.enter_context(patch.object(batch_import.recharge_automation, 'query_and_save', return_value={}))
        self.api_keys = self.stack.enter_context(patch.object(batch_import.openai_api_key_service, 'extract', return_value={}))
        app = FastAPI()
        app.include_router(batch_login.create_router())
        app.include_router(accounts.create_router())
        self.client = TestClient(app)

    def wait(self, task_id, predicate=lambda task: task['status'] == 'completed'):
        for _ in range(200):
            task=self.client.get('/api/batch-login/tasks/'+task_id).json()
            if predicate(task): return task
            time.sleep(.01)
        self.fail('Task did not reach expected state')

    def start(self, count=2):
        response=self.client.post('/api/batch-login/tasks',json={'accounts':[{'email':f'row{i}@example.test','password':'fixture'} for i in range(count)]})
        self.assertEqual(response.status_code,202)
        return response.json()['id']

    def test_each_result_is_saved_without_browser_import_and_survives_restart(self):
        gate=threading.Event()
        def run(body):
            email=body.accounts[0].email
            if email.startswith('row1'):
                gate.wait(3)
                return {'results':[{'ok':False,'error':'fixture error'}]}
            return {'results':[{'ok':True,'access_token':'fixture-token','plan':'plus'}]}
        with patch.object(batch_login,'_run_batch_login',side_effect=run):
            key=self.start()
            partial=self.wait(key,lambda task:task['completed']==1)
            self.assertEqual(partial['status'],'running')
            self.assertTrue(partial['items'][0]['result']['imported'])
            self.assertEqual(self.client.get('/api/accounts').json()['total'],1)
            gate.set()
            done=self.wait(key)
        self.assertTrue(all(i['result']['imported'] for i in done['items']))
        saved=self.client.get('/api/accounts').json()
        self.assertEqual(saved['total'],2)
        self.assertEqual({r['status_category'] for r in saved['items']},{'normal','abnormal'})
        reopened=AccountService(self.storage)
        self.assertEqual(len(reopened.list_accounts()),2)
        self.assertEqual(reopened.list_normal_tokens(),['fixture-token'])
        failed=next(r for r in reopened.list_accounts() if r.get('login_failed'))
        with patch.object(reopened,'refresh_access_token',side_effect=AssertionError('Network on a failed record')):
            self.assertEqual(reopened.fetch_remote_info(failed['access_token'])['profile_id'],failed['profile_id'])
        self.assertEqual(reopened.preview_auto_remove_accounts(remove_invalid=True, remove_rate_limited=False)['invalid'],0)
        self.assertEqual(self.credentials.call_count,1)
        self.assertEqual(self.billing.call_count,1)
        self.billing.assert_called_once_with('fixture-token')
        self.api_keys.assert_not_called()

    def test_failed_retry_keeps_good_account_and_success_promotes_same_identity(self):
        failed={'email':'UPPER@example.test','ok':False,'error':'fixture','attempted_at':1}
        first=self.service.save_login_result(failed,'Tester')
        self.assertEqual(first['type'],'未读取')
        good={**failed,'ok':True,'access_token':'working','plan':'plus','attempted_at':2}
        second=self.service.save_login_result(good)
        self.assertEqual(second['profile_id'],first['profile_id'])
        third=self.service.save_login_result({**failed,'attempted_at':3})
        self.assertEqual(third['access_token'],'working')
        self.assertEqual(third['status'],'正常')
        self.assertEqual(third['created_by_admin'],'Tester')
        self.assertEqual(len(self.service.list_accounts()),1)
        self.service.save_login_result({**good,'access_token':'stale','attempted_at':1})
        self.assertEqual(self.service.list_accounts()[0]['access_token'],'working')

    def test_storage_failure_is_retryable_without_logging_in_again(self):
        with patch.object(batch_login,'_run_batch_login',return_value={'results':[{'ok':True,'access_token':'fixture-token'}]}) as run:
            with patch.object(self.storage,'save_accounts',side_effect=OSError('disk fixture')):
                key=self.start(1)
                failed=self.wait(key)
                self.assertEqual(failed['success'],1)
                self.assertFalse(failed['items'][0]['result']['imported'])
                self.assertEqual(self.service.list_accounts(),[])
            retry=self.client.post('/api/batch-login/tasks/'+key+'/import')
            self.assertTrue(retry.json()['items'][0]['result']['imported'])
            self.client.post('/api/batch-login/tasks/'+key+'/import')
            self.assertEqual(len(self.service.list_accounts()),1)
            run.assert_called_once()
        with patch.object(batch_login,'require_admin',return_value={'id':'other'}):
            self.assertEqual(self.client.post('/api/batch-login/tasks/'+key+'/import').status_code,404)

    def test_concurrent_saves_do_not_drop_records(self):
        with ThreadPoolExecutor(max_workers=8) as executor:
            list(executor.map(lambda i:self.service.save_login_result({'email':f'{i}@example.test','ok':False}),range(30)))
        self.assertEqual(len(AccountService(self.storage).list_accounts()),30)

    def test_profile_fetch_failure_does_not_undo_saved_account(self):
        with patch.object(self.service,'fetch_remote_info',side_effect=OSError('unavailable')):
            result={'email':'test@example.test','ok':True,'access_token':'fixture'}
            batch_import.persist_login_result(result,'Tester')
            self.assertTrue(result['imported'])
            self.assertIn('profile_error',result)
            self.assertEqual(len(AccountService(self.storage).list_accounts()),1)

    def test_import_retains_account_when_profile_reports_rate_limit(self):
        result={'email':'limited@example.test','ok':True,'access_token':'limited-fixture'}
        with patch.object(self.service,'fetch_remote_info',wraps=AccountService.fetch_remote_info.__get__(self.service)), \
             patch.object(self.service,'refresh_access_token',return_value='limited-fixture'), \
             patch('services.openai_backend_api.OpenAIBackendAPI') as backend, \
             patch.object(type(config),'auto_remove_rate_limited_accounts',new_callable=PropertyMock,return_value=True):
            backend.return_value.__enter__.return_value.get_user_info.return_value={'status':'限流','type':'plus'}
            batch_import.persist_login_result(result,'Tester')
        self.assertTrue(result['imported'])
        self.assertEqual(self.service.get_account('limited-fixture')['status'],'限流')

    def test_billing_failure_does_not_undo_successful_import(self):
        self.billing.side_effect = RuntimeError('billing unavailable')
        result = {'email': 'billing@example.test', 'ok': True, 'access_token': 'billing-token'}
        batch_import.persist_login_result(result, 'Tester')
        self.assertTrue(result['imported'])
        self.assertIn('billing unavailable', result['recharge_error'])
        saved = self.service.get_account('billing-token')
        self.assertIsNotNone(saved)
        self.assertNotIn('recharge_info', saved)

    def test_platform_login_enables_automatic_key_extraction(self):
        result = {
            'email': 'auto-key@example.test', 'ok': True, 'access_token': 'auto-key-token',
            'platform_access_token': 'platform-access', 'platform_refresh_token': 'platform-refresh',
        }
        batch_import.persist_login_result(result, 'Tester')
        self.credentials.assert_called_once_with(result, deferred=True)
        self.auto_extract.assert_not_called()
        self.api_keys.assert_not_called()
        self.billing.assert_called_once_with('auto-key-token')
        self.assertTrue(self.service.get_account('auto-key-token')['deferred_key'])

    def test_existing_account_keeps_original_policy_on_relogin(self):
        self.storage.save_accounts([{'email': 'old@example.test', 'access_token': 'previous'}])
        restored = AccountService(self.storage)
        with patch.object(batch_import, 'account_service', restored), patch.object(restored, 'fetch_remote_info'):
            result = {'email': 'old@example.test', 'ok': True, 'access_token': 'new', 'platform_access_token': 'p'}
            batch_import.persist_login_result(result)
        self.credentials.assert_called_once_with(result, deferred=False)
        self.assertFalse(restored.get_account('new').get('deferred_key'))
        self.api_keys.assert_not_called()

    def test_import_policy_survives_token_rotation_and_rejects_client_overrides(self):
        self.storage.save_accounts([{'email': 'old@example.test', 'access_token': 'previous'}])
        restored = AccountService(self.storage)
        restored.add_account_items([
            {'email':'old@example.test','access_token':'new','deferred_key':True},
            {'email':'fresh@example.test','access_token':'fresh','deferred_key':False},
        ])
        self.assertFalse(restored.get_account('new')['deferred_key'])
        self.assertTrue(AccountService(self.storage).get_account('fresh')['deferred_key'])
