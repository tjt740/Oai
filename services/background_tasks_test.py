import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from fastapi import HTTPException
from services.background_tasks import LoginTasks

class Body:
    def __init__(self, concurrency=2):
        self.accounts = [SimpleNamespace(email=f'a{i}@example.invalid', proxy='') for i in range(3)]
        self.concurrency, self.proxy = concurrency, ''
    def model_copy(self, deep=False, update=None):
        out = Body(self.concurrency)
        out.__dict__.update(self.__dict__)
        out.__dict__.update(update or {})
        return out

class LoginTasksTests(unittest.TestCase):
    def finish(self, tasks, key, owner='a'):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            task = tasks.get(key, owner)
            if task['status'] == 'completed': return task
            time.sleep(.01)
        self.fail('Task did not finish')

    def test_background_progress_limits_and_owner_isolation(self):
        tasks = LoginTasks()
        gate = threading.Event()
        entered = threading.Event()
        active = 0
        maximum = 0
        lock = threading.Lock()
        def runner(body):
            nonlocal active, maximum
            with lock:
                active += 1
                maximum = max(maximum, active)
                if active == 2: entered.set()
            gate.wait(2)
            with lock: active -= 1
            return {'results': [{'email': body.accounts[0].email, 'ok': True}]}
        first = tasks.start('a', Body(), runner)
        self.assertTrue(entered.wait(1))
        current = tasks.latest('a')
        self.assertEqual((current['running'],current['pending'],current['completed']), (2,1,0))
        self.assertIsNone(tasks.get(first['id'], 'b'))
        self.assertIsNone(tasks.latest('b'))
        self.assertEqual(tasks.start('a', Body(), runner)['id'], first['id'])
        current['items'][0]['email'] = 'modified'
        self.assertNotEqual(tasks.latest('a')['items'][0]['email'], 'modified')
        gate.set()
        done = self.finish(tasks, first['id'])
        self.assertEqual((done['success'], done['failed'], done['completed']), (3,0,3))
        self.assertEqual(maximum, 2)
        self.assertNotIn('owner', done)
        self.assertEqual([i['index'] for i in done['items']], [0,1,2])

    def test_failed_items_finish_and_expire(self):
        tasks = LoginTasks(ttl=60)
        def runner(body):
            if body.accounts[0].email.startswith('a0'):
                raise HTTPException(502, detail={'error': 'connection failed'})
            raise ValueError('private details')
        job = tasks.start('a', Body(), runner)
        done = self.finish(tasks, job['id'])
        self.assertEqual(done['failed'], 3)
        self.assertNotIn('private details', str(done))
        self.assertIsNotNone(done['finished_at'])
        with tasks.lock: tasks.tasks[job['id']]['finished_at'] = time.time() - 61
        self.assertIsNone(tasks.latest('a'))
        self.assertIsNone(tasks.get(job['id'], 'a'))
