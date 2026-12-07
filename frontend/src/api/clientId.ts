const CLIENT_ID_KEY = 'ai-travel-planner:client-id'

/** Canonical UUID v4 (or any version) string shape, case-insensitive. */
const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/**
 * In-memory mirror so the id still works when localStorage is unavailable
 * (private mode / blocked storage); it is regenerated on the next session.
 */
let memoryClientId: string | null = null

function storage(): Storage | null {
  if (typeof window === 'undefined') return null
  try {
    return window.localStorage
  } catch {
    return null
  }
}

/** Return a freshly generated UUID, preferring the platform generator. */
function generateId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  // Fallback for non-secure contexts; only used if crypto.randomUUID is absent.
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (char) => {
    const random = (Math.random() * 16) | 0
    const value = char === 'x' ? random : (random & 0x3) | 0x8
    return value.toString(16)
  })
}

/**
 * The visitor's client id, or null when none has been generated yet. A stored
 * value that is not a valid UUID is treated as absent.
 */
export function getClientId(): string | null {
  if (memoryClientId) return memoryClientId
  const store = storage()
  if (!store) return null
  try {
    const stored = store.getItem(CLIENT_ID_KEY)
    if (stored && UUID_PATTERN.test(stored)) {
      memoryClientId = stored
      return stored
    }
  } catch {
    return null
  }
  return null
}

/**
 * Return the client id, generating and persisting one on first use. Persisted
 * in localStorage so it is reused across sessions (unlike the session token).
 */
export function ensureClientId(): string {
  const existing = getClientId()
  if (existing) return existing

  const id = generateId()
  memoryClientId = id
  const store = storage()
  if (store) {
    try {
      store.setItem(CLIENT_ID_KEY, id)
    } catch {
      // Ignore quota/availability errors; the in-memory id still works.
    }
  }
  return id
}

/**
 * `X-Client-ID` header for trip requests, or an empty object before the id has
 * been generated (i.e. before the first successful access login).
 */
export function clientHeaders(): Record<string, string> {
  const id = getClientId()
  return id ? { 'X-Client-ID': id } : {}
}
