import type { ReactNode } from 'react'
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from 'react'

import { UNAUTHORIZED_EVENT, getAccessToken } from '../api/token'
import { ensureClientId } from '../api/clientId'

interface AuthContextValue {
  /** Whether a (possibly expired) access token is currently held. */
  authenticated: boolean
  /** Record a successful password exchange and unlock protected routes. */
  markAuthenticated: () => void
}

const AuthContext = createContext<AuthContextValue | null>(null)

/**
 * Tracks whether the browser holds an access token.
 *
 * The token itself lives in sessionStorage (see `api/token`), so it survives a
 * refresh but not closing the tab. A global 401, dispatched by the API layer,
 * flips this back to unauthenticated so the route guard returns the user to the
 * access page. No password or secret is held in the bundle.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [authenticated, setAuthenticated] = useState(
    () => getAccessToken() !== null,
  )

  useEffect(() => {
    const onUnauthorized = () => setAuthenticated(false)
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
  }, [])

  // Once unlocked (fresh login or a pre-existing token), make sure the browser
  // has a stable visitor id for trip requests; it is created only if missing.
  useEffect(() => {
    if (authenticated) ensureClientId()
  }, [authenticated])

  const markAuthenticated = useCallback(() => setAuthenticated(true), [])

  const value = useMemo<AuthContextValue>(
    () => ({ authenticated, markAuthenticated }),
    [authenticated, markAuthenticated],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return context
}
