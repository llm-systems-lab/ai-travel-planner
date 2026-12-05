import type { Place, PlaceDetails } from '../../types/api'
import { fetchPlaceDetails } from '../../api/places'

/** Where the details shown in the dialog came from. */
export type PlaceDetailSource = 'remote' | 'plan'

/**
 * Details for a place as rendered by the dialog. Combines the fields from the
 * trip plan (always available) with any additional fields fetched from the
 * backend on demand.
 */
export interface PlaceDetailView {
  name: string
  category: string | null
  address: string | null
  description: string | null
  latitude: number | null
  longitude: number | null
  rating: number | null
  website: string | null
  openingHours: string | null
  phone: string | null
  email: string | null
  wikipedia: string | null
  estimatedVisitDurationMinutes: number | null
  coordinatesVerified: boolean
  sourceCategories: string[]
  source: PlaceDetailSource
  /** Set when a details fetch was attempted but could not be completed. */
  notice: string | null
}

const FETCH_FAILED_NOTICE =
  'Additional details could not be loaded right now. Showing what is already available.'

/** Stable identity for a place within the current plan/session. */
export function placeKey(place: Place): string {
  if (place.place_id) return place.place_id
  return `${place.name}|${place.latitude.toFixed(5)}|${place.longitude.toFixed(5)}`
}

const cache = new Map<string, PlaceDetailView>()

function merge(place: Place, remote: PlaceDetails | null): PlaceDetailView {
  return {
    name: remote?.name ?? place.name,
    category: remote?.category ?? place.category ?? null,
    address: remote?.address ?? place.address ?? null,
    description: remote?.description ?? place.description ?? null,
    latitude: remote?.latitude ?? place.latitude ?? null,
    longitude: remote?.longitude ?? place.longitude ?? null,
    rating: remote?.rating ?? place.rating ?? null,
    website: remote?.website ?? place.website ?? null,
    openingHours: remote?.opening_hours ?? null,
    phone: remote?.phone ?? null,
    email: remote?.email ?? null,
    wikipedia: remote?.wikipedia ?? null,
    estimatedVisitDurationMinutes: place.estimated_visit_duration_minutes,
    coordinatesVerified:
      place.coordinates_verified ||
      (remote?.latitude != null && remote?.longitude != null),
    sourceCategories: place.source_categories ?? [],
    source: remote ? 'remote' : 'plan',
    notice: null,
  }
}

/**
 * Resolve details for a place, fetching from the backend on demand.
 *
 * When the place has a Geoapify `place_id`, details are fetched from
 * `GET /api/v1/places/{place_id}`; otherwise only the trip-plan fields are used.
 * The result is cached per place identity for the session, so opening the same
 * place again never repeats the request. A failed fetch falls back to the
 * trip-plan fields (with a notice) instead of leaving the dialog empty.
 */
export async function getPlaceDetails(
  place: Place,
  options: { signal?: AbortSignal } = {},
): Promise<PlaceDetailView> {
  const key = placeKey(place)
  const cached = cache.get(key)
  if (cached) return cached

  if (!place.place_id) {
    const view = merge(place, null)
    cache.set(key, view)
    return view
  }

  let remote: PlaceDetails | null = null
  let notice: string | null = null
  try {
    remote = await fetchPlaceDetails(place.place_id, { signal: options.signal })
  } catch {
    notice = FETCH_FAILED_NOTICE
  }

  const view = { ...merge(place, remote), notice }
  cache.set(key, view)
  return view
}
