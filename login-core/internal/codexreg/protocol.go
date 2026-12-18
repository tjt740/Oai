package codexreg

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/url"
	"strings"
	"time"

	http "github.com/bogdanfinn/fhttp"
	tls_client "github.com/bogdanfinn/tls-client"
	"github.com/bogdanfinn/tls-client/profiles"
)

const (
	protocolTLSProfile   = "chrome_146"
	protocolChromeMajor  = "146"
	protocolStepTimeout  = 45 * time.Second
	protocolRedirectHops = 8
)

type protocolClient struct {
	cli       tls_client.HttpClient
	ua        string
	acceptLng string
	languages string
	platform  string
	deviceID  string
	in        LoginInput
}

func newProtocolClient(in LoginInput, languages string) (*protocolClient, error) {
	jar := tls_client.NewCookieJar()
	prof, ok := profiles.MappedTLSClients[protocolTLSProfile]
	if !ok {
		prof = profiles.Chrome_133
	}
	opts := []tls_client.HttpClientOption{
		tls_client.WithTimeoutSeconds(int(protocolStepTimeout.Seconds())),
		tls_client.WithClientProfile(prof),
		tls_client.WithRandomTLSExtensionOrder(),
		tls_client.WithCookieJar(jar),
		tls_client.WithNotFollowRedirects(),
	}
	if p := strings.TrimSpace(in.Proxy); p != "" {
		opts = append(opts, tls_client.WithProxyUrl(normalizeProxy(p)))
	}
	cli, err := tls_client.NewHttpClient(tls_client.NewNoopLogger(), opts...)
	if err != nil {
		return nil, fmt.Errorf("创建 TLS 客户端失败: %w", err)
	}
	ua := "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/" + protocolChromeMajor + ".0.0.0 Safari/537.36"
	return &protocolClient{
		cli: cli, ua: ua, acceptLng: acceptLanguageHeader(languages),
		languages: languages, platform: "Windows", in: in,
	}, nil
}

func normalizeProxy(raw string) string {
	raw = strings.TrimSpace(raw)
	if raw == "" || strings.Contains(raw, "://") {
		return raw
	}
	parts := strings.Split(raw, ":")
	switch len(parts) {
	case 2:
		return "http://" + raw
	case 4:
		return "http://" + url.QueryEscape(parts[2]) + ":" + url.QueryEscape(parts[3]) + "@" + parts[0] + ":" + parts[1]
	default:
		return "http://" + raw
	}
}

func acceptLanguageHeader(languages string) string {
	parts := strings.Split(languages, ",")
	if len(parts) == 0 || strings.TrimSpace(parts[0]) == "" {
		return "en-US,en;q=0.9"
	}
	out := []string{strings.TrimSpace(parts[0])}
	q := 0.9
	for _, p := range parts[1:] {
		p = strings.TrimSpace(p)
		if p == "" {
			continue
		}
		out = append(out, fmt.Sprintf("%s;q=%.1f", p, q))
		if q > 0.5 {
			q -= 0.1
		}
	}
	return strings.Join(out, ",")
}

func (c *protocolClient) headers(req *http.Request, referer string, doc bool) {
	h := req.Header
	h.Set("user-agent", c.ua)
	h.Set("accept-language", c.acceptLng)
	h.Set("sec-ch-ua", fmt.Sprintf(`"Google Chrome";v="%s", "Chromium";v="%s", "Not_A Brand";v="24"`, protocolChromeMajor, protocolChromeMajor))
	h.Set("sec-ch-ua-mobile", "?0")
	h.Set("sec-ch-ua-platform", `"`+c.platform+`"`)
	if referer != "" {
		h.Set("referer", referer)
	}
	if doc {
		h.Set("accept", "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7")
		h.Set("upgrade-insecure-requests", "1")
		h.Set("sec-fetch-site", "cross-site")
		h.Set("sec-fetch-mode", "navigate")
		h.Set("sec-fetch-dest", "document")
	} else {
		h.Set("accept", "application/json")
		h.Set("sec-fetch-site", "same-origin")
		h.Set("sec-fetch-mode", "cors")
		h.Set("sec-fetch-dest", "empty")
	}
	h[http.HeaderOrderKey] = []string{
		"accept", "accept-language", "content-type", "origin", "referer",
		"sec-ch-ua", "sec-ch-ua-mobile", "sec-ch-ua-platform",
		"sec-fetch-dest", "sec-fetch-mode", "sec-fetch-site", "upgrade-insecure-requests", "user-agent",
	}
}

type protoResp struct {
	Status   int
	Location string
	Body     []byte
	Header   http.Header
}

func (c *protocolClient) do(ctx context.Context, req *http.Request) (*protoResp, error) {
	req = req.WithContext(ctx)
	resp, err := c.cli.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(io.LimitReader(resp.Body, 4<<20))
	out := &protoResp{Status: resp.StatusCode, Location: resp.Header.Get("Location"), Body: body, Header: resp.Header}
	if resp.Header.Get("cf-mitigated") == "challenge" {
		return out, ErrProtocolChallenged
	}
	return out, nil
}

func (c *protocolClient) get(ctx context.Context, u, referer string, doc bool) (*protoResp, error) {
	req, err := http.NewRequest(http.MethodGet, u, nil)
	if err != nil {
		return nil, err
	}
	c.headers(req, referer, doc)
	return c.do(ctx, req)
}

