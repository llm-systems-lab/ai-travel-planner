import type { ReactNode } from 'react'
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from 'react'

import { EMPTY_TRIP_FORM } from '../features/trip/schema'
import type { TripFormValues } from '../features/trip/schema'
import type { TravelPlan } from '../types/api'

const SESSION_KEY = 'ai-travel-planner:trip-session'

interface TripSession {
  /** The generated plan, or null when none has been produced yet. */
  plan: TravelPlan | null
  /** User-selected flight index (null = fall back to the AI recommendation). */
  flightIndex: number | null
  /** User-selected hotel index (null = fall back to the AI recommendation). */
  hotelIndex: number | null
  /** Last submitted form values, kept so the form repopulates on return. */
  formValues: TripFormValues
  /**
   * Trip id that the in-memory `plan` was freshly generated for in this session
   * (set from the SSE `completed` event). Transient and intentionally never
   * persisted, so a full reload clears it and the results route re-fetches the
   * saved plan from the backend. `null` means the plan (if any) came from a
   * backend GET, not this session's generation.
   */
  generatedTripId: string | null
}

interface TripContextValue extends TripSession {
  /** Load a plan fetched from the backend (clears the freshly-generated marker). */
  setPlan: (plan: TravelPlan) => void
  /** Store the plan produced by a streaming generation, tagged with its trip id. */
  setGeneratedPlan: (plan: TravelPlan, tripId: string | null) => void
  /** Clear the transient freshly-generated marker (e.g. when opening History). */
  clearGeneratedPlan: () => void
  /**
   * Replace the plan after a saved-trip hotel re-selection without resetting the
   * flight selection. `hotelIndex` is cleared so the server-selected hotel (now
   * the plan's `selected_hotel`) shows as selected.
   */
  updatePlan: (plan: TravelPlan) => void
  setFlightIndex: (index: number) => void
  setHotelIndex: (index: number) => void
  setFormValues: (values: TripFormValues) => void
}

const TripContext = createContext<TripContextValue | null>(null)

const EMPTY_SESSION: TripSession = {
  plan: null,
  flightIndex: null,
  hotelIndex: null,
  formValues: EMPTY_TRIP_FORM,
  generatedTripId: null,
}

function storage(): Storage | null {
  if (typeof window === 'undefined') return null
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

function loadSession(): TripSession {
  const store = storage()
  if (!store) return EMPTY_SESSION
  try {
    const raw = store.getItem(SESSION_KEY)
    if (!raw) return EMPTY_SESSION
    const parsed = JSON.parse(raw) as Partial<TripSession>
    return {
      plan: parsed.plan ?? null,
      flightIndex: parsed.flightIndex ?? null,
      hotelIndex: parsed.hotelIndex ?? null,
      // The form is intentionally not restored on a full reload: a fresh visit
      // starts with an empty form. In-app navigation still repopulates it from
      // the in-memory session.
      formValues: EMPTY_TRIP_FORM,
      // Never restored: a reload must re-fetch the saved plan via GET rather
      // than reuse a stale in-memory marker.
      generatedTripId: null,
    }
  } catch {
    return EMPTY_SESSION
  }
}

/**
 * Holds the generated plan, the flight/hotel selections and the last submitted
 * form values so the form and results routes can share them. The plan and
 * selections are mirrored to sessionStorage so a refresh on the results route
 * keeps the current trip; the form values are intentionally not persisted, so a
 * full reload starts with an empty form. No backend or permanent storage is
 * involved.
 */
export function TripProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<TripSession>(loadSession)

  useEffect(() => {
    const store = storage()
    if (!store) return
    try {
      // Only the plan and selections are persisted. The form values stay in
      // memory (so in-app navigation repopulates the form) but are not restored
      // after a full reload, which starts with an empty form.
      store.setItem(
        SESSION_KEY,
        JSON.stringify({
          plan: session.plan,
          flightIndex: session.flightIndex,
          hotelIndex: session.hotelIndex,
        }),
      )
    } catch {
      // Ignore quota/availability errors; state is still kept in memory.
    }
  }, [session])

  const setPlan = useCallback((plan: TravelPlan) => {
    setSession((current) => ({
      ...current,
      plan,
      flightIndex: null,
      hotelIndex: null,
      // A GET-loaded plan is not this session's fresh generation.
      generatedTripId: null,
    }))
  }, [])

  const setGeneratedPlan = useCallback(
    (plan: TravelPlan, tripId: string | null) => {
      setSession((current) => ({
        ...current,
        plan,
        flightIndex: null,
        hotelIndex: null,
        generatedTripId: tripId,
      }))
    },
    [],
  )

  const clearGeneratedPlan = useCallback(() => {
    setSession((current) => ({ ...current, generatedTripId: null }))
  }, [])

  const updatePlan = useCallback((plan: TravelPlan) => {
    // Keep the flight selection; clear the hotel override so the plan's own
    // `selected_hotel` (updated by the backend) becomes the shown selection.
    setSession((current) => ({ ...current, plan, hotelIndex: null }))
  }, [])

  const setFlightIndex = useCallback((flightIndex: number) => {
    setSession((current) => ({ ...current, flightIndex }))
  }, [])

  const setHotelIndex = useCallback((hotelIndex: number) => {
    setSession((current) => ({ ...current, hotelIndex }))
  }, [])

  const setFormValues = useCallback((formValues: TripFormValues) => {
    setSession((current) => ({ ...current, formValues }))
  }, [])

  const value = useMemo<TripContextValue>(
    () => ({
      ...session,
      setPlan,
      setGeneratedPlan,
      clearGeneratedPlan,
      updatePlan,
      setFlightIndex,
      setHotelIndex,
      setFormValues,
    }),
    [
      session,
      setPlan,
      setGeneratedPlan,
      clearGeneratedPlan,
      updatePlan,
      setFlightIndex,
      setHotelIndex,
      setFormValues,
    ],
  )

  return <TripContext.Provider value={value}>{children}</TripContext.Provider>
}

export function useTrip(): TripContextValue {
  const context = useContext(TripContext)
  if (!context) {
    throw new Error('useTrip must be used within a TripProvider')
  }
  return context
}
