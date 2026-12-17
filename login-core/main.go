// chatgpt-batch-login 批量登录已有 ChatGPT 账号，不打开浏览器。
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"time"

	"chatgpt-batch-login/internal/codexreg"
)

type account struct {
	Email        string `json:"email"`
	Password     string `json:"password"`
	TOTPSecret   string `json:"totp_secret"`
	OTPURL       string `json:"otp_url"`
	ClientID     string `json:"client_id"`
	RefreshToken string `json:"refresh_token"`
	Proxy        string `json:"proxy"`
}

type result struct {
	Email    string
	OK       bool
	Plan     string
	Error    string
	Duration time.Duration
	Session  *codexreg.Result
}

type sessionRecord struct {
	Email       string               `json:"email"`
	PlanType    string               `json:"plan_type"`
	AccountID   string               `json:"account_id,omitempty"`
	UserID      string               `json:"user_id,omitempty"`
	AccessToken string               `json:"access_token"`
	Cookies     []codexreg.WebCookie `json:"cookies"`
	UserAgent   string               `json:"user_agent"`
	EgressIP    string               `json:"egress_ip,omitempty"`
	Country     string               `json:"country,omitempty"`
	LoggedInAt  time.Time            `json:"logged_in_at"`
}

type sessionExport struct {
	ExportedAt time.Time       `json:"exported_at"`
	Sessions   []sessionRecord `json:"sessions"`
}

var logMu sync.Mutex

func main() {
	os.Exit(run())
}

func run() int {
	accountsPath := flag.String("accounts", "accounts.json", "账号 JSON 文件")
	defaultProxy := flag.String("proxy", "", "统一代理，例如 http://127.0.0.1:7897")
	concurrency := flag.Int("concurrency", 5, "并发数，范围 1-30")
	timeout := flag.Duration("timeout", 4*time.Minute, "单账号登录超时")
	output := flag.String("out", "", "可选：导出成功会话到 JSON 文件")
	webMode := flag.Bool("web", false, "启动 Web 交互界面，账号在前端输入，不写文件")
	webAddr := flag.String("addr", "127.0.0.1:7100", "Web 交互界面监听地址，仅本机")
	flag.Parse()

	if *webMode {
		if err := serveWeb(*webAddr); err != nil {
			fmt.Fprintln(os.Stderr, "Web 服务失败:", err)
			return 1
		}
		return 0
	}

	raw, err := os.ReadFile(*accountsPath)
	if err != nil {
		fmt.Fprintln(os.Stderr, "读取账号文件失败:", err)
		return 2
	}
	var accounts []account
	if err := json.Unmarshal(raw, &accounts); err != nil {
		fmt.Fprintln(os.Stderr, "账号 JSON 格式错误:", err)
		return 2
	}
	if len(accounts) == 0 {
		fmt.Fprintln(os.Stderr, "账号列表为空")
		return 2
	}
	if *concurrency < 1 {
		*concurrency = 1
	}
	if *concurrency > 30 {
		*concurrency = 30
	}
	if *timeout < 30*time.Second {
		fmt.Fprintln(os.Stderr, "timeout 不能小于 30 秒")
		return 2
	}
	for i := range accounts {
		if err := prepareAccount(&accounts[i], *defaultProxy); err != nil {
			fmt.Fprintf(os.Stderr, "第 %d 个账号：%v\n", i+1, err)
			return 2
		}
	}

	jobs := make(chan account)
	results := make(chan result, len(accounts))
	var wg sync.WaitGroup
	for i := 0; i < *concurrency; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for acc := range jobs {
				results <- runOne(acc, *timeout)
			}
		}()
	}
	go func() {
		for _, acc := range accounts {
			jobs <- acc
		}
		close(jobs)
		wg.Wait()
		close(results)
	}()

	okCount := 0
	allResults := make([]result, 0, len(accounts))
	for res := range results {
		allResults = append(allResults, res)
		if res.OK {
			okCount++
			plan := res.Plan
			if plan == "" {
				plan = "unknown"
			}
			logLine("RESULT\t%s\t成功\tplan=%s\t%s", res.Email, plan, res.Duration.Round(time.Second))
		} else {
			logLine("RESULT\t%s\t失败\t%s\t%s", res.Email, res.Error, res.Duration.Round(time.Second))
		}
	}
	logLine("SUMMARY\t总数=%d\t成功=%d\t失败=%d", len(accounts), okCount, len(accounts)-okCount)

	if strings.TrimSpace(*output) != "" {
		if err := saveSessions(*output, allResults); err != nil {
			fmt.Fprintln(os.Stderr, "导出会话失败:", err)
			return 1
		}
		logLine("EXPORT\t已保存 %d 个成功会话到 %s", okCount, *output)
	}
	if okCount != len(accounts) {
		return 1
	}
	return 0
}

