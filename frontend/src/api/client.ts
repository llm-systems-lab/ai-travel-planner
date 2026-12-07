import type { ValidationErrorResponse, ValidationIssue } from '../types/api'

import { mockApiRequest, mocksEnabled } from './mock'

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

interface RequestOptions {
  method?: 'GET' | 'POST'
  body?: unknown
  timeoutMs?: number
  signal?: AbortSignal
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

/** Perform a JSON request against the backend and normalize its errors. */
export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  if (mocksEnabled()) {
    return mockApiRequest<T>(path, { signal: options.signal })
  }

  if (!baseUrl) {
    throw new ApiError(
      'VITE_API_BASE_URL is not configured. Copy frontend/.env.example to frontend/.env.',
    )
  }

  const { method = 'GET', body, timeoutMs = DEFAULT_TIMEOUT_MS, signal } = options
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  const forwardAbort = () => controller.abort()
  signal?.addEventListener('abort', forwardAbort)

  let response: Response
  try {
    response = await fetch(`${baseUrl}${path}`, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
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

  const text = await response.text()
  const data = text ? safeJson(text) : null

  if (response.ok) {
    if (data === null) {
      throw new ApiError('The backend returned an invalid JSON response.', {
        status: response.status,
      })
    }
    return data as T
  }

  throw errorFromResponse(response.status, text)
}
