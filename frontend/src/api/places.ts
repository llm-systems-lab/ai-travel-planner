import type { PlaceDetails } from '../types/api'

import { apiRequest } from './client'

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
