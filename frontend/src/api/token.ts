const TOKEN_KEY = 'ai-travel-planner:access-token'

/**
 * Dispatched on `window` when the backend rejects a request with HTTP 401, so
 * the auth layer can drop its in-memory session and send the user back to the
 * access page. The token itself is already cleared by `handleUnauthorized`.
 */
export const UNAUTHORIZED_EVENT = 'ai-travel-planner:unauthorized'

/**
 * In-memory mirror of the stored token. It keeps the token usable even when
 * sessionStorage is unavailable (private mode, blocked storage), avoiding a
 * login/redirect loop where the auth state and the request layer disagree.
 */
let memoryToken: string | null = null

function storage(): Storage | null {
  if (typeof window === 'undefined') return null
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

/**
 * The access token, or null when the user has not unlocked the app.
 *
 * The token is persisted in sessionStorage, so it survives a page refresh but
 * is dropped when the browser tab/session closes (the password is then
 * required again).
 */
export function getAccessToken(): string | null {
  if (memoryToken !== null) return memoryToken
  const store = storage()
  if (!store) return null
  try {
    memoryToken = store.getItem(TOKEN_KEY)
    return memoryToken
  } catch {
    return null
  }
}

/** Persist the access token for the life of the browser tab. */
export function setAccessToken(token: string): void {
  memoryToken = token
  const store = storage()
  if (!store) return
  try {
    store.setItem(TOKEN_KEY, token)
  } catch {
    // Ignore quota/availability errors; the in-memory token still works.
  }
}

/** Forget the stored access token. */
export function clearAccessToken(): void {
  memoryToken = null
  const store = storage()
  if (!store) return
  try {
    store.removeItem(TOKEN_KEY)
  } catch {
    // Nothing else to do.
  }
}

/**
 * Authorization header for a protected request, or an empty object when no
 * token is held. Shared by the JSON and SSE transports so the scheme lives in
 * one place.
 */
export function authHeaders(): Record<string, string> {
  const token = getAccessToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

/**
 * Clear the stored token and notify the app that the session is no longer
 * valid. Safe to call from non-React code (the API layer).
 */
export function handleUnauthorized(): void {
  clearAccessToken()
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
  }
}
