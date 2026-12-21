package codexreg

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"strings"
	"time"

	http "github.com/bogdanfinn/fhttp"
	"github.com/google/uuid"
)

var (
	ErrInvalidCredentials = errors.New("邮箱或密码错误")
	ErrWrongEmailOTP      = errors.New("邮箱验证码错误")
	ErrInvalidTOTP        = errors.New("身份验证器验证码错误")
	ErrMissingTOTP        = errors.New("账号需要身份验证器验证码，但未提供 TOTP 密钥")
	ErrDeviceLimit        = errors.New("此设备的付费账户数量已达上限")
)

// LoginInput 是已有 ChatGPT 账号的协议登录参数。密码和 TOTP 密钥只用于本次登录，不写入日志。
type LoginInput struct {
	Email      string
	Password   string
	TOTPSecret string
	Proxy      string

	// FetchCode 在账号使用邮箱验证码登录时读取邮件。after 用于排除上一轮旧验证码。
	FetchCode func(ctx context.Context, after time.Time) (string, error)
	Log       func(format string, a ...any)
}

func (in LoginInput) logf(format string, a ...any) {
	if in.Log != nil {
		in.Log(format, a...)
	}
}

// Login 复用项目的 TLS 协议客户端登录已有账号，支持密码、邮箱 OTP 和 TOTP MFA。
func Login(ctx context.Context, in LoginInput) (*Result, error) {
	in.Email = strings.TrimSpace(in.Email)
	if in.Email == "" {
		return nil, fmt.Errorf("邮箱为空")
	}
	br, err := loginProtocol(ctx, in)
	if err != nil && in.FetchCode != nil && in.Password != "" && errors.Is(err, ErrInvalidCredentials) {
		// 密码状态可能已失效（例如服务端要求先改密）。重新建立官方 passwordless 会话，
		// 不在失败的 password state 上继续发送或校验 OTP。
		in.logf("⚠️ 密码入口未接受（可能需要改密），重新建立邮箱验证码登录会话")
		in.Password = ""
		br, err = loginProtocol(ctx, in)
	}
	if err != nil {
		return nil, err
	}
	res, claimsErr := buildChatGPTResult(br.AccessToken, in.Email)
	if claimsErr != nil {
		in.logf("⚠️ accessToken 元数据解析失败，仍按登录成功处理: %v", claimsErr)
	}
	res.UserAgent, res.EgressIP, res.Country = br.UserAgent, br.EgressIP, br.Country
	res.PlatformTokens, res.PlatformError = br.PlatformTokens, br.PlatformError
	res.Cookies = br.Cookies
	res.AuthJSON["user_agent"] = br.UserAgent
	res.AuthJSON["registered_ip"] = br.EgressIP
	res.AuthJSON["registered_country"] = br.Country
	res.AuthJSON["registered_timezone"] = br.Timezone
	res.AuthJSON["registered_locale"] = br.Locale
	res.AuthJSON["registered_languages"] = br.Languages
	res.AuthJSON["logged_in_at"] = time.Now().UTC().Format(time.RFC3339)
	res.AuthJSON["session_type"] = "chatgpt_web"
	res.AuthJSON["login_engine"] = "protocol"
	res.AuthJSON["cookies"] = br.Cookies
	if in.Proxy != "" {
		res.AuthJSON["proxy"] = in.Proxy
	}
	in.logf("✅ ChatGPT 协议登录完成")
	return res, nil
}

