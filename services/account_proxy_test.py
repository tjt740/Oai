import os
from socketserver import StreamRequestHandler, TCPServer
from threading import Thread
from unittest import TestCase
from unittest.mock import patch

from curl_cffi.requests.exceptions import RequestException

from services import proxy_service
from services.openai_api_key_service import OpenAIAPIKeyService
from services.openai_billing_service import OpenAIBillingService


class SocksHandler(StreamRequestHandler):
    """A loopback-only SOCKS server. Reply locally without external DNS or forwarding."""

    def handle(self):
        self.connection.settimeout(3)
        read = self.rfile.read
        write = self.wfile.write

        def field():
            return read(read(1)[0])

        if read(1) != b'\x05' or 2 not in field():
            return
        write(b'\x05\x02')
        if read(1) != b'\x01' or field() != b'fixture' or field() != b'local@pass':
            self.server.rejections += 1
            write(b'\x01\x01')
            return
        write(b'\x01\x00')
        if read(4) != b'\x05\x01\x00\x03':
            return
        self.server.targets.append((field(), int.from_bytes(read(2), 'big')))
        write(b'\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x50')
        while self.rfile.readline(8192) not in (b'\r\n', b''):
            pass
        write(b'HTTP/1.1 200 OK\r\nContent-Length: 7\r\nConnection: close\r\n\r\nproxied')


class AccountProxyTest(TestCase):
    def setUp(self):
        self.store = proxy_service.ProxySettingsStore()
        self.enterContext(patch.object(self.store, '_get_runtime_settings', return_value={}))
        self.enterContext(patch.object(self.store._config, 'get_proxy_settings', return_value=''))
        self.enterContext(patch.dict(os.environ, {'OAI_LOGIN_PROXY': 'socks5://proxy.test:1080'}))

    def test_account_group_and_explicit_settings_win_over_default(self):
        profile = self.store.get_profile
        self.assertEqual(profile(account={}).proxy_url, 'socks5h://proxy.test:1080')
        self.assertFalse(profile().proxy_url)
        self.assertFalse(profile(account={'proxy': 'direct'}).proxy_url)
        self.assertFalse(profile(account={}, resource=True).proxy_url)
        self.assertEqual(profile(account={}, proxy='http://custom.test:80').proxy_source, 'explicit')
        with patch.object(self.store, '_account_group_proxy_reference', return_value='http://group.test:80'):
            self.assertEqual(profile(account={}).proxy_source, 'account_group')
            self.assertEqual(profile(account={'proxy': 'socks5://own.test:99'}).proxy_url, 'socks5h://own.test:99')
        with patch.object(self.store._config, 'get_proxy_settings', return_value='http://default.test:80'):
            self.assertEqual(profile(account={}).proxy_source, 'default')
        with patch.dict(os.environ, {'OAI_LOGIN_PROXY': ''}):
            self.assertEqual(profile(account={}).proxy_source, 'direct')

    def test_billing_and_key_sessions_use_authenticated_socks_with_remote_dns(self):
        server = self.enterContext(TCPServer(('127.0.0.1', 0), SocksHandler))
        server.targets, server.rejections = [], 0
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        url = f'socks5://fixture:local%40pass@127.0.0.1:{server.server_address[1]}'
        self.enterContext(patch.dict(os.environ, {'OAI_LOGIN_PROXY': url, 'NO_PROXY': '*', 'no_proxy': '*'}))
        target = 'http://balance.example.invalid:8080/'
        for service in (OpenAIBillingService, OpenAIAPIKeyService):
            with patch.object(proxy_service.proxy_settings, 'get_profile', self.store.get_profile):
                with service._new_session({'email': 'test@example.invalid'}) as session:
                    self.assertEqual(session.get(target, timeout=3).text, 'proxied')
                with service._new_session({'proxy': url.replace('local%40pass', 'wrong')}) as session:
                    with self.assertRaises(RequestException):
                        session.get(target, timeout=3)
        self.assertEqual(server.targets, [(b'balance.example.invalid', 8080)] * 2)
        self.assertEqual(server.rejections, 2)

    def test_health_probe_requires_valid_upstream_response(self):
        with patch.object(proxy_service, 'Session') as factory, patch.object(proxy_service, 'proxy_settings', self.store):
            response = factory.return_value.get.return_value
            response.json.return_value = {'csrfToken': 'fixture'}
            for status in (200, 302, 403, 407, 429, 503):
                response.status_code = status
                result = proxy_service.test_proxy()
                self.assertEqual(result['ok'], status == 200)
                self.assertEqual(result['proxy_source'], 'login_env')
                self.assertNotIn('proxy.test', str(result))
            response.status_code = 200
            response.json.side_effect = ValueError
            self.assertFalse(proxy_service.test_proxy()['ok'])
