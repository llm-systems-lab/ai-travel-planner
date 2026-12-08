import { Eye, EyeOff, KeyRound, Loader2, Plane } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'

import { exchangePassword } from '../../api/auth'
import { ApiError } from '../../api/client'
import { useAuth } from '../../state/authStore'

import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

const INVALID_PASSWORD_MESSAGE = 'Incorrect password. Please try again.'
const GENERIC_ERROR_MESSAGE = 'Something went wrong. Please try again.'

/**
 * Password gate shown when no access token is held. Exchanges the shared
 * password for a JWT (stored in sessionStorage) and returns the user to the
 * page they were trying to reach, or the home page.
 */
export default function AccessPage() {
  const navigate = useNavigate()
  const location = useLocation()
  const { markAuthenticated } = useAuth()

  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const from = (location.state as { from?: string } | null)?.from ?? '/'

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (isSubmitting || password.length === 0) return

    setError(null)
    setIsSubmitting(true)
    try {
      await exchangePassword(password)
      markAuthenticated()
      navigate(from, { replace: true })
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 401
          ? INVALID_PASSWORD_MESSAGE
          : err instanceof ApiError
            ? err.message
            : GENERIC_ERROR_MESSAGE,
      )
      setIsSubmitting(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-[#f1f6fd] px-4 py-16 text-foreground">
      <Card className="flex w-full max-w-md flex-col gap-6 rounded-3xl border-0 bg-white p-8 shadow-2xl shadow-slate-900/10 ring-1 ring-slate-200/70">
        <div className="flex flex-col items-center gap-3 text-center">
          <span className="flex size-14 items-center justify-center rounded-full bg-blue-50 text-blue-600">
            <Plane className="size-7" />
          </span>
          <div className="flex flex-col gap-1">
            <h1 className="text-xl font-bold tracking-tight text-slate-900">
              Enter access password
            </h1>
            <p className="text-sm text-muted-foreground">
              This travel planner is password-protected. Enter the shared
              password to continue.
            </p>
          </div>
        </div>

        <form className="flex flex-col gap-4" onSubmit={onSubmit} noValidate>
          <div className="grid gap-2">
            <Label htmlFor="access-password">Password</Label>
            <div className="relative">
              <KeyRound className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                id="access-password"
                type={showPassword ? 'text' : 'password'}
                value={password}
                placeholder="Shared access password"
                autoComplete="current-password"
                autoFocus
                disabled={isSubmitting}
                aria-invalid={error !== null}
                className="h-11 pl-9 pr-11"
                onChange={(event) => setPassword(event.target.value)}
              />
              <button
                type="button"
                onClick={() => setShowPassword((current) => !current)}
                disabled={isSubmitting}
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                className="absolute right-1 top-1/2 flex size-9 -translate-y-1/2 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:text-foreground disabled:opacity-50"
              >
                {showPassword ? (
                  <EyeOff className="size-4" />
                ) : (
                  <Eye className="size-4" />
                )}
              </button>
            </div>
          </div>

          {error ? (
            <p
              role="alert"
              className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive"
            >
              {error}
            </p>
          ) : null}

          <Button
            type="submit"
            size="lg"
            disabled={isSubmitting || password.length === 0}
            className="h-11 w-full text-base shadow-lg shadow-primary/25"
          >
            {isSubmitting ? (
              <>
                <Loader2 className="size-4 animate-spin" />
                Unlocking…
              </>
            ) : (
              'Unlock'
            )}
          </Button>
        </form>
      </Card>
    </div>
  )
}
