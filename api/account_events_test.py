from __future__ import annotations

import tempfile
import unittest
import asyncio
from pathlib import Path
from threading import Timer
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.accounts as accounts_api
from services.account_events import AccountEvents
from services.account_service import AccountService


class AccountEventBrokerTest(unittest.TestCase):
    def test_wait_returns_new_revision(self) -> None:
        events = AccountEvents()
        self.assertEqual(events.wait_for_change(0, 0), 0)
        self.assertEqual(events.publish(), 1)
        self.assertEqual(events.wait_for_change(0, 0), 1)

    def test_delete_publishes_only_after_durable_change(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            storage = Mock()
            storage.file_path = Path(folder) / 'accounts.json'
            storage.load_accounts.return_value = [
                {'access_token': 'token-a', 'email': 'a@example.test'},
                {'access_token': 'token-b', 'email': 'b@example.test'},
            ]
            service = AccountService(storage)
            with patch('services.account_service.account_events.publish') as publish:
                result = service.delete_accounts(['token-b'], return_items=False)
                self.assertEqual(result['removed'], 1)
                storage.save_accounts.assert_called_once()
                publish.assert_called_once_with()

                service.delete_accounts(['missing'], return_items=False)
                self.assertEqual(publish.call_count, 1)


class AccountEventApiTest(unittest.TestCase):
    def setUp(self) -> None:
        app = FastAPI()
        app.include_router(accounts_api.create_router())
        self.client = TestClient(app)

    def test_events_require_admin(self) -> None:
        self.assertEqual(self.client.get('/api/accounts/events').status_code, 401)

    def test_delete_event_reaches_connected_client(self) -> None:
        async def verify() -> None:
            route = next(route for route in self.client.app.routes if getattr(route, 'path', '') == '/api/accounts/events')
            request = Mock()
            request.is_disconnected = AsyncMock(return_value=False)
            with patch.object(accounts_api, 'require_admin'):
                response = await route.endpoint(request, authorization='Bearer admin')
            self.assertTrue(response.media_type.startswith('text/event-stream'))
            self.assertEqual(response.headers['x-accel-buffering'], 'no')
            chunks = response.body_iterator.__aiter__()
            ready = await asyncio.wait_for(anext(chunks), 1)
            self.assertIn('event: ready', ready)
            timer = Timer(0.05, accounts_api.account_events.publish)
            timer.start()
            try:
                changed = await asyncio.wait_for(anext(chunks), 2)
                self.assertIn('event: accounts', changed)
            finally:
                timer.join()
                await chunks.aclose()

        asyncio.run(verify())


if __name__ == '__main__':
    unittest.main()
