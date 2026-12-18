// Web 交互模式：账号在前端粘贴输入，自动识别格式，不写任何账号文件。
package main

import (
	"bytes"
	_ "embed"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"strings"
	"sync"
	"time"

	"chatgpt-batch-login/internal/codexreg"
)

//go:embed web.html
var webPage string

//go:embed flow.html
var flowPage string

type webLoginRequest struct {
	Accounts    []account `json:"accounts"`
	Proxy       string    `json:"proxy"`
	Concurrency int       `json:"concurrency"`
}

type webLoginResult struct {
	LoginIP              string `json:"login_ip,omitempty"`
	LoginNetworkAt       string `json:"login_network_at,omitempty"`
	LoginIPSource        string `json:"login_ip_source,omitempty"`
	Email                string `json:"email"`
	OK                   bool   `json:"ok"`
	Plan                 string `json:"plan"`
	Error                string `json:"error,omitempty"`
	DurationMS           int64  `json:"duration_ms"`
	AccessToken          string `json:"access_token,omitempty"`
	PlatformAccessToken  string `json:"platform_access_token,omitempty"`
	PlatformRefreshToken string `json:"platform_refresh_token,omitempty"`
	PlatformIDToken      string `json:"platform_id_token,omitempty"`
	PlatformError        string `json:"platform_error,omitempty"`
	AccountID            string `json:"account_id,omitempty"`
	SessionToken         string `json:"session_token,omitempty"`
	CookieHeader         string `json:"cookie_header,omitempty"`
}

type webImportItem struct {
	Email        string `json:"email"`
	AccessToken  string `json:"access_token"`
	Plan         string `json:"plan"`
	SessionToken string `json:"session_token"`
	CookieHeader string `json:"cookie_header"`
}

type webImportRequest struct {
	PanelURL string          `json:"panel_url"`
	APIKey   string          `json:"api_key"`
	Items    []webImportItem `json:"items"`
}

func serveWeb(addr string) error {
	host, _, err := net.SplitHostPort(addr)
	if err == nil && host != "127.0.0.1" && host != "localhost" && host != "::1" {
		return fmt.Errorf("交互界面包含登录凭据，只允许监听本机回环地址")
	}
	mux := http.NewServeMux()
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/" {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		_, _ = io.WriteString(w, webPage)
	})
	mux.HandleFunc("/api/login", handleWebLogin)
	mux.HandleFunc("/api/import", handleWebImport)
	mux.HandleFunc("/api/status", handleWebStatus)
	mux.HandleFunc("/flow", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		_, _ = io.WriteString(w, flowPage)
	})
	server := &http.Server{Addr: addr, Handler: mux, ReadHeaderTimeout: 10 * time.Second}
	logLine("WEB\t交互界面已启动: http://%s （账号只在页面输入，不写文件）", addr)
	return server.ListenAndServe()
}

func handleWebLogin(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	var req webLoginRequest
	if err := json.NewDecoder(io.LimitReader(r.Body, 8<<20)).Decode(&req); err != nil {
		writeWebJSON(w, http.StatusBadRequest, map[string]any{"error": "请求 JSON 格式错误: " + err.Error()})
		return
	}
	if len(req.Accounts) == 0 {
		writeWebJSON(w, http.StatusBadRequest, map[string]any{"error": "账号列表为空"})
		return
	}
	if len(req.Accounts) > 500 {
		writeWebJSON(w, http.StatusBadRequest, map[string]any{"error": "单次最多 500 个账号"})
		return
	}
	for i := range req.Accounts {
		if err := prepareAccount(&req.Accounts[i], req.Proxy); err != nil {
			writeWebJSON(w, http.StatusBadRequest, map[string]any{"error": fmt.Sprintf("第 %d 个账号：%v", i+1, err)})
			return
		}
	}
	if req.Concurrency < 1 {
		req.Concurrency = 5
	}
	if req.Concurrency > 30 {
		req.Concurrency = 30
	}

	jobs := make(chan account)
	results := make(chan result, len(req.Accounts))
	var wg sync.WaitGroup
	for i := 0; i < req.Concurrency; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for acc := range jobs {
				results <- runOne(acc, 4*time.Minute)
			}
		}()
	}
	go func() {
		for _, acc := range req.Accounts {
			jobs <- acc
		}
		close(jobs)
		wg.Wait()
		close(results)
	}()

	out := make([]webLoginResult, 0, len(req.Accounts))
	for res := range results {
		item := webLoginResult{
			Email: res.Email, OK: res.OK, Plan: res.Plan, Error: res.Error,
			DurationMS: res.Duration.Milliseconds(),
		}
		if res.OK && res.Session != nil {
			if net.ParseIP(res.Session.EgressIP) != nil {
				item.LoginIP = res.Session.EgressIP
			}
			item.LoginNetworkAt, _ = res.Session.AuthJSON["logged_in_at"].(string)
			item.LoginIPSource = "login_proxy_probe"
			item.AccessToken = res.Session.AccessToken
			item.AccountID = res.Session.AccountID
			item.SessionToken, item.CookieHeader = chatGPTCookieSession(res.Session.Cookies)
			item.PlatformError = res.Session.PlatformError
			if res.Session.PlatformTokens != nil {
				item.PlatformAccessToken = res.Session.PlatformTokens.AccessToken
				item.PlatformRefreshToken = res.Session.PlatformTokens.RefreshToken
				item.PlatformIDToken = res.Session.PlatformTokens.IDToken
			}
		}
		out = append(out, item)
	}
	writeWebJSON(w, http.StatusOK, map[string]any{"results": out})
}