func prepareAccount(acc *account, defaultProxy string) error {
	acc.Email = strings.TrimSpace(acc.Email)
	acc.OTPURL = strings.TrimSpace(acc.OTPURL)
	acc.ClientID = strings.TrimSpace(acc.ClientID)
	acc.RefreshToken = strings.TrimSpace(acc.RefreshToken)
	if acc.Email == "" {
		return fmt.Errorf("缺少 email")
	}
	hasClientID, hasRefreshToken := acc.ClientID != "", acc.RefreshToken != ""
	if hasClientID != hasRefreshToken {
		return fmt.Errorf("%s 的 client_id 和 refresh_token 必须同时提供", acc.Email)
	}
	if strings.TrimSpace(acc.Password) == "" && acc.OTPURL == "" && !(hasClientID && hasRefreshToken) {
		return fmt.Errorf("%s 至少需要 password、otp_url 或完整的 Hotmail 收码凭据", acc.Email)
	}
	if strings.TrimSpace(acc.Proxy) == "" {
		acc.Proxy = strings.TrimSpace(defaultProxy)
		if acc.Proxy == "" {
			acc.Proxy = strings.TrimSpace(os.Getenv("OAI_LOGIN_PROXY"))
		}
	}
	return nil
}

func runOne(acc account, timeout time.Duration) result {
	started := time.Now()
	res := result{Email: acc.Email}
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	in := codexreg.LoginInput{
		Email: acc.Email, Password: acc.Password, TOTPSecret: acc.TOTPSecret, Proxy: acc.Proxy,
		Log: func(f string, a ...any) {
			logLine("LOG\t%s\t%s", acc.Email, fmt.Sprintf(f, a...))
		},
	}
	if strings.TrimSpace(acc.OTPURL) != "" {
		fetcher, err := fetchCodeFromURL(acc.OTPURL, acc.Proxy)
		if err != nil {
			res.Error = err.Error()
			res.Duration = time.Since(started)
			return res
		}
		in.FetchCode = fetcher
	} else if acc.ClientID != "" && acc.RefreshToken != "" {
		fetcher, err := fetchCodeFromHotmail(acc.Email, acc.ClientID, acc.RefreshToken, acc.Proxy)
		if err != nil {
			res.Error = err.Error()
			res.Duration = time.Since(started)
			return res
		}
		in.FetchCode = fetcher
	}
	loginRes, err := codexreg.Login(ctx, in)
	if err != nil && ctx.Err() == nil && isTransientNetworkError(err) {
		logLine("LOG\t%s\t网络瞬断，自动重试一次: %v", acc.Email, err)
		loginRes, err = codexreg.Login(ctx, in)
	}
	res.Duration = time.Since(started)
	if err != nil {
		res.Error = loginFailureMessage(err, in.Proxy)
		return res
	}
	res.OK = true
	res.Plan = loginRes.PlanType
	res.Session = loginRes
	return res
}

func loginFailureMessage(err error, proxy string) string {
	if err == nil {
		return ""
	}
	if strings.TrimSpace(proxy) == "" && strings.Contains(err.Error(), "打开 chatgpt.com 失败") {
		return "当前服务器无法直连 ChatGPT，请填写统一代理或配置 OAI_LOGIN_PROXY。" + err.Error()
	}
	return err.Error()
}