func (c *protocolClient) postJSON(ctx context.Context, u, referer string, payload any) (*protoResp, error) {
	b, _ := json.Marshal(payload)
	req, err := http.NewRequest(http.MethodPost, u, strings.NewReader(string(b)))
	if err != nil {
		return nil, err
	}
	c.headers(req, referer, false)
	req.Header.Set("content-type", "application/json")
	pu, _ := url.Parse(u)
	req.Header.Set("origin", pu.Scheme+"://"+pu.Host)
	return c.do(ctx, req)
}

func (c *protocolClient) followRedirects(ctx context.Context, start, referer string) (string, *protoResp, error) {
	cur := start
	for i := 0; i < protocolRedirectHops; i++ {
		resp, err := c.get(ctx, cur, referer, true)
		if err != nil {
			return cur, resp, err
		}
		if resp.Status/100 != 3 || resp.Location == "" {
			return cur, resp, nil
		}
		base, _ := url.Parse(cur)
		next, err := base.Parse(resp.Location)
		if err != nil {
			return cur, resp, fmt.Errorf("解析跳转地址失败: %w", err)
		}
		referer = cur
		cur = next.String()
	}
	return cur, nil, fmt.Errorf("跳转次数过多（>%d）", protocolRedirectHops)
}

func parseAuthError(body []byte) (code, msg, redirect string) {
	var e struct {
		Error struct {
			Message     string `json:"message"`
			Code        string `json:"code"`
			RedirectURI string `json:"redirect_uri"`
		} `json:"error"`
	}
	if json.Unmarshal(body, &e) == nil && e.Error.Code != "" {
		return e.Error.Code, e.Error.Message, e.Error.RedirectURI
	}
	return "", strings.TrimSpace(string(body)), ""
}

func mapAuthError(code, msg string) error {
	switch code {
	case "account_deactivated":
		return ErrAccountTaken
	case "rate_limit_exceeded":
		return fmt.Errorf("%w: auth.openai.com 限流(rate_limit_exceeded)", ErrIPBlocked)
	}
	if code != "" {
		return fmt.Errorf("auth.openai.com 返回 %s: %s", code, msg)
	}
	return fmt.Errorf("auth.openai.com 返回异常: %s", truncateForLog(msg, 200))
}

func truncateForLog(s string, n int) string {
	s = strings.ReplaceAll(s, "\n", " ")
	if len(s) <= n {
		return s
	}
	return s[:n] + "..."
}

func cookieValue(c *protocolClient, site, name string) string {
	u, err := url.Parse(site)
	if err != nil {
		return ""
	}
	for _, ck := range c.cli.GetCookies(u) {
		if ck != nil && ck.Name == name && ck.Value != "" {
			return ck.Value
		}
	}
	return ""
}

func (c *protocolClient) validateOTP(ctx context.Context, referer, code string) (string, error) {
	r, err := c.postJSON(ctx, "https://auth.openai.com/api/accounts/email-otp/validate", referer, map[string]string{"code": code})
	if err != nil {
		return "", fmt.Errorf("提交验证码失败: %w", err)
	}
	if r.Status != 200 {
		ecode, msg, _ := parseAuthError(r.Body)
		if ecode == "wrong_email_otp_code" {
			return "", fmt.Errorf("%w: %s", ErrWrongEmailOTP, msg)
		}
		return "", mapAuthError(ecode, msg)
	}
	var v struct {
		ContinueURL string `json:"continue_url"`
	}
	if json.Unmarshal(r.Body, &v) != nil || v.ContinueURL == "" {
		return "", fmt.Errorf("验证码响应缺少 continue_url: %s", truncateForLog(string(r.Body), 200))
	}
	return v.ContinueURL, nil
}

func (c *protocolClient) webCookies() []WebCookie {
	seen := map[string]bool{}
	var out []WebCookie
	for _, site := range []string{"https://chatgpt.com/", "https://auth.openai.com/", "https://openai.com/"} {
		u, _ := url.Parse(site)
		for _, ck := range c.cli.GetCookies(u) {
			if ck == nil || ck.Name == "" {
				continue
			}
			domain := ck.Domain
			if domain == "" {
				domain = u.Host
			}
			if !isChatGPTCookieDomain(domain) {
				continue
			}
			key := domain + "|" + ck.Path + "|" + ck.Name
			if seen[key] {
				continue
			}
			seen[key] = true
			path := ck.Path
			if path == "" {
				path = "/"
			}
			wc := WebCookie{Name: ck.Name, Value: ck.Value, Domain: domain, Path: path,
				HTTPOnly: ck.HttpOnly, Secure: ck.Secure, SameSite: sameSiteString(ck.SameSite)}
			if !ck.Expires.IsZero() {
				wc.Expires = float64(ck.Expires.Unix())
			} else {
				wc.Session = true
			}
			out = append(out, wc)
		}
	}
	return out
}

func sameSiteString(s http.SameSite) string {
	switch s {
	case http.SameSiteLaxMode:
		return "Lax"
	case http.SameSiteStrictMode:
		return "Strict"
	case http.SameSiteNoneMode:
		return "None"
	}
	return ""
}
