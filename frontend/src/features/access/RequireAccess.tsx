import { Navigate, Outlet, useLocation } from 'react-router-dom'

import { useAuth } from '../../state/authStore'

/**
 * Route guard for the protected pages. Unauthenticated visitors are sent to the
 * access page, remembering where they were headed so it can return them there
 * after a successful unlock.
 */
export default function RequireAccess() {
  const { authenticated } = useAuth()
  const location = useLocation()

  if (authenticated) return <Outlet />

  return (
    <Navigate
      to="/access"
      replace
      state={{ from: `${location.pathname}${location.search}` }}
    />
  )
}
