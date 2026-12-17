package codexreg

import (
	"testing"
	"time"
)

func TestTOTPAtRFC6238(t *testing.T) {
	// RFC 6238 附录 B 的 SHA1 测试密钥；59 秒时 8 位结果为 94287082。
	code, err := totpAt("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", time.Unix(59, 0))
	if err != nil {
		t.Fatal(err)
	}
	if code != "287082" {
		t.Fatalf("code = %s, want 287082", code)
	}
}

func TestMFAChallengeID(t *testing.T) {
	u := "https://auth.openai.com/mfa-challenge/abc123?auth_page=xyz"
	if got := mfaChallengeID(u); got != "abc123" {
		t.Fatalf("mfaChallengeID = %q", got)
	}
}

func TestAuthPageWithPath(t *testing.T) {
	got := authPageWithPath("https://auth.openai.com/email-verification?auth_page=a%2Bb", "/log-in/password")
	want := "https://auth.openai.com/log-in/password?auth_page=a%2Bb"
	if got != want {
		t.Fatalf("got %q, want %q", got, want)
	}
}

func TestPlatformCallbackHasCode(t *testing.T) {
	valid := "https://platform.openai.com/auth/callback?code=secret-code&state=expected"
	if !platformCallbackHasCode(valid, "expected") {
		t.Fatal("valid Platform callback was rejected")
	}
	for _, callback := range []string{
		"https://platform.openai.com/auth/callback?code=secret-code&state=wrong",
		"https://platform.openai.com/auth/callback?state=expected",
		"https://auth.openai.com/log-in/password?code=not-a-callback&state=expected",
	} {
		if platformCallbackHasCode(callback, "expected") {
			t.Fatalf("invalid Platform callback was accepted: %s", callback)
		}
	}
}
