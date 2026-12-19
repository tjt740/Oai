package codexreg

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/url"
	"strings"
	"testing"
	"time"

	http "github.com/bogdanfinn/fhttp"
	tlsclient "github.com/bogdanfinn/tls-client"
)

type platformHTTPFixture struct {
	tlsclient.HttpClient
	request func(*http.Request) (*http.Response, error)
}

func (f platformHTTPFixture) Do(r *http.Request) (*http.Response, error) { return f.request(r) }

func TestPlatformAuthorizationMethods(t *testing.T) {
	for _, scenario := range []string{"session", "email", "password", "no_method", "email_rejected", "wrong_state", "wrong_code", "mfa_required"} {
		t.Run(scenario, func(t *testing.T) {
			sent, fetched, validated, exchanged, passwords := 0, 0, 0, 0, 0
			state := ""
			in := LoginInput{Email: "test@example.invalid"}
			if scenario == "password" {
				in.Password = "fixture-password"
			}
			if scenario != "no_method" {
				in.FetchCode = func(_ context.Context, after time.Time) (string, error) {
					fetched++
					if sent == 0 || after.IsZero() {
						t.Fatal("code fetched without a verification request")
					}
					return "123456", nil
				}
			}
			callback := func() string {
				return "https://platform.openai.com/auth/callback?code=fixture-code&state=" + url.QueryEscape(state)
			}
			c := &protocolClient{in: in}
			c.cli = platformHTTPFixture{request: func(req *http.Request) (*http.Response, error) {
				status, body, location := 200, "{}", ""
				switch req.URL.Path {
				case "/api/accounts/authorize":
					q := req.URL.Query()
					if q.Has("max_age") || q.Get("prompt") == "login" {
						t.Fatal("unnecessary reauthentication")
					}
					state = q.Get("state")
					if state == "" || q.Get("code_challenge") == "" {
						t.Fatal("missing standard authorization fields")
					}
					status = 302
					if scenario == "session" || scenario == "wrong_state" {
						location = callback()
						if scenario == "wrong_state" {
							location += "wrong"
						}
					} else if scenario == "mfa_required" {
						location = "https://auth.openai.com/mfa-challenge/fixture"
					} else {
						location = "https://auth.openai.com/log-in/password?auth_page=fixture"
					}
				case "/log-in/password", "/mfa-challenge/fixture":
				case "/email-verification":
					if req.URL.Query().Get("auth_page") != "fixture" {
						t.Fatal("lost authorization session")
					}
					if scenario == "email_rejected" {
						status = 302
						location = "https://auth.openai.com/log-in/password?auth_page=fixture"
					}
				case "/api/accounts/passwordless/send-otp":
					sent++
				case "/api/accounts/email-otp/validate":
					validated++
					var v map[string]string
					json.NewDecoder(req.Body).Decode(&v)
					if v["code"] != "123456" {
						t.Fatal("incorrect code")
					}
					if scenario == "wrong_code" {
						status = 400
						body = `{"error":{"code":"wrong_email_otp_code","message":"invalid code"}}`
					} else {
						body = fmt.Sprintf("{%q:%q}", "continue_url", callback())
					}
				case "/api/accounts/password/verify":
					passwords++
					var v map[string]string
					json.NewDecoder(req.Body).Decode(&v)
					if v["password"] != in.Password {
						t.Fatal("password not preserved")
					}
					body = fmt.Sprintf("{%q:%q}", "continue_url", callback())
				case "/auth/callback":
				case "/api/accounts/oauth/token":
					exchanged++
					var v map[string]string
					json.NewDecoder(req.Body).Decode(&v)
					if v["code"] != "fixture-code" || v["code_verifier"] == "" {
						t.Fatal("missing code exchange fields")
					}
					body = `{"access_token":"fixture-access","refresh_token":"fixture-refresh"}`
				default:
					t.Fatalf("unexpected network request: %s", req.URL.Path)
				}
				h := make(http.Header)
				if location != "" {
					h.Set("Location", location)
				}
				return &http.Response{StatusCode: status, Header: h, Body: io.NopCloser(strings.NewReader(body))}, nil
			}}
			result, err := c.authorizePlatform(context.Background())
			success := scenario == "session" || scenario == "email" || scenario == "password"
			if success {
				if err != nil || result == nil || exchanged != 1 {
					t.Fatalf("result %v, error %v, exchanges %d", result != nil, err, exchanged)
				}
				if scenario == "email" && (sent != 1 || fetched != 1 || validated != 1) {
					t.Fatal("email verification not completed")
				}
				if scenario == "password" && passwords != 1 {
					t.Fatal("password verification not completed")
				}
				if scenario == "session" && sent+fetched+validated+passwords != 0 {
					t.Fatal("session reused with redundant verification")
				}
			} else {
				if err == nil || result != nil || exchanged != 0 {
					t.Fatal("unverified authorization was accepted")
				}
				if scenario == "wrong_code" && (sent != 3 || fetched != 3 || validated != 3) {
					t.Fatal("wrong-code retries were not bounded")
				}
				if scenario != "wrong_code" && sent+fetched+validated != 0 {
					t.Fatal("email requested without an accepted verification page")
				}
			}
		})
	}
}
