import type { Place } from '../../types/api'

/** Stable identity for a place within the current plan/session. */
export function placeKey(place: Place): string {
  return `${place.name}|${place.latitude.toFixed(5)}|${place.longitude.toFixed(5)}`
}

const cache = new Map<string, Place>()

/**
 * Resolve the full details for a place for the current session.
 *
 * The place payload the backend already returned in the trip plan is the source
 * of truth. Results are cached by place identity, so opening the same place
 * again never repeats the work; the async signature lets the dialog show a
 * loading state and handle failures gracefully.
 *
 * NOTE: the backend exposes no dedicated place-details endpoint (only
 * `/health`, `/api/v1/trips` and `/api/v1/trips/stream`), and changing the
 * backend is out of scope, so no extra network request is made. If such an
 * endpoint is added later, this is the single place to perform that request.
 */
export async function getPlaceDetails(place: Place): Promise<Place> {
  const key = placeKey(place)
  const cached = cache.get(key)
  if (cached) return cached

  // Yield once so a consumer can render a loading state while resolving.
  await Promise.resolve()
  cache.set(key, place)
  return place
}
