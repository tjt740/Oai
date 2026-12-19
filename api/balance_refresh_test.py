import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import accounts
from services.balance_refresh import BalanceRefresh
from services.openai_api_key_service import OpenAIAPIKeyService, OpenAIAPIKeyError, OpenAIRateLimitError, account_identity


class BalanceTests(unittest.TestCase):
    def wait_done(self, service, owner='test'):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            value = service.latest(owner)
            if value and value['done']:
                return value
            time.sleep(.005)
        self.fail('refresh did not finish')

    def test_all_1100_rows_and_failures(self):
        service = BalanceRefresh()
        rows = [{'email': f'account-{i}@example.invalid', 'access_token': 'private-test-token', 'n': i} for i in range(1100)]
        calls = []
        def refresh(row):
            calls.append(row['n'])
            if row['n'] % 100 == 0: raise OpenAIAPIKeyError('upstream unavailable')
        service.start('test', rows, refresh, lambda row: {'has_platform_credentials': True}, lambda row: row)
        done = self.wait_done(service)
        self.assertEqual((done['total'],done['processed'],done['success'],done['failed']), (1100,1100,1089,11))
        self.assertEqual(len(calls),1100)
        self.assertNotIn('private-test-token',str(done))
        self.assertIsNone(service.latest('other'))

    def test_all_96_failures_include_account_and_reason(self):
        service = BalanceRefresh()
        rows = [{'email': f'account-{i}@example.invalid', 'n': i} for i in range(107)]

        def refresh(row):
            if row['n'] >= 11:
                raise OpenAIAPIKeyError(f"余额读取失败 {row['n']}")

        service.start('test', rows, refresh, lambda row: {'has_platform_credentials': True}, lambda row: row)
        done = self.wait_done(service)
        self.assertEqual((done['processed'], done['success'], done['failed']), (107, 11, 96))
        self.assertEqual(len(done['errors']), done['failed'])
        self.assertCountEqual(done['errors'], [
            {'email': row['email'], 'error': f"余额读取失败 {row['n']}"} for row in rows[11:]
        ])

    def test_concurrency_dedup_and_missing_credentials(self):
        service = BalanceRefresh(workers=3)
        gate = threading.Event()
        started = threading.Event()
        count = 0
        mutex = threading.Lock()
        def refresh(row):
            nonlocal count
            with mutex:
                count += 1
                if count == 3: started.set()
            gate.wait(2)
        rows=[{'email':str(i)} for i in range(10)]
        first=service.start('test',rows,refresh,lambda row:{'has_platform_credentials':True},lambda row:row)
        self.assertTrue(started.wait(1))
        self.assertEqual(count,3)
        self.assertEqual(service.start('test',rows,refresh,None,None)['id'],first['id'])
        self.assertIsNone(service.latest('another'))
        gate.set()
        self.wait_done(service)
        refresh = Mock()
        service.start('test',rows,refresh,lambda row:{'has_platform_credentials':False},lambda row:row)
        self.assertEqual(self.wait_done(service)['failed'],10)
        refresh.assert_not_called()

    def test_rate_limit_stops_remaining_upstream_requests(self):
        service = BalanceRefresh()
        rows = [{'email': f'account-{i}@example.invalid'} for i in range(5)]
        refresh = Mock(side_effect=OpenAIRateLimitError('API 余额读取失败', 120))
        service.start('test', rows, refresh, lambda row: {'has_platform_credentials': True}, lambda row: row)
        done = self.wait_done(service)
        self.assertEqual(refresh.call_count, 1)
        self.assertEqual(done['processed'], 5)
        self.assertEqual(done['failed'], 5)
        self.assertEqual(len(done['errors']), done['failed'])
        self.assertEqual([item['email'] for item in done['errors']], [row['email'] for row in rows])
        self.assertIn('请求过于频繁', done['errors'][0]['error'])
        for item in done['errors'][1:]:
            self.assertIn('停止查询', item['error'])

    def test_retry_after_blocks_new_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = Mock()
            service = OpenAIAPIKeyService(Path(tmp), session_factory=lambda account: session)
            response = Mock(status_code=429, headers={'Retry-After': '120'}, text='limited')
            error = service._request_error(response, 'API 余额读取失败')
            self.assertIsInstance(error, OpenAIRateLimitError)
            self.assertEqual(error.retry_after, 120)
            self.assertGreater(service.rate_limit_remaining(), 0)
            with self.assertRaises(OpenAIRateLimitError):
                service.refresh({'email': 'limited@example.invalid'})
            session.get.assert_not_called()
            session.post.assert_not_called()

    def test_actual_request_zero_and_invalid_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = Mock()
            response = Mock(status_code=200)
            session.get.return_value=response
            service=OpenAIAPIKeyService(Path(tmp),session_factory=lambda account:session)
            account={'email':'test@example.invalid'}
            service._update(account_identity(account),{'balance':99.5,'last_checked_at':'previous'})
            with patch.object(service,'_onboard',return_value=({},'test-session','test-org','test-project')):
                for payload in ({}, {'total_available':True}, {'total_available':float('nan')}):
                    response.json.return_value=payload
                    with self.assertRaises(OpenAIAPIKeyError):service.refresh(account)
                    saved=service.summary_for_account(account)
                    self.assertEqual(saved['balance'],99.5)
                    self.assertEqual(saved['last_checked_at'],'previous')
                credit_response = Mock(status_code=200)
                credit_response.json.return_value={'total_available':0,'total_granted':100,'total_used':100}
                usage_response = Mock(status_code=200)
                usage_response.json.return_value={'total_usage':1250}
                session.get.side_effect=[credit_response,usage_response]
                value=service.refresh(account)['item']
                self.assertEqual(value['balance'],0)
                self.assertEqual(value['total_granted'],100)
                self.assertEqual(value['total_used'],12.5)
                self.assertNotEqual(value['last_checked_at'],'previous')
                self.assertEqual(value['last_error'],'')
                self.assertEqual(session.get.call_count,5)
                failed_usage=Mock(status_code=500,text='unavailable')
                session.get.side_effect=[credit_response,failed_usage]
                result=service.refresh(account)
                self.assertIsNone(result['item']['total_used'])
                self.assertIn('API 用量读取失败',result['warning'])
                self.assertEqual(result['item']['balance'],0)
                session.post.assert_not_called()


