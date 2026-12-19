"""Read current balances in a bounded background job."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Event, Lock, Thread
from time import time
from uuid import uuid4

from fastapi import HTTPException


class BalanceRefresh:
    def __init__(self, workers=1):
        self.workers = workers
        self.lock = Lock()
        self.task = None
        self.owner = ''

    def latest(self, owner):
        with self.lock:
            if self.owner != owner or self.task is None:
                return None
            if self.task['done'] and time() - self.task['finished_at'] > 3600:
                self.task = None
                return None
            return deepcopy(self.task)

    def start(self, owner, accounts, refresh, summary, resolve):
        with self.lock:
            if self.task and not self.task['done']:
                if self.owner != owner:
                    raise HTTPException(409, detail={'error': '已有余额刷新任务运行中，请稍后再试'})
                return deepcopy(self.task)
            if not accounts:
                raise HTTPException(400, detail={'error': '没有可刷新的账号'})
            self.owner = owner
            task = {'id': uuid4().hex, 'total': len(accounts), 'processed': 0, 'success': 0, 'failed': 0,
                    'done': False, 'started_at': time(), 'finished_at': None, 'errors': []}
            self.task = task
            snapshot = deepcopy(task)
        Thread(target=self._run, args=(task, accounts, refresh, summary, resolve), daemon=True, name='balance-refresh').start()
        return snapshot

    def _run(self, task, accounts, refresh, summary, resolve):
        stopped = Event()

        def one(original):
            failure = ''
            if stopped.is_set():
                failure = 'OpenAI 请求限流，本批后续账号已停止查询'
            else:
                try:
                    account = resolve(original)
                    if account is None:
                        raise ValueError('账号已删除')
                    if not summary(account).get('has_platform_credentials'):
                        raise ValueError('缺少 Platform 授权，未能查询当前余额')
                    result = refresh(account)
                    if isinstance(result, dict) and result.get('warning'):
                        from services.openai_api_key_service import OpenAIAPIKeyError
                        raise OpenAIAPIKeyError(str(result['warning']))
                except Exception as exc:
                    from services.openai_api_key_service import OpenAIAPIKeyError, OpenAIRateLimitError
                    if isinstance(exc, OpenAIRateLimitError):
                        stopped.set()
                    failure = str(exc) if isinstance(exc, (ValueError, OpenAIAPIKeyError)) else '余额查询失败，请稍后重试'
            with self.lock:
                task['processed'] += 1
                task['failed' if failure else 'success'] += 1
                if failure and failure != 'OpenAI 请求限流，本批后续账号已停止查询':
                    task['errors'].append({'email': original.get('email') or original.get('user_id') or '未知账号', 'error': failure})
                    task['errors'] = task['errors'][-20:]
        try:
            with ThreadPoolExecutor(max_workers=self.workers) as pool:
                list(pool.map(one, accounts))
        finally:
            with self.lock:
                task['done'] = True
                task['finished_at'] = time()


balance_refresh = BalanceRefresh()
