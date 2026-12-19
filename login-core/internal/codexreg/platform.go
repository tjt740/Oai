package codexreg

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"net/url"
	"strings"
	"time"

	http "github.com/bogdanfinn/fhttp"
	"github.com/google/uuid"
)

const (
	platformOAuthClientID  = "app_2SKx67EdpoN0G6j64rFvigXD"
	platformOAuthAudience  = "https://api.openai.com/v1"
	platformOAuthRedirect  = "https://platform.openai.com/auth/callback"
	platformOAuthIssuer    = "https://auth.openai.com"
	platformOAuthAuth0Hint = "eyJuYW1lIjoiYXV0aDAtc3BhLWpzIiwidmVyc2lvbiI6IjEuMjEuMCJ9"
)

// PlatformTokens is the independent OpenAI Platform credential set. It is not
// interchangeable with the ChatGPT web access token returned by finishLogin.
type PlatformTokens struct {
	AccessToken  string `json:"access_token"`
	RefreshToken string `json:"refresh_token"`
	IDToken      string `json:"id_token"`
}

func randomURLToken(size int) (string, error) {
	buf := make([]byte, size)
	if _, err := rand.Read(buf); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(buf), nil
}

func platformCallbackHasCode(callback, state string) bool {
	parsed, err := url.Parse(callback)
	if err != nil {
		return false
	}
	query := parsed.Query()
	isCallback := parsed.Scheme == "https" && parsed.Host == "platform.openai.com" && strings.TrimSuffix(parsed.Path, "/") == "/auth/callback"
	return isCallback && strings.TrimSpace(query.Get("code")) != "" && query.Get("state") == state && query.Get("error") == ""
}

func (c *protocolClient) followPlatformRedirects(ctx context.Context, start, referer, state string) (string, *protoResp, error) {
	callback, response, err := c.followRedirects(ctx, start, referer)
	// The Platform callback itself can be behind a Cloudflare interstitial even
	// after auth.openai.com has already put the authorization code in its query.
	// The code is the OAuth result; do not discard it just because rendering the
	// callback page was challenged.
	if err != nil && platformCallbackHasCode(callback, state) {
		return callback, response, nil
	}
	return callback, response, err
}