func loginProtocol(ctx context.Context, in LoginInput) (*protoResult, error) {
	in.logf("🚀 启动纯协议登录流程（TLS 指纹 %s）...", protocolTLSProfile)
	geo := lookupGeoIPViaRequest(in)
	locale, languages := "en-US", "en-US,en"
	if geo != nil {
		locale, languages = localeForCountry(geo.CountryCode)
	}
	c, err := newProtocolClient(in, languages)
	if err != nil {
		return nil, err
	}
	res := &protoResult{UserAgent: c.ua, Locale: locale, Languages: languages}
	if geo != nil {
		res.EgressIP, res.Country, res.Timezone = geo.Query, geo.CountryCode, geo.Timezone
	}

	const loginPage = "https://chatgpt.com/auth/login"
	r, err := c.get(ctx, loginPage, "", true)
	if err != nil {
		return nil, fmt.Errorf("打开 chatgpt.com 失败: %w", err)
	}
	if r.Status != 200 {
		return nil, fmt.Errorf("chatgpt.com 登录页 HTTP %d", r.Status)
	}
	deviceID := cookieValue(c, "https://chatgpt.com/", "oai-did")
	if deviceID == "" {
		deviceID = uuid.NewString()
	}
	c.deviceID = deviceID

	r, err = c.get(ctx, "https://chatgpt.com/api/auth/csrf", loginPage, false)
	if err != nil {
		return nil, fmt.Errorf("获取 csrf 失败: %w", err)
	}
	var csrf struct {
		CSRFToken string `json:"csrfToken"`
	}
	if json.Unmarshal(r.Body, &csrf) != nil || csrf.CSRFToken == "" {
		return nil, fmt.Errorf("csrf 响应异常 (HTTP %d): %s", r.Status, truncateForLog(string(r.Body), 200))
	}

	q := url.Values{}
	q.Set("prompt", "login")
	q.Set("ext-oai-did", deviceID)
	q.Set("auth_session_logging_id", uuid.NewString())
	q.Set("screen_hint", "login_or_signup")
	authQuery := q.Encode() + "&login_hint=" + url.QueryEscape(in.Email)
	form := url.Values{}
	form.Set("callbackUrl", "/")
	form.Set("csrfToken", csrf.CSRFToken)
	form.Set("json", "true")
	req, _ := http.NewRequest(http.MethodPost, "https://chatgpt.com/api/auth/signin/openai?"+authQuery, strings.NewReader(form.Encode()))
	c.headers(req, loginPage, false)
	req.Header.Set("accept", "*/*")
	req.Header.Set("content-type", "application/x-www-form-urlencoded")
	req.Header.Set("origin", "https://chatgpt.com")
	r, err = c.do(ctx, req)
	if err != nil {
		return nil, fmt.Errorf("signin/openai 失败: %w", err)
	}
	var signin struct {
		URL string `json:"url"`
	}
	if json.Unmarshal(r.Body, &signin) != nil || !strings.Contains(signin.URL, "auth.openai.com") {
		return nil, fmt.Errorf("signin/openai 响应异常 (HTTP %d): %s", r.Status, truncateForLog(string(r.Body), 200))
	}

	landing, _, err := c.followRedirects(ctx, signin.URL, "https://chatgpt.com/")
	if err != nil {
		return nil, fmt.Errorf("authorize 跳转失败: %w", err)
	}
	in.logf("🔗 登录状态页: %s", authStateName(landing))

	tryPassword := strings.TrimSpace(in.Password) != ""
	current := landing
	for step := 0; step < 12; step++ {
		switch {
		case strings.Contains(current, "/device-limit"):
			return nil, ErrDeviceLimit

		case strings.Contains(current, "/log-in-or-create-account"):
			in.logf("📧 提交登录邮箱")
			current, err = c.submitLoginEmail(ctx, current, in.Email)
			if err != nil {
				return nil, err
			}

		case strings.Contains(current, "/log-in/password"):
			in.logf("🔒 提交账号密码")
			current, err = c.submitLoginPassword(ctx, current, in.Password)
			if err != nil {
				return nil, err
			}
			tryPassword = false

		case strings.Contains(current, "/email-verification"):
			// 密码可用时，密码入口只是在同一会话内 GET /log-in/password，不重新发 OAuth 请求。
			if tryPassword {
				passwordURL := authPageWithPath(current, "/log-in/password")
				passwordLanding, _, passwordErr := c.followRedirects(ctx, passwordURL, current)
				tryPassword = false
				if passwordErr == nil && strings.Contains(passwordLanding, "/log-in/password") {
					current = passwordLanding
					continue
				}
				if passwordErr != nil {
					in.logf("⚠️ 密码入口不可用，改用邮箱验证码: %v", passwordErr)
				}
			}
			if in.FetchCode == nil {
				return nil, fmt.Errorf("账号需要邮箱验证码，但未配置收码方式")
			}
			current, err = verifyEmailOTP(ctx, in.FetchCode, func(ctx context.Context) error {
				return c.prepareLoginOTP(ctx, current)
			}, func(ctx context.Context, code string) (string, error) {
				return c.validateOTP(ctx, current, code)
			}, in.logf)
			if err != nil {
				return nil, err
			}
			in.logf("🔑 邮箱验证码通过")

		case strings.Contains(current, "/mfa-challenge/"):
			if strings.TrimSpace(in.TOTPSecret) == "" {
				return nil, ErrMissingTOTP
			}
			challengeID := mfaChallengeID(current)
			if challengeID == "" {
				return nil, fmt.Errorf("无法从 MFA 地址解析 challenge ID")
			}
			code, codeErr := totpAt(in.TOTPSecret, time.Now())
			if codeErr != nil {
				return nil, codeErr
			}
			in.logf("🔐 提交身份验证器动态码")
			current, err = c.submitLoginTOTP(ctx, current, challengeID, code)
			if err != nil {
				return nil, err
			}

		case isGoogleURL(current):
			in.logf("🔗 进入 Google 授权登录")
			current, err = c.loginWithGoogle(ctx, current)
			if err != nil {
				return nil, err
			}
			in.logf("🔗 Google 授权完成，返回 OpenAI 登录流程")

		case strings.Contains(current, "chatgpt.com/api/auth/callback/"):
			finalURL, _, callbackErr := c.followRedirects(ctx, current, "https://auth.openai.com/")
			if callbackErr != nil {
				return nil, fmt.Errorf("OAuth 回调失败: %w", callbackErr)
			}
			if strings.Contains(finalURL, "/device-limit") {
				return nil, ErrDeviceLimit
			}
			return c.finishLogin(ctx, res)

		case strings.Contains(current, "/error"):
			return nil, fmt.Errorf("登录落到错误页: %s", truncateForLog(current, 200))

		default:
			return nil, fmt.Errorf("未知登录状态: %s", truncateForLog(current, 200))
		}
	}
	return nil, fmt.Errorf("登录状态跳转次数过多")
}

