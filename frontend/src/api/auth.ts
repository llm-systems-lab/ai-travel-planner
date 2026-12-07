import type { AccessTokenRequest, AccessTokenResponse } from '../types/api'

import { apiRequest } from './client'
import { setAccessToken } from './token'

/**
 * Exchange the shared access password for a signed Bearer JWT via
 * `POST /api/v1/auth/access`, then persist it for the browser tab.
 *
 * The request is sent without the `Authorization` header and does not trigger
 * the global 401 handling, so an incorrect password surfaces as a normal
 * `ApiError` with status 401 (rather than "session expired").
 */
export async function exchangePassword(password: string): Promise<void> {
  const body: AccessTokenRequest = { password }
  const response = await apiRequest<AccessTokenResponse>('/api/v1/auth/access', {
    method: 'POST',
    body,
    auth: false,
  })
  setAccessToken(response.access_token)
}
