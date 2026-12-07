import { Navigate, Outlet, useLocation } from 'react-router-dom'

import { mocksEnabled } from '../../api/mock'
import { useAuth } from '../../state/authStore'

/**
 * Route guard for the protected pages. Unauthenticated visitors are sent to the
 * access page, remembering where they were headed so it can return them there
 * after a successful unlock. Mock mode talks to no backend, so it bypasses the
 * guard to keep the offline flow working.
 */
export default function RequireAccess() {
  const { authenticated } = useAuth()
  const location = useLocation()

  if (mocksEnabled() || authenticated) return <Outlet />

  return (
    <Navigate
      to="/access"
      replace
      state={{ from: `${location.pathname}${location.search}` }}
    />
  )
}