class BalanceRoutesTests(unittest.TestCase):
    def setUp(self):
        app=FastAPI()
        app.include_router(accounts.create_router())
        self.client=TestClient(app)

    def test_auth_and_full_scope(self):
        path='/api/accounts/balances/refresh'
        self.assertEqual(self.client.post(path).status_code,401)
        self.assertEqual(self.client.get('/api/accounts/balances/progress').status_code,401)
        with patch('api.support.require_identity',return_value={'role':'user'}):
            self.assertEqual(self.client.post(path).status_code,403)
        targets=[{'email':'a@example.invalid'},{'email':'b@example.invalid'}]
        with patch('api.accounts.require_admin',return_value={'id':'test'}), patch.object(accounts.account_service,'list_accounts',return_value=targets), patch.object(accounts.balance_refresh,'start',return_value={'id':'job','total':2}) as start:
            response=self.client.post(path,json={'page':1,'page_size':1,'keyword':'a'})
            self.assertEqual(response.status_code,202)
            self.assertEqual(start.call_args.args[1],targets)
            self.assertIn('no-store',response.headers['cache-control'])

    def test_missing_only_rechecks_snapshot_and_never_creates_keys(self):
        path = "/api/accounts/balances/refresh?missing_only=true"
        self.assertEqual(self.client.post(path).status_code, 401)
        rows = [{"user_id": str(i)} for i in range(4)]
        complete = {"balance": 0, "total_used": 0, "total_granted": 0}
        records = {
            "user:0": {**complete, "has_key": False},
            "user:1": {**complete, "total_used": None},
            "user:2": {"has_key": True, "balance": 0},
        }
        with (
            patch("api.accounts.require_admin", return_value={"id": "test"}),
            patch.object(accounts.account_service, "list_accounts", return_value=rows),
            patch.object(accounts.openai_api_key_service, "overview_records", return_value=records),
            patch.object(accounts.balance_refresh, "start", return_value={"id": "job", "total": 3}) as start,
        ):
            self.assertEqual(self.client.post(path).status_code, 202)
            self.assertEqual(start.call_args.args[1], rows[1:])
            self.assertEqual(start.call_args.args[2], accounts.openai_api_key_service.refresh)
            rows[:] = rows[:1]
            self.assertEqual(self.client.post(path).status_code, 409)
            start.assert_called_once()

    def test_single_row_queries_upstream_and_reports_failure(self):
        account={'email':'a@example.invalid'}
        with patch('api.accounts.require_admin'),patch.object(accounts.account_service,'get_account',return_value=account),patch.object(accounts.openai_api_key_service,'refresh',side_effect=OpenAIAPIKeyError('unavailable')) as query,patch.object(accounts.openai_api_key_service,'summary_for_account',return_value={'balance':7,'last_checked_at':'previous'}):
            response=self.client.post('/api/accounts/refresh-key',json={'access_token':'test'})
            query.assert_called_once_with(account)
            self.assertEqual(response.json()['openai_api_key']['balance'],7)
            self.assertEqual(response.json()['refresh_error'],'unavailable')

    def test_single_row_returns_partial_refresh_warning(self):
        account={'email':'a@example.invalid'}
        with patch('api.accounts.require_admin'),patch.object(accounts.account_service,'get_account',return_value=account),patch.object(accounts.openai_api_key_service,'refresh',return_value={'warning':'API 用量读取失败'}),patch.object(accounts.openai_api_key_service,'summary_for_account',return_value={'balance':7,'total_used':None}):
            response=self.client.post('/api/accounts/refresh-key',json={'access_token':'test'})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json()['refresh_error'],'API 用量读取失败')
            self.assertIsNone(response.json()['openai_api_key']['total_used'])
