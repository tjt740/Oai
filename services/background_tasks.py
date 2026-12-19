"""Bounded in-memory jobs for the existing login adapter."""
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Lock, Thread
from time import time
from uuid import uuid4

from fastapi import HTTPException

from services.import_source import parse_originals


class LoginTasks:
    def __init__(self, ttl=3600):
        self.ttl = ttl
        self.lock = Lock()
        self.tasks = {}

    def _prune(self):
        cutoff = time() - self.ttl
        for key in list(self.tasks):
            task = self.tasks[key]
            if task['finished_at'] and task['finished_at'] < cutoff:
                del self.tasks[key]

    def _snapshot(self, task):
        result = deepcopy({k: v for k, v in task.items() if k not in ('owner', 'input')})
        result['has_input'] = isinstance(task.get('input'), dict)
        result['success'] = sum(item['state'] == 'success' for item in result['items'])
        result['failed'] = sum(item['state'] == 'failed' for item in result['items'])
        result['running'] = sum(item['state'] == 'running' for item in result['items'])
        result['pending'] = sum(item['state'] == 'pending' for item in result['items'])
        result['completed'] = result['success'] + result['failed']
        return result

    def latest(self, owner):
        with self.lock:
            self._prune()
            owned = [t for t in self.tasks.values() if t['owner'] == owner]
            return self._snapshot(max(owned, key=lambda t: t['created_at'])) if owned else None

    def get(self, task_id, owner):
        with self.lock:
            self._prune()
            task = self.tasks.get(task_id)
            return self._snapshot(task) if task and task['owner'] == owner else None

    def get_input(self, task_id, owner, failed_only=False):
        with self.lock:
            self._prune()
            task = self.tasks.get(task_id)
            if not task or task['owner'] != owner:
                return None
            original = task.get('input')
            if not isinstance(original, dict):
                return {'available': False, 'text': '', 'count': 0}
            indices = [item['index'] for item in task['items']
                       if not failed_only or item['state'] == 'failed']
            source = original.get('source_text') or ''
            selected = [original['accounts'][index] for index in indices]
            if not failed_only and source:
                text = source
            elif source.lstrip().startswith('['):
                try:
                    raw = json.loads(source)
                    if not isinstance(raw, list) or len(raw) != len(original['accounts']):
                        raise ValueError('source mismatch')
                    text = json.dumps([raw[index] for index in indices], ensure_ascii=False, indent=2)
                except (ValueError, TypeError):
                    text = json.dumps(selected, ensure_ascii=False, indent=2)
            else:
                lines = [line for line in source.splitlines() if line.strip()]
                text = ('\n'.join(lines[index] for index in indices) if len(lines) == len(original['accounts'])
                        else json.dumps(selected, ensure_ascii=False, indent=2))
            return {'available': True, 'text': text, 'count': len(indices),
                    'proxy': original.get('proxy', ''), 'concurrency': original.get('concurrency', 5)}

    def start(self, owner, body, runner, save_result=None):
        with self.lock:
            self._prune()
            active = [t for t in self.tasks.values() if t['status'] == 'running']
            for task in active:
                if task['owner'] == owner:
                    return self._snapshot(task)
            if len(active) >= 4:
                raise HTTPException(429, detail={'error': '当前任务较多，请稍后重试'})
            source = getattr(body, 'source_text', '')
            originals = [None] * len(body.accounts)
            if source:
                try:
                    rows = parse_originals(source)
                    if [email for email, _ in rows] != [a.email.strip().casefold() for a in body.accounts]:
                        raise ValueError('账号数量或顺序与原始资料不一致，请检查输入')
                    originals = [row for _, row in rows]
                except ValueError as exc:
                    raise HTTPException(400, detail={'error': str(exc)}) from exc
            completed = sorted((t for t in self.tasks.values() if t['finished_at']), key=lambda t: t['finished_at'])
            while len(self.tasks) >= 20 and completed:
                del self.tasks[completed.pop(0)['id']]
            task = {
                'id': uuid4().hex, 'owner': owner, 'status': 'running',
                'created_at': time(), 'finished_at': None, 'total': len(body.accounts),
                'input': {
                    'source_text': source,
                    'originals': originals,
                    'accounts': [a.model_dump() if hasattr(a, 'model_dump') else vars(a).copy() for a in body.accounts],
                    'proxy': body.proxy, 'concurrency': body.concurrency,
                },
                'items': [{'index': i, 'email': a.email.strip(), 'state': 'pending', 'result': None}
                          for i, a in enumerate(body.accounts)],
            }
            self.tasks[task['id']] = task
            initial = self._snapshot(task)
        Thread(target=self._run, args=(task, body, runner, save_result), daemon=True, name='login-task').start()
        return initial

    def _run(self, task, body, runner, save_result=None):
        def process(index):
            account = body.accounts[index]
            with self.lock:
                task['items'][index]['state'] = 'running'
            started = time()
            try:
                request_body = body.model_copy(deep=True, update={'accounts': [account], 'concurrency': 1})
                response = runner(request_body)
                result = dict(response['results'][0])
                result['email'] = account.email.strip()
                # Keep the original proxy only in the authenticated result, as before.
                result['proxy'] = account.proxy.strip() or body.proxy.strip()
            except Exception as error:
                message = '登录未完成，请稍后重试'
                if isinstance(error, HTTPException) and isinstance(error.detail, dict):
                    message = str(error.detail.get('error') or message)
                result = {'email': account.email.strip(), 'ok': False, 'error': message,
                          'duration_ms': int((time() - started) * 1000)}
            result['attempted_at'] = started
            if save_result:
                try:
                    save_result(result, task['input']['originals'][index])
                except Exception:
                    result.update(imported=False, import_error='账号保存失败，请重试保存')
            with self.lock:
                task['items'][index].update(state='success' if result.get('ok') else 'failed', result=result)
        try:
            with ThreadPoolExecutor(max_workers=min(body.concurrency, len(body.accounts))) as executor:
                list(executor.map(process, range(len(body.accounts))))
        finally:
            with self.lock:
                for item in task['items']:
                    if item['state'] in ('pending', 'running'):
                        item.update(state='failed', result={'email': item['email'], 'ok': False,
                                    'error': '任务已中断，请重试未完成项', 'duration_ms': 0})
                task['status'] = 'completed'
                task['finished_at'] = time()

    def retry_import(self, task_id, owner, save_result):
        with self.lock:
            task = self.tasks.get(task_id)
            if not task or task['owner'] != owner:
                return None
            if task['status'] != 'completed':
                raise HTTPException(409, detail={'error': '请等待当前批次完成'})
            pending = [(item['index'], deepcopy(item['result'])) for item in task['items']
                       if item['result'] and not item['result'].get('imported')]
        for index, result in pending:
            try:
                save_result(result, task['input']['originals'][index])
            except Exception:
                result.update(imported=False, import_error='账号保存失败，请重试保存')
            with self.lock:
                task['items'][index]['result'] = result
        return self.get(task_id, owner)
