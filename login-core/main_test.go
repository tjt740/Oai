package main

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"chatgpt-batch-login/internal/codexreg"
)

func TestIsTransientNetworkError(t *testing.T) {
	if !isTransientNetworkError(errors.New("unexpected EOF")) {
		t.Fatal("unexpected EOF should be transient")
	}
	if isTransientNetworkError(errors.New("邮箱或密码错误")) {
		t.Fatal("credential error should not be transient")
	}
}

func TestFetchCodeFromURL(t *testing.T) {
	now := time.Now().UTC()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		fmt.Fprintf(w, `{"success":true,"code":"123456","time":%q}`, now.Format(time.RFC3339))
	}))
	defer srv.Close()

	fetch, err := fetchCodeFromURL(srv.URL, "")
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	code, err := fetch(ctx, now.Add(-time.Minute))
	if err != nil {
		t.Fatal(err)
	}
	if code != "123456" {
		t.Fatalf("code = %q", code)
	}
}

func TestFetchCodeRejectsInvalidURL(t *testing.T) {
	if _, err := fetchCodeFromURL("not-a-url", ""); err == nil {
		t.Fatal("expected invalid OTP URL error")
	}
}

func TestChatGPTCookieSession(t *testing.T) {
	cookies := []codexreg.WebCookie{
		{Name: "oai-did", Value: "device", Domain: ".chatgpt.com"},
		{Name: "ignored", Value: "secret", Domain: "accounts.google.com"},
		{Name: "__Secure-next-auth.session-token", Value: "session", Domain: "chatgpt.com"},
	}
	token, header := chatGPTCookieSession(cookies)
	if token != "session" {
		t.Fatalf("session token = %q", token)
	}
	if header != "oai-did=device; __Secure-next-auth.session-token=session" {
		t.Fatalf("cookie header = %q", header)
	}
}
