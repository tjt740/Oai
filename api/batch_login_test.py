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
