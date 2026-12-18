package codexreg

import (
	"context"
	"errors"
	"fmt"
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

func TestVerifyEmailOTPRetriesWithNewCodes(t *testing.T) {
	prepareCalls, fetchCalls, validateCalls := 0, 0, 0
	var fetchedAfter []time.Time
	codes := []string{"111111", "222222", "333333"}
	next, err := verifyEmailOTP(context.Background(),
		func(_ context.Context, after time.Time) (string, error) {
			fetchedAfter = append(fetchedAfter, after)
			code := codes[fetchCalls]
			fetchCalls++
			return code, nil
		},
		func(context.Context) error {
			prepareCalls++
			return nil
		},
		func(_ context.Context, code string) (string, error) {
			validateCalls++
			if validateCalls < 3 {
				return "", fmt.Errorf("%w: wrong_email_otp_code", ErrWrongEmailOTP)
			}
			if code != "333333" {
				t.Fatalf("last submitted code = %q", code)
			}
			return "https://auth.openai.com/continue", nil
		}, nil,
	)
	if err != nil || next != "https://auth.openai.com/continue" {
		t.Fatalf("next = %q, err = %v", next, err)
	}
	if prepareCalls != 3 || fetchCalls != 3 || validateCalls != 3 || len(fetchedAfter) != 3 {
		t.Fatalf("prepare/fetch/validate = %d/%d/%d, timestamps = %d", prepareCalls, fetchCalls, validateCalls, len(fetchedAfter))
	}
}

func TestVerifyEmailOTPDoesNotRetryOtherErrors(t *testing.T) {
	prepareCalls := 0
	_, err := verifyEmailOTP(context.Background(),
		func(context.Context, time.Time) (string, error) { return "111111", nil },
		func(context.Context) error { prepareCalls++; return nil },
		func(context.Context, string) (string, error) { return "", ErrInvalidCredentials }, nil,
	)
	if !errors.Is(err, ErrInvalidCredentials) {
		t.Fatalf("error = %v", err)
	}
	if prepareCalls != 1 {
		t.Fatalf("prepare calls = %d, want 1", prepareCalls)
	}
}

func TestVerifyEmailOTPStopsAfterThreeWrongCodes(t *testing.T) {
	prepareCalls := 0
	_, err := verifyEmailOTP(context.Background(),
		func(context.Context, time.Time) (string, error) { return "111111", nil },
		func(context.Context) error { prepareCalls++; return nil },
		func(context.Context, string) (string, error) { return "", ErrWrongEmailOTP }, nil,
	)
	if !errors.Is(err, ErrWrongEmailOTP) {
		t.Fatalf("error = %v", err)
	}
	if prepareCalls != emailOTPMaxAttempts {
		t.Fatalf("prepare calls = %d, want %d", prepareCalls, emailOTPMaxAttempts)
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
