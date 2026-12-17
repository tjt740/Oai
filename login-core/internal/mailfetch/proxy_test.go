package mailfetch

import (
	"net/http"
	"net/url"
	"testing"
)

func TestMailProxyTransportDirect(t *testing.T) {
	transport, dial, err := mailProxyTransport("")
	if err != nil || transport == nil || dial == nil {
		t.Fatalf("direct configuration failed: %v", err)
	}
}

func TestMailProxyTransportSOCKS5(t *testing.T) {
	transport, dial, err := mailProxyTransport("socks5://127.0.0.1:1080")
	if err != nil {
		t.Fatal(err)
	}
	if transport.DialContext == nil || dial == nil {
		t.Fatal("SOCKS5 must configure both HTTP and IMAP dialing")
	}
	if transport.Proxy != nil {
		t.Fatal("SOCKS5 should use DialContext instead of HTTP proxy forwarding")
	}
}

func TestMailProxyTransportHTTP(t *testing.T) {
	transport, dial, err := mailProxyTransport("http://user:password@127.0.0.1:8080")
	if err != nil {
		t.Fatal(err)
	}
	if transport.Proxy == nil || dial == nil {
		t.Fatal("HTTP proxy must configure both HTTP and IMAP")
	}
	req := &http.Request{URL: &url.URL{Scheme: "https", Host: "login.microsoftonline.com"}}
	proxyURL, err := transport.Proxy(req)
	if err != nil || proxyURL == nil || proxyURL.Host != "127.0.0.1:8080" {
		t.Fatalf("unexpected HTTP proxy configuration: %v", err)
	}
}

func TestMailProxyTransportRejectsUnsupportedScheme(t *testing.T) {
	if _, _, err := mailProxyTransport("ftp://127.0.0.1:21"); err == nil {
		t.Fatal("unsupported proxy scheme should be rejected")
	}
}
