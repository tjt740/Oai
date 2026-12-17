import apiClient from './client'

export interface AccountMutationResponse {
  added?: number
  skipped?: number
  refreshed?: number
  errors?: Array<{ token?: string; error?: string } | string>
  items?: Array<Record<string, unknown>>
}

export interface OAuthLoginStartResponse {
  session_id: string
  authorize_url: string
  expires_in: string
  redirect_uri_prefix: string
}

export const accountImportsApi = {
  startOAuthLogin: (emailHint = '') =>
    apiClient.post<{ email_hint: string }, OAuthLoginStartResponse>(
      '/api/accounts/oauth/start',
      { email_hint: emailHint },
    ),

  finishOAuthLogin: (sessionId: string, callback: string) =>
    apiClient.post<{ session_id: string; callback: string }, AccountMutationResponse>(
      '/api/accounts/oauth/finish',
      { session_id: sessionId, callback },
    ),

}
