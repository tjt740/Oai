package main

import (
	"context"
	"strings"
	"testing"
	"time"

	"chatgpt-batch-login/internal/mailfetch"
)

type fakeHotmailClient struct {
	messages  []mailfetch.Message
	full      map[string]mailfetch.Message
	listErr   error
	listCalls int
	getCalls  int
}

func (f *fakeHotmailClient) ListMessages(context.Context, mailfetch.Account, int) ([]mailfetch.Message, error) {
	f.listCalls++
	return f.messages, f.listErr
}

func (f *fakeHotmailClient) GetMessage(_ context.Context, _ mailfetch.Account, id string) (mailfetch.Message, error) {
	f.getCalls++
	return f.full[id], nil
}

func TestWaitForHotmailCodeSkipsOldAndUnrelatedMail(t *testing.T) {
	now := time.Now()
	client := &fakeHotmailClient{
		messages: []mailfetch.Message{
			{ID: "old", From: "noreply@openai.com", Subject: "ChatGPT code 111111", ReceivedAt: now.Add(-2 * time.Hour)},
			{ID: "other", From: "newsletter@example.com", Subject: "Your code is 222222", ReceivedAt: now},
			{ID: "fresh", From: "noreply@openai.com", Subject: "Verification", ReceivedAt: now},
		},
		full: map[string]mailfetch.Message{
			"fresh": {ID: "fresh", Text: "Your ChatGPT verification code is 654321."},
		},
	}
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	code, err := waitForHotmailCode(ctx, client, mailfetch.Account{}, now.Add(-time.Minute), time.Millisecond)
	if err != nil {
		t.Fatal(err)
	}
	if code != "654321" {
		t.Fatalf("code = %q", code)
	}
	if client.getCalls != 1 {
		t.Fatalf("GetMessage calls = %d, want 1", client.getCalls)
	}
}

func TestWaitForHotmailCodePrefersSubject(t *testing.T) {
	now := time.Now()
	client := &fakeHotmailClient{messages: []mailfetch.Message{{
		ID: "fresh", From: "noreply@openai.com", Subject: "ChatGPT code: 123456", ReceivedAt: now,
	}}}
	code, err := waitForHotmailCode(context.Background(), client, mailfetch.Account{}, now.Add(-time.Minute), time.Millisecond)
	if err != nil || code != "123456" {
		t.Fatalf("code = %q, err = %v", code, err)
	}
	if client.getCalls != 0 {
		t.Fatal("message body should not be fetched when the subject contains a code")
	}
}

func TestWaitForHotmailCodeStopsOnPermanentAuthFailure(t *testing.T) {
	client := &fakeHotmailClient{listErr: mailfetch.ErrAuthFailed}
	ctx, cancel := context.WithTimeout(context.Background(), time.Minute)
	defer cancel()
	_, err := waitForHotmailCode(ctx, client, mailfetch.Account{}, time.Now(), time.Millisecond)
	if err == nil || !strings.Contains(err.Error(), "Hotmail 邮箱鉴权失败") {
		t.Fatalf("unexpected error: %v", err)
	}
	if client.listCalls != 1 {
		t.Fatalf("ListMessages calls = %d, want 1", client.listCalls)
	}
}

func TestPrepareAccountHotmailCredentials(t *testing.T) {
	acc := account{Email: "person@example.com", ClientID: "client", RefreshToken: "refresh"}
	if err := prepareAccount(&acc, "socks5://127.0.0.1:1080"); err != nil {
		t.Fatal(err)
	}
	if acc.Proxy != "socks5://127.0.0.1:1080" {
		t.Fatalf("proxy = %q", acc.Proxy)
	}
	for _, incomplete := range []account{
		{Email: "person@example.com", ClientID: "client"},
		{Email: "person@example.com", RefreshToken: "refresh"},
	} {
		if err := prepareAccount(&incomplete, ""); err == nil {
			t.Fatal("incomplete Hotmail credentials should be rejected")
		}
	}
	if err := prepareAccount(&account{Email: "person@example.com"}, ""); err == nil {
		t.Fatal("account without any login credential should be rejected")
	}
}
