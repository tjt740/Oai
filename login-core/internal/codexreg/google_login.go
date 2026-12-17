package codexreg

import (
	"bytes"
	"context"
	"fmt"
	"net/url"
	"strings"

	http "github.com/bogdanfinn/fhttp"
	"golang.org/x/net/html"
)

type googleForm struct {
	Action string
	Fields url.Values
	Kind   string
	score  int
}

// loginWithGoogle handles the standard, non-interactive Google account/password
// forms used by OpenAI's OAuth login. Additional verification is reported to the
// caller instead of being bypassed.
func (c *protocolClient) loginWithGoogle(ctx context.Context, current string) (string, error) {
	var body []byte
	for step := 0; step < 6; step++ {
		u, err := url.Parse(current)
		if err != nil || !isGoogleLoginHost(u.Hostname()) {
			return current, nil
		}
		if err := googlePathError(u.Path); err != nil {
			return "", err
		}

		if body == nil {
			r, requestErr := c.get(ctx, current, current, true)
			if requestErr != nil {
				return "", fmt.Errorf("打开 Google 登录页失败: %w", requestErr)
			}
			if r.Status/100 == 3 && r.Location != "" {
				next := normalizeAuthURL(current, r.Location)
				final, _, followErr := c.followRedirects(ctx, next, current)
				if followErr != nil {
					return "", fmt.Errorf("Google 授权跳转失败: %w", followErr)
				}
				if !isGoogleURL(final) {
					return final, nil
				}
				current, body = final, nil
				continue
			}
			if r.Status != 200 {
				return "", fmt.Errorf("Google 登录页 HTTP %d", r.Status)
			}
			body = r.Body
		}
		if err := googlePageError(body); err != nil {
			return "", err
		}

		forms, err := parseGoogleForms(body, current)
		if err != nil {
			return "", err
		}
		form := selectGoogleForm(forms)
		if form == nil {
			return "", fmt.Errorf("Google 返回了无法自动处理的登录页面，可能需要额外验证")
		}

		fields := cloneValues(form.Fields)
		switch form.Kind {
		case "email":
			setGoogleCredential(fields, []string{"Email", "identifier", "email"}, c.in.Email)
			c.in.logf("📧 提交 Google 账号")
		case "password":
			if strings.TrimSpace(c.in.Password) == "" {
				return "", fmt.Errorf("Google 授权需要账号密码，请填写密码后重试")
			}
			setGoogleCredential(fields, []string{"Passwd", "password"}, c.in.Password)
			c.in.logf("🔒 提交 Google 密码")
		case "consent":
			c.in.logf("✅ 确认 Google 授权")
		default:
			return "", fmt.Errorf("Google 登录表单类型未知")
		}

		req, err := http.NewRequest(http.MethodPost, form.Action, strings.NewReader(fields.Encode()))
		if err != nil {
			return "", fmt.Errorf("创建 Google 登录请求失败: %w", err)
		}
		c.headers(req, current, true)
		req.Header.Set("content-type", "application/x-www-form-urlencoded")
		req.Header.Set("origin", "https://accounts.google.com")
		req.Header.Set("sec-fetch-site", "same-origin")
		r, err := c.do(ctx, req)
		if err != nil {
			return "", fmt.Errorf("提交 Google 登录失败: %w", err)
		}

		switch {
		case r.Status/100 == 3 && r.Location != "":
			next := normalizeAuthURL(form.Action, r.Location)
			final, _, followErr := c.followRedirects(ctx, next, form.Action)
			if followErr != nil {
				return "", fmt.Errorf("Google 授权回跳失败: %w", followErr)
			}
			if !isGoogleURL(final) {
				return final, nil
			}
			current, body = final, nil
		case r.Status == 200:
			// Google often returns the password form with HTTP 200 after the
			// identifier POST. Parse that response directly instead of GETting
			// the identifier URL again and losing the new form state.
			current, body = form.Action, r.Body
		default:
			return "", fmt.Errorf("Google 登录请求 HTTP %d", r.Status)
		}
	}
	return "", fmt.Errorf("Google 登录状态跳转次数过多")
}

func isGoogleURL(raw string) bool {
	u, err := url.Parse(raw)
	return err == nil && isGoogleLoginHost(u.Hostname())
}

func isGoogleLoginHost(host string) bool {
	host = strings.ToLower(strings.TrimSpace(host))
	return host == "accounts.google.com" || host == "accounts.google.cn"
}

func googlePathError(path string) error {
	path = strings.ToLower(path)
	if strings.Contains(path, "/signin/rejected") {
		return fmt.Errorf("Google 拒绝了本次登录：当前网络或登录方式被判定为不安全")
	}
	if strings.Contains(path, "/speedbump/") {
		return fmt.Errorf("Google 要求额外安全确认，纯协议登录无法完成")
	}
	if strings.Contains(path, "/challenge/") && !strings.Contains(path, "/challenge/pwd") {
		return fmt.Errorf("Google 要求验证码或二次验证，纯协议登录无法完成；请先在安全浏览器完成验证")
	}
	return nil
}

