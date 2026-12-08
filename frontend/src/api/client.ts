import type { ValidationErrorResponse, ValidationIssue } from '../types/api'

import { mockApiRequest, mocksEnabled } from './mock'
import { clientHeaders } from './clientId'
import { authHeaders, handleUnauthorized } from './token'

/**
 * Generous default timeout: the backend runs the whole agent synchronously and
 * Render's free tier cold-starts, so a plan request can take several minutes
 * (a verified real run took ~4 minutes).
 */
export const DEFAULT_TIMEOUT_MS = 300_000

/**
 * Timeout for trip generation (`POST /api/v1/trips`). The workflow runs
 * synchronously for several minutes, so this adds headroom for Render
 * cold starts and network overhead on top of the ~4.7 minute graph run.
 * Every other request keeps `DEFAULT_TIMEOUT_MS`.
 */
export const TRIP_TIMEOUT_MS = 420_000

const baseUrl = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '')

/** The configured backend base URL (no trailing slash), or '' when unset. */
export function apiBaseUrl(): string {
  return baseUrl
}

export class ApiError extends Error {
  readonly status: number | null
  readonly detail: string | null

  constructor(
    message: string,
    options: { status?: number | null; detail?: string | null } = {},
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = options.status ?? null
    this.detail = options.detail ?? null
  }
}

/** The backend could not be reached (offline, DNS, CORS, ...). */
export class ApiNetworkError extends ApiError {
  constructor(
    message = 'Could not reach the backend. Check your connection and VITE_API_BASE_URL.',
  ) {
    super(message)
    this.name = 'ApiNetworkError'
  }
}

/** The request exceeded `DEFAULT_TIMEOUT_MS` (e.g. a cold start or slow run). */
export class ApiTimeoutError extends ApiError {
  constructor(
    message = 'The request timed out. The backend may be starting up; please try again.',
  ) {
    super(message)
    this.name = 'ApiTimeoutError'
  }
}

/** The backend rejected the request with HTTP 422 (validation error). */
export class ApiValidationError extends ApiError {
  readonly issues: ValidationIssue[]

  constructor(issues: ValidationIssue[]) {
    super('The request was rejected by the server.', { status: 422 })
    this.name = 'ApiValidationError'
    this.issues = issues
  }
}

/**
 * The backend rejected the request with HTTP 401 (missing/expired token, or an
 * invalid password on the access endpoint). For authenticated requests the
 * stored token is cleared and the app is notified to return to the access page.
 */
export class ApiUnauthorizedError extends ApiError {
  constructor(
    message = 'Your access session has expired. Please unlock again.',
  ) {
    super(message, { status: 401 })
    this.name = 'ApiUnauthorizedError'
  }
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'DELETE'
  body?: unknown
  timeoutMs?: number
  signal?: AbortSignal
  /**
   * Whether this request needs the Bearer token. When true (default) the stored
   * access token is attached and a 401 clears it and redirects to the access
   * page. Set false for the public access endpoint so its 401 means
   * "incorrect password" instead of "session expired".
   */
  auth?: boolean
}

function safeJson(text: string): unknown {
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

function isValidationBody(value: unknown): value is ValidationErrorResponse {
  return (
    typeof value === 'object' &&
    value !== null &&
    Array.isArray((value as { detail?: unknown }).detail)
  )
}

function isDetailBody(value: unknown): value is { detail: string } {
  return (
    typeof value === 'object' &&
    value !== null &&
    typeof (value as { detail?: unknown }).detail === 'string'
  )
}

/** Normalize a non-OK response body into the appropriate API error. */
export function errorFromResponse(status: number, text: string): ApiError {
  const data = text ? safeJson(text) : null
  if (status === 422 && isValidationBody(data)) {
    return new ApiValidationError(data.detail)
  }
  const detail = isDetailBody(data) ? data.detail : null
  return new ApiError(detail ?? `Request failed with status ${status}.`, {
    status,
    detail,
  })
}

/**
 * Translate an HTTP 401 into an `ApiUnauthorizedError`, clearing the stored
 * token and notifying the app so the route guard returns to the access page.
 * When `auth` is false (the public access endpoint) the credential is left
 * intact. No-op for any other status. Shared by both transports.
 */
export function throwIfUnauthorized(
  status: number,
  options: { auth?: boolean } = {},
): void {
  if (status !== 401) return
  if (options.auth ?? true) handleUnauthorized()
  throw new ApiUnauthorizedError()
}

/** Perform a JSON request against the backend and normalize its errors. */
export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  if (mocksEnabled()) {
    return mockApiRequest<T>(path, {
      method: options.method,
      body: options.body,
      signal: options.signal,
    })
  }

  if (!baseUrl) {
    throw new ApiError(
      'VITE_API_BASE_URL is not configured. Copy frontend/.env.example to frontend/.env.',
    )
  }

  const { method = 'GET', body, timeoutMs = DEFAULT_TIMEOUT_MS, signal, auth = true } =
    options
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  const forwardAbort = () => controller.abort()
  signal?.addEventListener('abort', forwardAbort)

  const headers: Record<string, string> = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (auth) Object.assign(headers, authHeaders())
  Object.assign(headers, clientHeaders())

  let response: Response
  try {
    response = await fetch(`${baseUrl}${path}`, {
      method,
      headers: Object.keys(headers).length > 0 ? headers : undefined,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
    })
  } catch (error) {
    if (signal?.aborted) throw error
    if (controller.signal.aborted) throw new ApiTimeoutError()
    throw new ApiNetworkError()
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', forwardAbort)
  }

  throwIfUnauthorized(response.status, { auth })

  const text = await response.text()
  const data = text ? safeJson(text) : null

  if (response.ok) {
    if (data === null) {
      // Empty body is valid for void responses such as `204 No Content`.
      if (text.trim().length === 0) return undefined as T
      throw new ApiError('The backend returned an invalid JSON response.', {
        status: response.status,
      })
    }
    return data as T
  }

  throw errorFromResponse(response.status, text)
}
