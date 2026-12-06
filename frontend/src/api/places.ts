import type { CitySuggestion, PlaceDetails } from '../types/api'

import { apiRequest } from './client'

/** Maximum number of city suggestions the frontend requests (backend caps at 5). */
export const CITY_SUGGESTION_LIMIT = 5

/** Short timeout: autocomplete should fail fast rather than hang a form input. */
export const CITY_SUGGESTION_TIMEOUT_MS = 10_000

/**
 * Fetch on-demand details for a single place via
 * `GET /api/v1/places/{place_id}` (Geoapify Place Details, proxied read-only by
 * the backend).
 *
 * The backend omits fields Geoapify did not return, so absent fields are simply
 * missing from the response rather than null.
 */
export function fetchPlaceDetails(
  placeId: string,
  options: { signal?: AbortSignal } = {},
): Promise<PlaceDetails> {
  return apiRequest<PlaceDetails>(`/api/v1/places/${encodeURIComponent(placeId)}`, {
    signal: options.signal,
  })
}

/**
 * Autocomplete a city/town name via `GET /api/v1/places/cities`.
 *
 * The backend proxies Geoapify Autocomplete (`type=city`) and returns only
 * `name`, `country`, `country_code`, `latitude` and `longitude`; the Geoapify
 * API key never reaches the browser. An empty array means no matches.
 */
export function fetchCitySuggestions(
  text: string,
  options: { limit?: number; timeoutMs?: number; signal?: AbortSignal } = {},
): Promise<CitySuggestion[]> {
  const params = new URLSearchParams({ text })
  params.set('limit', String(options.limit ?? CITY_SUGGESTION_LIMIT))
  return apiRequest<CitySuggestion[]>(`/api/v1/places/cities?${params.toString()}`, {
    timeoutMs: options.timeoutMs ?? CITY_SUGGESTION_TIMEOUT_MS,
    signal: options.signal,
  })
}