func logLine(format string, a ...any) {
	logMu.Lock()
	defer logMu.Unlock()
	fmt.Printf(format+"\n", a...)
}

func isTransientNetworkError(err error) bool {
	if err == nil {
		return false
	}
	msg := strings.ToLower(err.Error())
	for _, marker := range []string{"eof", "connection reset", "connection refused", "broken pipe", "i/o timeout", "tls handshake", "server disconnected"} {
		if strings.Contains(msg, marker) {
			return true
		}
	}
	return false
}

func fetchCodeFromURL(rawURL, proxy string) (func(context.Context, time.Time) (string, error), error) {
	pu, err := url.Parse(strings.TrimSpace(rawURL))
	if err != nil || pu.Host == "" || (pu.Scheme != "http" && pu.Scheme != "https") {
		return nil, fmt.Errorf("otp_url 必须是有效的 HTTP(S) 地址")
	}
	transport := http.DefaultTransport.(*http.Transport).Clone()
	if strings.TrimSpace(proxy) != "" {
		proxyText := strings.TrimSpace(proxy)
		if !strings.Contains(proxyText, "://") {
			proxyText = "http://" + proxyText
		}
		proxyURL, err := url.Parse(proxyText)
		if err != nil || proxyURL.Host == "" {
			return nil, fmt.Errorf("代理地址无效")
		}
		transport.Proxy = http.ProxyURL(proxyURL)
	}
	client := &http.Client{Transport: transport, Timeout: 20 * time.Second}
	codePattern := regexp.MustCompile(`\b(\d{6})\b`)
	return func(ctx context.Context, after time.Time) (string, error) {
		var lastErr error
		for {
			req, err := http.NewRequestWithContext(ctx, http.MethodGet, pu.String(), nil)
			if err != nil {
				return "", err
			}
			resp, err := client.Do(req)
			if err == nil {
				body, readErr := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
				_ = resp.Body.Close()
				if readErr != nil {
					lastErr = readErr
				} else if resp.StatusCode != 200 {
					lastErr = fmt.Errorf("OTP 接口 HTTP %d", resp.StatusCode)
				} else {
					var mail struct {
						Code    string `json:"code"`
						Success bool   `json:"success"`
						Time    string `json:"time"`
					}
					if json.Unmarshal(body, &mail) == nil {
						code := strings.TrimSpace(mail.Code)
						if code == "" {
							code = codePattern.FindString(string(body))
						}
						fresh := true
						if mail.Time != "" {
							if receivedAt, parseErr := time.Parse(time.RFC3339, mail.Time); parseErr == nil {
								fresh = !receivedAt.Before(after.Add(-10 * time.Second))
							}
						}
						if codePattern.MatchString(code) && fresh {
							return codePattern.FindString(code), nil
						}
						lastErr = fmt.Errorf("等待新验证码邮件")
					} else {
						lastErr = fmt.Errorf("OTP 接口响应不是有效 JSON")
					}
				}
			} else {
				lastErr = err
			}
			select {
			case <-ctx.Done():
				return "", fmt.Errorf("等待验证码超时: %w (%v)", ctx.Err(), lastErr)
			case <-time.After(3 * time.Second):
			}
		}
	}, nil
}

func saveSessions(path string, results []result) error {
	export := sessionExport{ExportedAt: time.Now().UTC(), Sessions: []sessionRecord{}}
	for _, res := range results {
		if !res.OK || res.Session == nil {
			continue
		}
		s := res.Session
		export.Sessions = append(export.Sessions, sessionRecord{
			Email: res.Email, PlanType: s.PlanType, AccountID: s.AccountID, UserID: s.UserID,
			AccessToken: s.AccessToken, Cookies: s.Cookies, UserAgent: s.UserAgent,
			EgressIP: s.EgressIP, Country: s.Country, LoggedInAt: time.Now().UTC(),
		})
	}
	data, err := json.MarshalIndent(export, "", "  ")
	if err != nil {
		return err
	}
	data = append(data, '\n')
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	return os.WriteFile(path, data, 0600)
}
