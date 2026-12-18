package main

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestHandleWebLoginBatchLimit500(t *testing.T) {
	for _, test := range []struct {
		name        string
		accountSize int
		wantLimit   bool
	}{
		{name: "500 accounts pass the batch-size check", accountSize: 500},
		{name: "501 accounts are rejected", accountSize: 501, wantLimit: true},
	} {
		t.Run(test.name, func(t *testing.T) {
			payload, err := json.Marshal(webLoginRequest{Accounts: make([]account, test.accountSize), Concurrency: 1})
			if err != nil {
				t.Fatal(err)
			}
			req := httptest.NewRequest(http.MethodPost, "/api/login", bytes.NewReader(payload))
			response := httptest.NewRecorder()
			handleWebLogin(response, req)
			if response.Code != http.StatusBadRequest {
				t.Fatalf("status = %d, want %d", response.Code, http.StatusBadRequest)
			}
			gotLimit := strings.Contains(response.Body.String(), "单次最多 500 个账号")
			if gotLimit != test.wantLimit {
				t.Fatalf("batch-limit response = %v, want %v; body = %s", gotLimit, test.wantLimit, response.Body.String())
			}
		})
	}
}