const emailOTPMaxAttempts = 3

// verifyEmailOTP 每次校验失败都重新发送并重新读取邮件，绝不重复使用旧验证码。
func verifyEmailOTP(
	ctx context.Context,
	fetchCode func(context.Context, time.Time) (string, error),
	prepare func(context.Context) error,
	validate func(context.Context, string) (string, error),
	logf func(string, ...any),
) (string, error) {
	for attempt := 1; attempt <= emailOTPMaxAttempts; attempt++ {
		otpSentAt := time.Now()
		if err := prepare(ctx); err != nil {
			return "", err
		}
		code, err := fetchCode(ctx, otpSentAt)
		if err != nil {
			return "", fmt.Errorf("获取邮箱验证码失败: %w", err)
		}
		next, err := validate(ctx, strings.TrimSpace(code))
		if err == nil {
			return next, nil
		}
		if !errors.Is(err, ErrWrongEmailOTP) || attempt == emailOTPMaxAttempts {
			return "", err
		}
		if logf != nil {
			logf("⚠️ 邮箱验证码未通过，重新发送并获取新验证码（第 %d/%d 次）", attempt+1, emailOTPMaxAttempts)
		}
	}
	return "", ErrWrongEmailOTP
}

func (c *protocolClient) prepareLoginOTP(ctx context.Context, referer string) error {
	// 当前官方登录页进入 email-verification 后由前端调用 passwordless/send-otp。
	// 若服务端状态要求旧式重发，再回退到 email-otp/resend。
	r, err := c.postJSON(ctx, "https://auth.openai.com/api/accounts/passwordless/send-otp", referer, map[string]any{})
	if err == nil && r.Status == 200 {
		return nil
	}
	r, err = c.postJSON(ctx, "https://auth.openai.com/api/accounts/email-otp/resend", referer, map[string]any{})
	if err != nil {
		return fmt.Errorf("请求邮箱验证码失败: %w", err)
	}
	if r.Status != 200 {
		code, msg, _ := parseAuthError(r.Body)
		return fmt.Errorf("请求邮箱验证码失败: %w", mapAuthError(code, msg))
	}
	return nil
}

func (c *protocolClient) submitLoginEmail(ctx context.Context, referer, email string) (string, error) {
	r, err := c.postJSON(ctx, "https://auth.openai.com/api/accounts/authorize/continue", referer, map[string]any{
		"username":    map[string]string{"value": email, "kind": "email"},
		"screen_hint": "login_or_signup",
	})
	if err != nil {
		return "", fmt.Errorf("提交登录邮箱失败: %w", err)
	}
	if r.Status != 200 {
		code, msg, _ := parseAuthError(r.Body)
		return "", mapAuthError(code, msg)
	}
	next := authContinueURL(r.Body)
	if next == "" {
		var payload struct {
			URL string `json:"url"`
		}
		_ = json.Unmarshal(r.Body, &payload)
		next = payload.URL
	}
	if strings.TrimSpace(next) == "" {
		return "", fmt.Errorf("提交登录邮箱后缺少继续地址: %s", truncateForLog(string(r.Body), 200))
	}
	return normalizeAuthURL(referer, next), nil
}

