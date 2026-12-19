"""Run OpenAI's published browser SDK without modifying its verification flow."""
from contextlib import contextmanager
from socketserver import StreamRequestHandler, ThreadingTCPServer
from threading import Thread
from urllib.parse import urlsplit
import select
import socket


@contextmanager
def browser_proxy(proxy_url):
    if not proxy_url:
        yield None
        return
    from python_socks.sync import Proxy

    class Tunnel(StreamRequestHandler):
        def handle(self):
            self.connection.settimeout(35)
            remote = None
            try:
                method, target, _ = self.rfile.readline(8192).decode().split()
                while self.rfile.readline(8192) not in (b"\r\n", b""):
                    pass
                if method != "CONNECT":
                    self.wfile.write(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
                    return
                addr = urlsplit("//" + target)
                remote = Proxy.from_url(proxy_url.replace("socks5h://", "socks5://")).connect(
                    dest_host=addr.hostname, dest_port=addr.port or 443, timeout=30)
                self.wfile.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                self.connection.settimeout(None)
                remote.settimeout(None)
                while True:
                    ready, _, _ = select.select([self.connection, remote], [], [], 40)
                    if not ready:
                        break
                    for source in ready:
                        data = source.recv(65536)
                        if not data:
                            return
                        (remote if source is self.connection else self.connection).sendall(data)
            except Exception:
                return
            finally:
                if remote:
                    remote.close()

    class Server(ThreadingTCPServer):
        daemon_threads = True

    with Server(("127.0.0.1", 0), Tunnel) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield {"server": f"http://127.0.0.1:{server.server_address[1]}"}
        finally:
            server.shutdown()
            thread.join(timeout=2)


class CreditBrowser:
    """A short-lived browser for the two official benefit verification requests."""
    def __init__(self, proxy_url):
        self.proxy_url = proxy_url

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        from contextlib import ExitStack
        self.stack = ExitStack()
        try:
            proxy = self.stack.enter_context(browser_proxy(self.proxy_url))
            self.pw = self.stack.enter_context(sync_playwright())
            self.browser = self.pw.chromium.launch(headless=True, proxy=proxy)
            self.stack.callback(self.browser.close)
            self.page = self.browser.new_page()
            self.page.goto("https://platform.openai.com", wait_until="domcontentloaded", timeout=45000)
            self.page.add_script_tag(url="https://platform.openai.com/sentinel/2d1db0d5/sdk.js")
            self.page.wait_for_function("!!window.SentinelSDK", timeout=15000)
            return self
        except Exception:
            self.stack.close()
            raise

    def token(self):
        return self.page.evaluate("""async () => {
            return await Promise.race([
                window.SentinelSDK.token('chatgpt_api_credit_promo_eligibility'),
                new Promise((_, reject) => setTimeout(() => reject(new Error('Verification timeout')), 30000))
            ])
        }""")

    def __exit__(self, *args):
        self.stack.close()
