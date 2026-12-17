package codexreg

import (
	"strings"
	"testing"
)

func TestGoogleIdentifierForm(t *testing.T) {
	body := []byte(`<html><body><form action="/v3/signin/identifier?continue=abc" method="post">
		<input type="hidden" name="flowName" value="GlifWebSignIn">
		<input type="hidden" name="continue" value="https://auth.openai.com/authorize">
		<input type="email" name="Email" value="">
		<input type="submit" name="next" value="Next">
	</form></body></html>`)
	forms, err := parseGoogleForms(body, "https://accounts.google.com/v3/signin/identifier")
	if err != nil {
		t.Fatal(err)
	}
	form := selectGoogleForm(forms)
	if form == nil || form.Kind != "email" {
		t.Fatalf("form = %#v, want email form", form)
	}
	if form.Action != "https://accounts.google.com/v3/signin/identifier?continue=abc" {
		t.Fatalf("action = %q", form.Action)
	}
	if form.Fields.Get("flowName") != "GlifWebSignIn" || form.Fields.Get("continue") == "" {
		t.Fatalf("hidden fields not preserved: %#v", form.Fields)
	}
	fields := cloneValues(form.Fields)
	setGoogleCredential(fields, []string{"Email", "identifier", "email"}, "person@example.test")
	if fields.Get("Email") != "person@example.test" || fields.Get("flowName") != "GlifWebSignIn" {
		t.Fatalf("identifier fields = %#v", fields)
	}
}

func TestGooglePasswordForm(t *testing.T) {
	body := []byte(`<form method="post" action="https://accounts.google.com/v3/signin/challenge/pwd">
		<input type="hidden" name="Email" value="person@example.test">
		<input type="hidden" name="TL" value="state-token">
		<input type="password" name="Passwd">
	</form>`)
	forms, err := parseGoogleForms(body, "https://accounts.google.com/v3/signin/identifier")
	if err != nil {
		t.Fatal(err)
	}
	form := selectGoogleForm(forms)
	if form == nil || form.Kind != "password" {
		t.Fatalf("form = %#v, want password form", form)
	}
	fields := cloneValues(form.Fields)
	setGoogleCredential(fields, []string{"Passwd", "password"}, "secret")
	if fields.Get("Passwd") != "secret" || fields.Get("Email") != "person@example.test" || fields.Get("TL") != "state-token" {
		t.Fatalf("password fields = %#v", fields)
	}
}

func TestGoogleDynamicPageRequiresBrowser(t *testing.T) {
	body := []byte(`<div><input id="identifierId" name="identifier" type="text">
		<input name="hiddenPassword" type="password">
		<input name="ct" type="hidden" value="state"></div>`)
	_, err := parseGoogleForms(body, "https://accounts.google.com/v3/signin/identifier?flowName=GlifWebSignIn")
	if err == nil || !strings.Contains(err.Error(), "浏览器安全校验") {
		t.Fatalf("dynamic page error = %v", err)
	}
}

func TestGooglePrefersPasswordForm(t *testing.T) {
	body := []byte(`<form action="/identifier"><input name="Email" type="email"></form>
		<form action="/challenge/pwd"><input name="TL" type="hidden" value="x"><input name="password" type="password"></form>`)
	forms, err := parseGoogleForms(body, "https://accounts.google.com/v3/signin/identifier")
	if err != nil {
		t.Fatal(err)
	}
	if form := selectGoogleForm(forms); form == nil || form.Kind != "password" {
		t.Fatalf("selected form = %#v", form)
	}
}

func TestGoogleErrors(t *testing.T) {
	if err := googlePageError([]byte("Wrong password. Try again.")); err == nil || !strings.Contains(err.Error(), "密码错误") {
		t.Fatalf("wrong password error = %v", err)
	}
	if err := googlePageError([]byte("This browser or app may not be secure")); err == nil || !strings.Contains(err.Error(), "不安全") {
		t.Fatalf("rejected browser error = %v", err)
	}
	if err := googlePathError("/v3/signin/challenge/totp"); err == nil {
		t.Fatal("expected additional verification error")
	}
	if err := googlePathError("/v3/signin/challenge/pwd"); err != nil {
		t.Fatalf("password challenge rejected: %v", err)
	}
}

func TestGoogleRejectsForeignFormAction(t *testing.T) {
	body := []byte(`<form action="https://attacker.invalid/collect"><input name="Email" type="email"></form>`)
	if _, err := parseGoogleForms(body, "https://accounts.google.com/ServiceLogin"); err == nil {
		t.Fatal("foreign form action was accepted")
	}
}