func (c *protocolClient) submitLoginPassword(ctx context.Context, referer, password string) (string, error) {
	r, err := c.postJSON(ctx, "https://auth.openai.com/api/accounts/password/verify", referer, map[string]string{"password": password})
	if err != nil {
		return "", fmt.Errorf("密码验证请求失败: %w", err)
	}
	if r.Status != 200 {
		code, msg, _ := parseAuthError(r.Body)
		if r.Status == 400 || r.Status == 401 || r.Status == 403 {
			return "", fmt.Errorf("%w: %s", ErrInvalidCredentials, truncateForLog(msg, 200))
		}
		return "", mapAuthError(code, msg)
	}
	next := authContinueURL(r.Body)
	if next == "" {
		return "", fmt.Errorf("密码验证响应缺少 continue_url: %s", truncateForLog(string(r.Body), 200))
	}
	return normalizeAuthURL(referer, next), nil
}

func (c *protocolClient) submitLoginTOTP(ctx context.Context, referer, challengeID, code string) (string, error) {
	r, err := c.postJSON(ctx, "https://auth.openai.com/api/accounts/mfa/verify", referer, map[string]string{
		"code": code, "type": "totp", "id": challengeID,
	})
	if err != nil {
		return "", fmt.Errorf("MFA 验证请求失败: %w", err)
	}
	if r.Status != 200 {
		ecode, msg, _ := parseAuthError(r.Body)
		if r.Status == 400 || r.Status == 401 || r.Status == 403 {
			return "", fmt.Errorf("%w: %s", ErrInvalidTOTP, truncateForLog(msg, 200))
		}
		return "", mapAuthError(ecode, msg)
	}
	next := authContinueURL(r.Body)
	if next == "" {
		return "", fmt.Errorf("MFA 响应缺少 continue_url: %s", truncateForLog(string(r.Body), 200))
	}
	return normalizeAuthURL(referer, next), nil
}

func (c *protocolClient) finishLogin(ctx context.Context, res *protoResult) (*protoResult, error) {
	r, err := c.get(ctx, "https://chatgpt.com/api/auth/session", "https://chatgpt.com/", false)
	if err != nil {
		return nil, fmt.Errorf("读取 session 失败: %w", err)
	}
	var sess map[string]any
	if json.Unmarshal(r.Body, &sess) != nil {
		return nil, fmt.Errorf("解析 session JSON 失败: %s", truncateForLog(string(r.Body), 200))
	}
	token, _ := sess["accessToken"].(string)
	if token == "" {
		return nil, fmt.Errorf("未找到 accessToken，登录未完成")
	}
	res.AccessToken = token
	res.Cookies = c.webCookies()
	if len(res.Cookies) == 0 {
		return nil, fmt.Errorf("登录成功但没有捕获到会话 Cookie")
	}
	c.in.logf("🔑 accessToken 获取成功，已捕获 %d 个 Cookie", len(res.Cookies))
	platformTokens, platformErr := c.authorizePlatform(ctx)
	if platformErr != nil {
		res.PlatformError = platformErr.Error()
		c.in.logf("⚠️ ChatGPT 登录成功，但 Platform 授权失败: %v", platformErr)
	} else {
		res.PlatformTokens = platformTokens
		c.in.logf("✅ Platform 独立管理凭据获取成功")
	}
	return res, nil
}

func authContinueURL(body []byte) string {
	var v struct {
		ContinueURL string `json:"continue_url"`
		Page        struct {
			Type    string `json:"type"`
			Payload struct {
				URL string `json:"url"`
			} `json:"payload"`
		} `json:"page"`
	}
	if json.Unmarshal(body, &v) != nil {
		return ""
	}
	if v.ContinueURL != "" {
		return v.ContinueURL
	}
	if v.Page.Type == "external_url" {
		return v.Page.Payload.URL
	}
	return ""
}

func authPageWithPath(raw, path string) string {
	u, err := url.Parse(raw)
	if err != nil {
		return raw
	}
	u.Path = path
	u.RawPath = ""
	return u.String()
}

func normalizeAuthURL(base, next string) string {
	u, err := url.Parse(strings.TrimSpace(next))
	if err != nil {
		return next
	}
	if u.IsAbs() {
		return u.String()
	}
	b, err := url.Parse(base)
	if err != nil {
		return next
	}
	return b.ResolveReference(u).String()
}

func mfaChallengeID(raw string) string {
	u, err := url.Parse(raw)
	if err != nil {
		return ""
	}
	parts := strings.Split(strings.Trim(u.Path, "/"), "/")
	for i, part := range parts {
		if part == "mfa-challenge" && i+1 < len(parts) {
			return parts[i+1]
		}
	}
	return ""
}

func authStateName(raw string) string {
	u, err := url.Parse(raw)
	if err != nil {
		return "未知"
	}
	return u.Path
}
