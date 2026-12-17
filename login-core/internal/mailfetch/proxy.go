package mailfetch

import (
	"bufio"
	"context"
	"crypto/tls"
	"encoding/base64"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"time"

	xproxy "golang.org/x/net/proxy"
)

// mailProxyTransport configures Microsoft HTTP requests and Outlook IMAP to
// use the same proxy as the ChatGPT login. The proxy URL stays in memory only.
func mailProxyTransport(proxyText string) (*http.Transport, imapDialFunc, error) {
	transport := http.DefaultTransport.(*http.Transport).Clone()
	proxyText = strings.TrimSpace(proxyText)
	if proxyText == "" {
		return transport, dialOutlookIMAP, nil
	}
	if !strings.Contains(proxyText, "://") {
		proxyText = "http://" + proxyText
	}
	proxyURL, err := url.Parse(proxyText)
	if err != nil || proxyURL.Host == "" || proxyURL.User != nil && proxyURL.User.Username() == "" {
		return nil, nil, fmt.Errorf("代理地址无效")
	}

	switch strings.ToLower(proxyURL.Scheme) {
	case "http", "https":
		transport.Proxy = http.ProxyURL(proxyURL)
		return transport, func(ctx context.Context) (imapSession, error) {
			conn, err := dialHTTPConnect(ctx, proxyURL, outlookIMAPAddress)
			if err != nil {
				return nil, err
			}
			return newIMAPSession(ctx, conn)
		}, nil
	case "socks5", "socks5h":
		dialer, err := xproxy.FromURL(proxyURL, &net.Dialer{Timeout: 15 * time.Second, KeepAlive: 30 * time.Second})
		if err != nil {
			return nil, nil, fmt.Errorf("SOCKS5 代理配置无效")
		}
		dialContext := func(ctx context.Context, network, address string) (net.Conn, error) {
			if contextDialer, ok := dialer.(xproxy.ContextDialer); ok {
				return contextDialer.DialContext(ctx, network, address)
			}
			return dialer.Dial(network, address)
		}
		transport.Proxy = nil
		transport.DialContext = dialContext
		return transport, func(ctx context.Context) (imapSession, error) {
			rawConn, err := dialContext(ctx, "tcp", outlookIMAPAddress)
			if err != nil {
				return nil, err
			}
			return newIMAPSession(ctx, rawConn)
		}, nil
	default:
		return nil, nil, fmt.Errorf("代理仅支持 HTTP、HTTPS、SOCKS5 或 SOCKS5H")
	}
}

func dialHTTPConnect(ctx context.Context, proxyURL *url.URL, target string) (net.Conn, error) {
	dialer := &net.Dialer{Timeout: 15 * time.Second, KeepAlive: 30 * time.Second}
	rawConn, err := dialer.DialContext(ctx, "tcp", proxyURL.Host)
	if err != nil {
		return nil, err
	}
	conn := rawConn
	if strings.EqualFold(proxyURL.Scheme, "https") {
		hostname := proxyURL.Hostname()
		tlsConn := tls.Client(rawConn, &tls.Config{MinVersion: tls.VersionTLS12, ServerName: hostname})
		if err := tlsConn.HandshakeContext(ctx); err != nil {
			rawConn.Close()
			return nil, err
		}
		conn = tlsConn
	}
	if deadline, ok := ctx.Deadline(); ok {
		_ = conn.SetDeadline(deadline)
	} else {
		_ = conn.SetDeadline(time.Now().Add(20 * time.Second))
	}

	request := &http.Request{
		Method: http.MethodConnect,
		URL:    &url.URL{Opaque: target},
		Host:   target,
		Header: make(http.Header),
	}
	if proxyURL.User != nil {
		password, _ := proxyURL.User.Password()
		credentials := base64.StdEncoding.EncodeToString([]byte(proxyURL.User.Username() + ":" + password))
		request.Header.Set("Proxy-Authorization", "Basic "+credentials)
	}
	if err := request.Write(conn); err != nil {
		conn.Close()
		return nil, fmt.Errorf("代理 CONNECT 请求失败")
	}
	reader := bufio.NewReader(conn)
	response, err := http.ReadResponse(reader, request)
	if err != nil {
		conn.Close()
		return nil, fmt.Errorf("代理 CONNECT 响应无效")
	}
	if response.StatusCode != http.StatusOK {
		_, _ = io.Copy(io.Discard, io.LimitReader(response.Body, 4096))
		response.Body.Close()
		conn.Close()
		return nil, fmt.Errorf("代理 CONNECT 返回 HTTP %d", response.StatusCode)
	}
	_ = conn.SetDeadline(time.Time{})
	return &bufferedConn{Conn: conn, reader: reader}, nil
}

type bufferedConn struct {
	net.Conn
	reader *bufio.Reader
}

func (c *bufferedConn) Read(p []byte) (int, error) {
	return c.reader.Read(p)
}

func newIMAPSession(ctx context.Context, rawConn net.Conn) (imapSession, error) {
	tlsConn := tls.Client(rawConn, &tls.Config{MinVersion: tls.VersionTLS12, ServerName: "outlook.office365.com"})
	if err := tlsConn.HandshakeContext(ctx); err != nil {
		rawConn.Close()
		return nil, err
	}
	deadline := time.Now().Add(20 * time.Second)
	if contextDeadline, ok := ctx.Deadline(); ok && contextDeadline.Before(deadline) {
		deadline = contextDeadline
	}
	if err := tlsConn.SetDeadline(deadline); err != nil {
		tlsConn.Close()
		return nil, err
	}
	return newIMAPClient(tlsConn)
}
