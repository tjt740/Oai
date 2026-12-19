import time
import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from api import batch_login
from services.background_tasks import LoginTasks

class RoutesTests(unittest.TestCase):
    def setUp(self):
        self.tasks = patch.object(batch_login, 'login_tasks', LoginTasks())
        self.tasks.start()
        self.addCleanup(self.tasks.stop)
        self.persist = patch.object(batch_login, 'persist_login_result')
        self.persist.start()
        self.addCleanup(self.persist.stop)
        app = FastAPI()
        app.include_router(batch_login.create_router())
        self.client = TestClient(app)

    def test_admin_required(self):
        self.assertEqual(self.client.get('/api/batch-login/tasks/latest').status_code, 401)
        self.assertEqual(self.client.get('/api/batch-login/tasks/unknown').status_code, 401)
        self.assertEqual(self.client.post('/api/batch-login/tasks', json={'accounts': []}).status_code, 401)
        with patch('api.support.require_identity', return_value={'role': 'user', 'id':'u'}):
            self.assertEqual(self.client.get('/api/batch-login/tasks/latest').status_code, 403)

    def test_create_restore_and_owner(self):
        with patch('api.batch_login.require_admin', return_value={'id': 'a', 'role':'admin'}):
            self.assertIsNone(self.client.get('/api/batch-login/tasks/latest').json()['task'])
            self.assertEqual(self.client.post('/api/batch-login/tasks', json={'accounts':[]}).status_code,400)
            with patch.object(batch_login, '_run_batch_login', return_value={'results':[{'ok':True,'duration_ms':1}]}) as run:
                response = self.client.post('/api/batch-login/tasks', json={'accounts':[{'email':'a@example.invalid','password':'test-only'}]})
                self.assertEqual(response.status_code,202)
                self.assertEqual(response.headers['cache-control'], 'no-store')
                key = response.json()['id']
                for _ in range(100):
                    data = self.client.get('/api/batch-login/tasks/'+key).json()
                    if data['status']=='completed':break
                    time.sleep(.01)
                self.assertEqual(data['success'],1)
                self.assertNotIn('test-only', str(data))
                self.assertEqual(self.client.get('/api/batch-login/tasks/latest').json()['task']['id'],key)
                run.assert_called_once()
        with patch('api.batch_login.require_admin', return_value={'id':'b','role':'admin'}):
            self.assertEqual(self.client.get('/api/batch-login/tasks/'+key).status_code,404)

    def test_batch_limit_is_500(self):
        accounts = [{'email': f'person-{index}@example.invalid', 'password': 'test-only'} for index in range(500)]
        with patch('api.batch_login.require_admin', return_value={'id': 'a', 'role': 'admin'}):
            with patch.object(batch_login.login_tasks, 'start', return_value={'id': 'batch-500'}) as start:
                response = self.client.post('/api/batch-login/tasks', json={'accounts': accounts})
                self.assertEqual(response.status_code, 202, response.text)
                self.assertEqual(len(start.call_args.args[1].accounts), 500)
            accounts.append({'email': 'person-500@example.invalid', 'password': 'test-only'})
            response = self.client.post('/api/batch-login/tasks', json={'accounts': accounts})
            self.assertEqual(response.status_code, 422)

    def test_hotmail_credentials_validation(self):
        with patch('api.batch_login.require_admin', return_value={'id': 'a', 'role': 'admin'}):
            base = {'email': 'person@example.invalid', 'client_id': 'client-id'}
            response = self.client.post('/api/batch-login/tasks', json={'accounts': [base]})
            self.assertEqual(response.status_code, 400)
            self.assertIn('必须同时提供', response.json()['detail']['error'])

            base = {'email': 'person@example.invalid', 'refresh_token': 'refresh-token'}
            response = self.client.post('/api/batch-login/tasks', json={'accounts': [base]})
            self.assertEqual(response.status_code, 400)

            complete = {
                'email': 'person@example.invalid',
                'client_id': 'client-id',
                'refresh_token': 'refresh-token',
            }
            with patch.object(batch_login, '_run_batch_login', return_value={'results': []}):
                response = self.client.post('/api/batch-login/tasks', json={'accounts': [complete]})
                self.assertEqual(response.status_code, 202, response.text)
                self.assertNotIn('refresh-token', str(response.json()))

    def test_original_input_scoped_and_failure_rows_keep_input_order(self):
        text = 'same@example.invalid----first-test-password\n\nsame@example.invalid----second-test-password'
        body = {
            'accounts': [
                {'email': 'same@example.invalid', 'password': 'first-test-password'},
                {'email': 'same@example.invalid', 'password': 'second-test-password'},
            ],
            'source_text': text,
            'proxy': 'socks5://test-user:test-pass@127.0.0.1:1080',
            'concurrency': 2,
        }
        def runner(request):
            return {'results': [{'ok': request.accounts[0].password == 'first-test-password', 'duration_ms': 1}]}
        with patch('api.batch_login.require_admin', return_value={'id': 'a', 'role': 'admin'}):
            with patch.object(batch_login, '_run_batch_login', side_effect=runner):
                response = self.client.post('/api/batch-login/tasks', json=body)
                self.assertEqual(response.status_code, 202)
                key = response.json()['id']
                for _ in range(100):
                    progress = self.client.get('/api/batch-login/tasks/' + key)
                    if progress.json()['status'] == 'completed': break
                    time.sleep(.01)
            self.assertTrue(progress.json()['has_input'])
            self.assertNotIn('password', progress.text)
            self.assertNotIn('source_text', progress.text)
            source = self.client.get('/api/batch-login/tasks/' + key + '/input')
            self.assertEqual(source.json()['text'], text)
            self.assertIn('no-store', source.headers['cache-control'])
            self.assertEqual(source.json()['proxy'], body['proxy'])
            failed = self.client.get('/api/batch-login/tasks/' + key + '/input?failed_only=true')
            self.assertEqual(failed.json()['count'], 1)
            self.assertEqual(failed.json()['text'], 'same@example.invalid----second-test-password')
            original = batch_login.login_tasks.tasks[key]['input']
            original['source_text'] = '[{"email":"same@example.invalid","password":"first-test-password"},{"email":"same@example.invalid","password":"second-test-password"}]'
            import json
            failed = self.client.get('/api/batch-login/tasks/' + key + '/input?failed_only=true')
            self.assertEqual(json.loads(failed.json()['text']), [{'email': 'same@example.invalid', 'password': 'second-test-password'}])
            original['source_text'] = ''
            normalized = self.client.get('/api/batch-login/tasks/' + key + '/input?failed_only=true').json()
            self.assertEqual(json.loads(normalized['text'])[0]['password'], 'second-test-password')
        with patch('api.batch_login.require_admin', return_value={'id': 'b', 'role': 'admin'}):
            self.assertEqual(self.client.get('/api/batch-login/tasks/' + key + '/input').status_code, 404)
        self.assertEqual(self.client.get('/api/batch-login/tasks/' + key + '/input').status_code, 401)
        with patch('api.batch_login.require_admin', return_value={'id': 'a', 'role': 'admin'}):
            batch_login.login_tasks.tasks[key].pop('input')
            self.assertFalse(self.client.get('/api/batch-login/tasks/' + key + '/input').json()['available'])
            batch_login.login_tasks.tasks[key]['finished_at'] = time.time() - 3601
            self.assertEqual(self.client.get('/api/batch-login/tasks/' + key + '/input').status_code, 404)


