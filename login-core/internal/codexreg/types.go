package codexreg

import (
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
)

var (
	ErrAccountTaken       = errors.New("账号不存在或已被删除/停用")
	ErrIPBlocked          = errors.New("出口 IP 被拦截或限流")
	ErrProtocolChallenged = fmt.Errorf("%w: 协议请求命中 Cloudflare challenge", ErrIPBlocked)
)

// Input 保留原协议实现使用的类型名。
type Input = LoginInput

// WebCookie 是可移植的网页会话 Cookie。
type WebCookie struct {
	Name     string  `json:"name"`
	Value    string  `json:"value"`
	Domain   string  `json:"domain"`
	Path     string  `json:"path"`
	Expires  float64 `json:"expires,omitempty"`
	HTTPOnly bool    `json:"httpOnly,omitempty"`
	Secure   bool    `json:"secure,omitempty"`
	Session  bool    `json:"session,omitempty"`
	SameSite string  `json:"sameSite,omitempty"`
}

// Result 是登录成功后的账号信息与会话。
type Result struct {
	AccessToken    string          `json:"-"`
	PlatformTokens *PlatformTokens `json:"-"`
	PlatformError  string          `json:"-"`
	Cookies        []WebCookie     `json:"cookies"`
	AuthJSON       map[string]any  `json:"-"`
	AccountID      string          `json:"account_id"`
	UserID         string          `json:"user_id"`
	PlanType       string          `json:"plan_type"`
	UserAgent      string          `json:"user_agent"`
	EgressIP       string          `json:"egress_ip"`
	Country        string          `json:"country"`
}

type protoResult struct {
	AccessToken    string
	PlatformTokens *PlatformTokens
	PlatformError  string
	Cookies        []WebCookie
	UserAgent      string
	Locale         string
	Languages      string
	EgressIP       string
	Country        string
	Timezone       string
}

func buildChatGPTResult(accessToken, fallbackEmail string) (*Result, error) {
	res := &Result{AccessToken: accessToken}
	res.AuthJSON = map[string]any{
		"auth_mode":    "chatgpt",
		"access_token": accessToken,
		"email":        fallbackEmail,
	}

	accountID, userID, email, planType, err := decodeJWTClaims(accessToken)
	if err != nil {
		return res, err
	}
	if email == "" {
		email = fallbackEmail
	}
	res.AccountID = accountID
	res.UserID = userID
	res.PlanType = planType
	res.AuthJSON["account_id"] = accountID
	res.AuthJSON["chatgpt_user_id"] = userID
	res.AuthJSON["email"] = email
	res.AuthJSON["plan_type"] = planType
	return res, nil
}

func decodeJWTClaims(token string) (accountID, userID, email, planType string, err error) {
	parts := strings.Split(token, ".")
	if len(parts) != 3 {
		return "", "", "", "", fmt.Errorf("invalid JWT format")
	}
	payload := parts[1]
	if rem := len(payload) % 4; rem != 0 {
		payload += strings.Repeat("=", 4-rem)
	}
	decoded, err := base64.URLEncoding.DecodeString(payload)
	if err != nil {
		return "", "", "", "", fmt.Errorf("base64 decode: %w", err)
	}
	var claims map[string]any
	if err = json.Unmarshal(decoded, &claims); err != nil {
		return "", "", "", "", fmt.Errorf("json unmarshal: %w", err)
	}
	auth, _ := claims["https://api.openai.com/auth"].(map[string]any)
	profile, _ := claims["https://api.openai.com/profile"].(map[string]any)
	accountID, _ = auth["chatgpt_account_id"].(string)
	userID, _ = auth["chatgpt_user_id"].(string)
	email, _ = profile["email"].(string)
	planType, _ = auth["chatgpt_plan_type"].(string)
	if planType == "" {
		planType = "free"
	}
	return
}

func isChatGPTCookieDomain(domain string) bool {
	d := strings.TrimPrefix(strings.ToLower(strings.TrimSpace(domain)), ".")
	return d == "chatgpt.com" || strings.HasSuffix(d, ".chatgpt.com") ||
		d == "openai.com" || strings.HasSuffix(d, ".openai.com")
}