func googlePageError(body []byte) error {
	text := strings.ToLower(string(body))
	switch {
	case strings.Contains(text, "wrong password") || strings.Contains(text, "密码错误"):
		return fmt.Errorf("Google 密码错误")
	case strings.Contains(text, "couldn't find your google account") || strings.Contains(text, "找不到您的 google 账号"):
		return fmt.Errorf("Google 找不到该账号")
	case strings.Contains(text, "this browser or app may not be secure") || strings.Contains(text, "此浏览器或应用可能不安全"):
		return fmt.Errorf("Google 判定当前协议客户端不安全，拒绝了本次登录")
	case strings.Contains(text, "couldn't verify that this account belongs to you") || strings.Contains(text, "无法验证此账号是否属于您"):
		return fmt.Errorf("Google 无法确认账号归属，需要额外身份验证")
	case strings.Contains(text, "too many failed attempts") || strings.Contains(text, "失败次数过多"):
		return fmt.Errorf("Google 登录失败次数过多，请稍后重试")
	}
	return nil
}

func setGoogleCredential(fields url.Values, names []string, value string) {
	for _, name := range names {
		if _, exists := fields[name]; exists {
			fields.Set(name, value)
			return
		}
	}
	fields.Set(names[0], value)
}

func cloneValues(in url.Values) url.Values {
	out := make(url.Values, len(in))
	for key, values := range in {
		out[key] = append([]string(nil), values...)
	}
	return out
}

func parseGoogleForms(body []byte, pageURL string) ([]googleForm, error) {
	doc, err := html.Parse(bytes.NewReader(body))
	if err != nil {
		return nil, fmt.Errorf("解析 Google 登录页失败: %w", err)
	}
	base, err := url.Parse(pageURL)
	if err != nil {
		return nil, fmt.Errorf("解析 Google 页面地址失败: %w", err)
	}
	var forms []googleForm
	var walk func(*html.Node)
	walk = func(node *html.Node) {
		if node.Type == html.ElementNode && node.Data == "form" {
			if form, ok := parseGoogleForm(node, base); ok {
				forms = append(forms, form)
			}
			return
		}
		for child := node.FirstChild; child != nil; child = child.NextSibling {
			walk(child)
		}
	}
	walk(doc)
	if len(forms) == 0 {
		return nil, fmt.Errorf("Google 当前登录需要浏览器安全校验，暂时无法纯协议登录")
	}
	return forms, nil
}

func parseGoogleForm(node *html.Node, base *url.URL) (googleForm, bool) {
	action := strings.TrimSpace(htmlAttr(node, "action"))
	if action == "" {
		action = base.String()
	} else if ref, parseErr := url.Parse(action); parseErr == nil {
		action = base.ResolveReference(ref).String()
	}
	actionURL, err := url.Parse(action)
	if err != nil || !isGoogleLoginHost(actionURL.Hostname()) {
		return googleForm{}, false
	}
	form := googleForm{Action: actionURL.String(), Fields: url.Values{}}
	var walk func(*html.Node)
	walk = func(child *html.Node) {
		if child.Type == html.ElementNode && child.Data == "input" {
			name := htmlAttr(child, "name")
			inputType := strings.ToLower(htmlAttr(child, "type"))
			if name != "" && name != "hiddenPassword" && !hasHTMLAttr(child, "disabled") {
				value := htmlAttr(child, "value")
				form.Fields.Add(name, value)
				switch {
				case inputType == "password" || name == "Passwd" || name == "password":
					form.Kind, form.score = "password", form.score+100
				case name == "Email" || name == "identifier" || name == "email":
					if form.Kind == "" {
						form.Kind = "email"
					}
					form.score += 80
				case name == "submit_approve_access" || name == "confirm":
					if form.Kind == "" {
						form.Kind = "consent"
					}
					form.score += 40
				case inputType == "hidden":
					form.score++
				}
			}
		}
		for grandchild := child.FirstChild; grandchild != nil; grandchild = grandchild.NextSibling {
			walk(grandchild)
		}
	}
	for child := node.FirstChild; child != nil; child = child.NextSibling {
		walk(child)
	}
	return form, len(form.Fields) > 0
}

func selectGoogleForm(forms []googleForm) *googleForm {
	best := -1
	for i := range forms {
		if forms[i].Kind == "" {
			continue
		}
		if best < 0 || forms[i].score > forms[best].score {
			best = i
		}
	}
	if best < 0 {
		return nil
	}
	return &forms[best]
}

func htmlAttr(node *html.Node, key string) string {
	for _, attr := range node.Attr {
		if attr.Key == key {
			return attr.Val
		}
	}
	return ""
}

func hasHTMLAttr(node *html.Node, key string) bool {
	for _, attr := range node.Attr {
		if attr.Key == key {
			return true
		}
	}
	return false
}