func (c *protocolClient) authorizePlatform(ctx context.Context) (*PlatformTokens, error) {
	verifier, err := randomURLToken(48)
	if err != nil {
		return nil, fmt.Errorf("生成 Platform PKCE verifier 失败: %w", err)
	}
	challengeBytes := sha256.Sum256([]byte(verifier))
	challenge := base64.RawURLEncoding.EncodeToString(challengeBytes[:])
	state, err := randomURLToken(24)
	if err != nil {
		return nil, fmt.Errorf("生成 Platform state 失败: %w", err)
	}
	nonce, err := randomURLToken(24)
	if err != nil {
		return nil, fmt.Errorf("生成 Platform nonce 失败: %w", err)
	}

	q := url.Values{}
	q.Set("issuer", platformOAuthIssuer)
	q.Set("client_id", platformOAuthClientID)
	q.Set("audience", platformOAuthAudience)
	q.Set("redirect_uri", platformOAuthRedirect)
	deviceID := c.deviceID
	if deviceID == "" {
		deviceID = uuid.NewString()
	}
	q.Set("device_id", deviceID)
	q.Set("screen_hint", "login")
	q.Set("login_hint", c.in.Email)
	q.Set("scope", "openid profile email offline_access")
	q.Set("response_type", "code")
	q.Set("response_mode", "query")
	q.Set("state", state)
	q.Set("nonce", nonce)
	q.Set("code_challenge", challenge)
	q.Set("code_challenge_method", "S256")
	q.Set("auth0Client", platformOAuthAuth0Hint)
	authorizeURL := platformOAuthIssuer + "/api/accounts/authorize?" + q.Encode()

	callback, response, err := c.followPlatformRedirects(ctx, authorizeURL, "https://platform.openai.com/", state)
	if err != nil {
		return nil, fmt.Errorf("Platform 授权跳转失败: %w", err)
	}
	for step := 0; step < 8; step++ {
		var next string
		switch {
		case strings.Contains(callback, "/choose-an-account"):
			r, continueErr := c.postJSON(ctx, platformOAuthIssuer+"/api/accounts/authorize/continue", callback, map[string]any{
				"username":    map[string]string{"value": c.in.Email, "kind": "email"},
				"screen_hint": "login_or_signup",
			})
			if continueErr != nil {
				return nil, fmt.Errorf("Platform 选择登录账号失败: %w", continueErr)
			}
			next = authContinueURL(r.Body)
			if next == "" {
				var payload struct {
					URL string `json:"url"`
				}
				_ = json.Unmarshal(r.Body, &payload)
				next = payload.URL
			}
			if r.Status != 200 || strings.TrimSpace(next) == "" {
				return nil, fmt.Errorf("Platform 选择登录账号被拒绝 (HTTP %d): %s", r.Status, truncateForLog(string(r.Body), 200))
			}
		case strings.Contains(callback, "/log-in/password"):
			if strings.TrimSpace(c.in.Password) == "" {
				if c.in.FetchCode == nil {
					return nil, fmt.Errorf("Platform 授权需要账号密码或邮箱验证码，本次登录未提供可用验证方式")
				}
				// Continue the current authorization through its email verification page.
				// The server must accept that method before we request or submit a code.
				emailURL := authPageWithPath(callback, "/email-verification")
				landing, _, emailErr := c.followPlatformRedirects(ctx, emailURL, callback, state)
				if emailErr != nil {
					return nil, fmt.Errorf("Platform 邮箱验证入口不可用: %w", emailErr)
				}
				if !strings.Contains(landing, "/email-verification") && !platformCallbackHasCode(landing, state) {
					return nil, fmt.Errorf("Platform 未接受邮箱验证，请使用该账号支持的登录方式")
				}
				callback = landing
				continue
			}
			next, err = c.submitLoginPassword(ctx, callback, c.in.Password)
			if err != nil {
				return nil, fmt.Errorf("Platform 密码验证失败: %w", err)
			}
		case strings.Contains(callback, "/mfa-challenge/") || strings.Contains(callback, "/mfa-challenge"):
			challengeID := mfaChallengeID(callback)
			if strings.TrimSpace(c.in.TOTPSecret) == "" {
				return nil, fmt.Errorf("Platform 授权要求身份验证器动态码，但本次登录未提供 TOTP 密钥")
			}
			if challengeID == "" {
				return nil, fmt.Errorf("Platform 身份验证地址缺少 challenge ID: %s", truncateForLog(callback, 180))
			}
			code, codeErr := totpAt(c.in.TOTPSecret, time.Now())
			if codeErr != nil {
				return nil, codeErr
			}
			next, err = c.submitLoginTOTP(ctx, callback, challengeID, code)
			if err != nil {
				return nil, fmt.Errorf("Platform 身份验证失败: %w", err)
			}
		case strings.Contains(callback, "/email-verification"):
			if c.in.FetchCode == nil {
				return nil, fmt.Errorf("Platform 授权要求邮箱验证码，但未配置收码方式")
			}
			next, err = verifyEmailOTP(ctx, c.in.FetchCode, func(ctx context.Context) error {
				return c.prepareLoginOTP(ctx, callback)
			}, func(ctx context.Context, code string) (string, error) {
				return c.validateOTP(ctx, callback, code)
			}, c.in.logf)
			if err != nil {
				return nil, fmt.Errorf("Platform 邮箱验证码校验失败: %w", err)
			}
		default:
			step = 8
			continue
		}
		callback, response, err = c.followPlatformRedirects(ctx, normalizeAuthURL(callback, next), callback, state)
		if err != nil {
			return nil, fmt.Errorf("Platform 登录后的授权跳转失败: %w", err)
		}
	}
	parsed, err := url.Parse(callback)
	if err != nil {
		return nil, fmt.Errorf("解析 Platform 回调失败: %w", err)
	}
	query := parsed.Query()
	if authErr := strings.TrimSpace(query.Get("error")); authErr != "" {
		description := strings.TrimSpace(query.Get("error_description"))
		return nil, fmt.Errorf("Platform 授权被拒绝: %s %s", authErr, description)
	}
	code := strings.TrimSpace(query.Get("code"))
	if code == "" {
		status := 0
		if response != nil {
			status = response.Status
		}
		return nil, fmt.Errorf("Platform 回调缺少授权码 (HTTP %d, %s)", status, truncateForLog(callback, 180))
	}
	if returnedState := query.Get("state"); returnedState != state {
		return nil, fmt.Errorf("Platform OAuth state 不匹配")
	}
	return c.exchangePlatformCode(ctx, code, verifier)
}

func (c *protocolClient) exchangePlatformCode(ctx context.Context, code, verifier string) (*PlatformTokens, error) {
	body, _ := json.Marshal(map[string]string{
		"client_id":     platformOAuthClientID,
		"code_verifier": verifier,
		"grant_type":    "authorization_code",
		"code":          code,
		"redirect_uri":  platformOAuthRedirect,
	})
	req, err := http.NewRequest(http.MethodPost, platformOAuthIssuer+"/api/accounts/oauth/token", strings.NewReader(string(body)))
	if err != nil {
		return nil, err
	}
	c.headers(req, "https://platform.openai.com/", false)
	req.Header.Set("content-type", "application/json")
	req.Header.Set("accept", "*/*")
	req.Header.Set("origin", "https://platform.openai.com")
	req.Header.Set("auth0-client", platformOAuthAuth0Hint)
	req.Header.Set("sec-fetch-site", "same-site")
	r, err := c.do(ctx, req)
	if err != nil {
		return nil, fmt.Errorf("Platform 授权码换 Token 失败: %w", err)
	}
	var tokens PlatformTokens
	if err := json.Unmarshal(r.Body, &tokens); err != nil {
		return nil, fmt.Errorf("Platform Token 响应格式错误: %w", err)
	}
	if r.Status != 200 || strings.TrimSpace(tokens.AccessToken) == "" || strings.TrimSpace(tokens.RefreshToken) == "" {
		var payload struct {
			Error            string `json:"error"`
			ErrorDescription string `json:"error_description"`
		}
		_ = json.Unmarshal(r.Body, &payload)
		detail := strings.TrimSpace(payload.ErrorDescription + " " + payload.Error)
		if detail == "" {
			detail = truncateForLog(string(r.Body), 200)
		}
		return nil, fmt.Errorf("Platform Token 请求被拒绝 (HTTP %d): %s", r.Status, detail)
	}
	return &tokens, nil
}