func chatGPTCookieSession(cookies []codexreg.WebCookie) (sessionToken, header string) {
	values := make(map[string]string)
	order := make([]string, 0, len(cookies))
	for _, cookie := range cookies {
		domain := strings.TrimPrefix(strings.ToLower(strings.TrimSpace(cookie.Domain)), ".")
		if domain != "chatgpt.com" && !strings.HasSuffix(domain, ".chatgpt.com") {
			continue
		}
		name, value := strings.TrimSpace(cookie.Name), strings.TrimSpace(cookie.Value)
		if name == "" || value == "" {
			continue
		}
		if _, exists := values[name]; !exists {
			order = append(order, name)
		}
		values[name] = value
		if name == "__Secure-next-auth.session-token" {
			sessionToken = value
		}
	}
	pairs := make([]string, 0, len(order))
	for _, name := range order {
		pairs = append(pairs, name+"="+values[name])
	}
	return sessionToken, strings.Join(pairs, "; ")
}

func handleWebImport(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	var req webImportRequest
	if err := json.NewDecoder(io.LimitReader(r.Body, 4<<20)).Decode(&req); err != nil {
		writeWebJSON(w, http.StatusBadRequest, map[string]any{"error": "请求 JSON 格式错误: " + err.Error()})
		return
	}
	panel := strings.TrimRight(strings.TrimSpace(req.PanelURL), "/")
	if panel == "" || (!strings.HasPrefix(panel, "http://") && !strings.HasPrefix(panel, "https://")) {
		writeWebJSON(w, http.StatusBadRequest, map[string]any{"error": "面板地址无效"})
		return
	}
	if len(req.Items) == 0 {
		writeWebJSON(w, http.StatusBadRequest, map[string]any{"error": "没有可导入的账号"})
		return
	}
	type panelAccount struct {
		Email        string `json:"email,omitempty"`
		AccessToken  string `json:"access_token"`
		Type         string `json:"type"`
		SourceType   string `json:"source_type"`
		Status       string `json:"status"`
		SessionToken string `json:"session_token,omitempty"`
		CookieHeader string `json:"cookie_header,omitempty"`
	}
	accounts := make([]panelAccount, 0, len(req.Items))
	for _, item := range req.Items {
		if strings.TrimSpace(item.AccessToken) == "" {
			continue
		}
		plan := strings.TrimSpace(item.Plan)
		if plan == "" {
			plan = "free"
		}
		accounts = append(accounts, panelAccount{
			Email: item.Email, AccessToken: item.AccessToken,
			Type: plan, SourceType: "batch-login", Status: "normal",
			SessionToken: item.SessionToken, CookieHeader: item.CookieHeader,
		})
	}
	payload, _ := json.Marshal(map[string]any{
		"tokens": []string{}, "accounts": accounts, "refresh": true, "return_items": false,
	})
	httpReq, err := http.NewRequest(http.MethodPost, panel+"/api/accounts", bytes.NewReader(payload))
	if err != nil {
		writeWebJSON(w, http.StatusBadRequest, map[string]any{"error": err.Error()})
		return
	}
	httpReq.Header.Set("Content-Type", "application/json")
	httpReq.Header.Set("Authorization", "Bearer "+strings.TrimSpace(req.APIKey))
	client := &http.Client{Timeout: 120 * time.Second}
	resp, err := client.Do(httpReq)
	if err != nil {
		writeWebJSON(w, http.StatusBadGateway, map[string]any{"error": "连接面板失败: " + err.Error()})
		return
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(resp.StatusCode)
	_, _ = w.Write(body)
}

// handleWebStatus 实时探测链路各服务状态，给总览页用。
func handleWebStatus(w http.ResponseWriter, r *http.Request) {
	type serviceStatus struct {
		Online   bool   `json:"online"`
		Detail   string `json:"detail"`
		Accounts *int   `json:"accounts,omitempty"`
	}
	probe := func(target string) serviceStatus {
		client := &http.Client{Timeout: 4 * time.Second}
		switch target {
		case "panel":
			req, _ := http.NewRequest(http.MethodGet, "http://127.0.0.1:8001/api/accounts", nil)
			req.Header.Set("Authorization", "Bearer chatgpt2api")
			resp, err := client.Do(req)
			if err != nil {
				return serviceStatus{Detail: "离线"}
			}
			defer resp.Body.Close()
			var data struct {
				Total    int `json:"total"`
				AllTotal int `json:"all_total"`
			}
			_ = json.NewDecoder(resp.Body).Decode(&data)
			total := data.AllTotal
			return serviceStatus{Online: resp.StatusCode == 200, Detail: "gptGrok2api · 注册 + 账号 + 监控", Accounts: &total}
		case "pool":
			req, _ := http.NewRequest(http.MethodGet, "http://127.0.0.1:3000/v1/models", nil)
			req.Header.Set("Authorization", "Bearer chatgpt2api")
			resp, err := client.Do(req)
			if err != nil {
				return serviceStatus{Detail: "离线"}
			}
			defer resp.Body.Close()
			_, _ = io.Copy(io.Discard, resp.Body)
			return serviceStatus{Online: resp.StatusCode == 200, Detail: "chatgpt2api · 生图号池"}
		}
		return serviceStatus{Detail: "未知服务"}
	}
	var wg sync.WaitGroup
	statuses := make(map[string]serviceStatus, 2)
	var mu sync.Mutex
	for _, target := range []string{"panel", "pool"} {
		wg.Add(1)
		go func(name string) {
			defer wg.Done()
			st := probe(name)
			mu.Lock()
			statuses[name] = st
			mu.Unlock()
		}(target)
	}
	wg.Wait()
	writeWebJSON(w, http.StatusOK, map[string]any{
		"login": serviceStatus{Online: true, Detail: "协议登录交互（本服务）"},
		"panel": statuses["panel"],
		"pool":  statuses["pool"],
		"time":  time.Now().Format("15:04:05"),
	})
}

func writeWebJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}
