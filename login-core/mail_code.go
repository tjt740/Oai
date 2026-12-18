package main

import (
	"context"
	"errors"
	"fmt"
	"regexp"
	"strings"
	"time"

	"chatgpt-batch-login/internal/mailfetch"
)

var hotmailCodePattern = regexp.MustCompile(`\b\d{6}\b`)

type hotmailClient interface {
	ListMessages(context.Context, mailfetch.Account, int) ([]mailfetch.Message, error)
	GetMessage(context.Context, mailfetch.Account, string) (mailfetch.Message, error)
}

func fetchCodeFromHotmail(email, clientID, refreshToken, proxy string) (func(context.Context, time.Time) (string, error), error) {
	acc := mailfetch.Account{
		Email: strings.TrimSpace(email), ClientID: strings.TrimSpace(clientID), RefreshToken: strings.TrimSpace(refreshToken),
	}
	if acc.Email == "" || acc.ClientID == "" || acc.RefreshToken == "" {
		return nil, fmt.Errorf("Hotmail 自动收码需要 email、client_id 和 refresh_token")
	}
	client, err := mailfetch.NewWithProxy(proxy)
	if err != nil {
		return nil, err
	}
	usedMessageIDs := make(map[string]struct{})
	return func(ctx context.Context, after time.Time) (string, error) {
		return waitForHotmailCode(ctx, client, acc, after, 3*time.Second, usedMessageIDs)
	}, nil
}

func waitForHotmailCode(ctx context.Context, client hotmailClient, acc mailfetch.Account, after time.Time, interval time.Duration, usedMessageIDs map[string]struct{}) (string, error) {
	if usedMessageIDs == nil {
		usedMessageIDs = make(map[string]struct{})
	}
	for {
		messages, err := client.ListMessages(ctx, acc, 20)
		if err != nil {
			if errors.Is(err, context.Canceled) || errors.Is(err, context.DeadlineExceeded) {
				return "", fmt.Errorf("等待 Hotmail 验证码结束: %w", err)
			}
			if errors.Is(err, mailfetch.ErrAuthFailed) || errors.Is(err, mailfetch.ErrMissingCreds) {
				return "", fmt.Errorf("Hotmail 邮箱鉴权失败，请检查 client_id 和 refresh_token")
			}
			if !errors.Is(err, mailfetch.ErrAuthTemporary) {
				return "", fmt.Errorf("读取 Hotmail 邮件失败，请检查邮箱授权后重试")
			}
		} else {
			for _, message := range messages {
				if _, used := usedMessageIDs[message.ID]; used || !isFreshOpenAIMessage(message, after) {
					continue
				}
				if code := hotmailCodePattern.FindString(message.Subject); code != "" {
					usedMessageIDs[message.ID] = struct{}{}
					return code, nil
				}
				fullMessage, getErr := client.GetMessage(ctx, acc, message.ID)
				if getErr != nil {
					if errors.Is(getErr, mailfetch.ErrAuthFailed) || errors.Is(getErr, mailfetch.ErrMissingCreds) {
						return "", fmt.Errorf("Hotmail 邮箱鉴权失败，请检查 client_id 和 refresh_token")
					}
					continue
				}
				if code := hotmailCodePattern.FindString(fullMessage.Subject); code != "" {
					usedMessageIDs[message.ID] = struct{}{}
					return code, nil
				}
				if code := hotmailCodePattern.FindString(fullMessage.Text); code != "" {
					usedMessageIDs[message.ID] = struct{}{}
					return code, nil
				}
			}
		}
		timer := time.NewTimer(interval)
		select {
		case <-ctx.Done():
			timer.Stop()
			return "", fmt.Errorf("等待 Hotmail 验证码超时: %w", ctx.Err())
		case <-timer.C:
		}
	}
}

func isFreshOpenAIMessage(message mailfetch.Message, after time.Time) bool {
	if message.ReceivedAt.IsZero() || message.ReceivedAt.Before(after.Add(-10*time.Second)) {
		return false
	}
	sender := strings.ToLower(message.From + " " + message.FromName)
	subject := strings.ToLower(message.Subject)
	return strings.Contains(sender, "openai") || strings.Contains(sender, "chatgpt") ||
		strings.Contains(subject, "openai") || strings.Contains(subject, "chatgpt")
}