class LoginProxyAuditTests(unittest.TestCase):
    def test_record_effective_endpoint_without_copying_environment_credentials(self):
        with patch.dict('os.environ', {'OAI_LOGIN_PROXY': 'socks5h://fixture:private@default.test:1080'}), \
             patch.object(batch_login, '_ensure_login_service'), patch.object(batch_login.request, 'urlopen') as core:
            core.return_value.__enter__.return_value.read.return_value = (
                b'{"results":[{"email":"a@test.invalid","ok":true,"login_ip":"192.0.2.1"}]}'
            )
            for own, common, expected in (
                ('', '', 'default.test:1080'),
                ('', 'socks5://one.test:1234', 'one.test:1234'),
                ('socks5://two.test:3456', 'socks5://one.test:1234', 'two.test:3456'),
                ('http://local.test:3128', '', ''),
            ):
                body = batch_login.BatchLoginRequest(
                    accounts=[batch_login.BatchLoginAccount(email='a@test.invalid', password='fixture', proxy=own)],
                    proxy=common,
                )
                result = batch_login._run_batch_login(body)['results'][0]
                self.assertEqual(result['login_socks5'], expected)
                self.assertEqual(result['login_ip'], '192.0.2.1')
                self.assertNotIn('private', str(result))
                self.assertNotIn(b'private', core.call_args.args[0].data)
