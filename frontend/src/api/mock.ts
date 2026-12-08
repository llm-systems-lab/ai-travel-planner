import type {
  CitySuggestion,
  FlightOption,
  HotelOption,
  ItineraryDay,
  Place,
  PlaceDetails,
  TravelPlan,
  TravelRequest,
  TripRecord,
  WeatherForecast,
} from '../types/api'
import type {
  StreamTripOptions,
  StreamTripResult,
  TripProgressEvent,
} from './stream'

/**
 * Local mock mode for exercising the full success flow without the backend.
 *
 * Mocks are **off by default** so the app talks to the real backend; enable them
 * only when you want to run offline. When enabled, `apiRequest` and `streamTrip`
 * resolve from the fixtures below instead of the real backend.
 *
 * Resolution order (first match wins):
 * 1. Runtime override: `?mock=1` / `?mock=0` in the URL (remembered for the tab
 *    in sessionStorage, so SPA navigation keeps honouring it), or the
 *    `mock-api` localStorage key (`"true"`/`"false"`) — no server restart needed.
 * 2. `VITE_USE_MOCKS`: `true` forces mocks on.
 * 3. Otherwise mocks are off (real backend).
 */
export function mocksEnabled(): boolean {
  const override = runtimeOverride()
  if (override !== null) return override

  return import.meta.env.VITE_USE_MOCKS === 'true'
}

const MOCK_STORAGE_KEY = 'mock-api'

function runtimeOverride(): boolean | null {
  if (typeof window === 'undefined') return null
  try {
    const query = new URLSearchParams(window.location.search).get('mock')
    if (query === '1' || query === 'true') {
      // Remember the URL choice for the tab: client-side navigation drops the
      // query string, and the access guard must keep honouring mock mode.
      window.sessionStorage.setItem(MOCK_STORAGE_KEY, 'true')
      return true
    }
    if (query === '0' || query === 'false') {
      window.sessionStorage.setItem(MOCK_STORAGE_KEY, 'false')
      return false
    }
    const session = window.sessionStorage.getItem(MOCK_STORAGE_KEY)
    if (session === 'true') return true
    if (session === 'false') return false
    const stored = window.localStorage.getItem(MOCK_STORAGE_KEY)
    if (stored === 'true') return true
    if (stored === 'false') return false
  } catch {
    return null
  }
  return null
}

const MS_PER_DAY = 86_400_000

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

function abortError(): Error {
  return new DOMException('The mock request was aborted.', 'AbortError')
}

/** Case/accent-insensitive fold, mirroring the backend's city matching. */
function fold(value: string): string {
  return value
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .trim()
    .toLowerCase()
}

const MOCK_CITIES: CitySuggestion[] = [
  { name: 'Warsaw', country: 'Poland', country_code: 'pl', latitude: 52.2297, longitude: 21.0122 },
  { name: 'Warka', country: 'Poland', country_code: 'pl', latitude: 51.7844, longitude: 21.1895 },
  {
    name: 'Lidzbark Warmiński',
    country: 'Poland',
    country_code: 'pl',
    latitude: 54.1197,
    longitude: 20.5794,
  },
  { name: 'Rome', country: 'Italy', country_code: 'it', latitude: 41.9028, longitude: 12.4964 },
  { name: 'Paris', country: 'France', country_code: 'fr', latitude: 48.8566, longitude: 2.3522 },
  { name: 'Barcelona', country: 'Spain', country_code: 'es', latitude: 41.3874, longitude: 2.1686 },
  { name: 'Berlin', country: 'Germany', country_code: 'de', latitude: 52.52, longitude: 13.405 },
  {
    name: 'New York',
    country: 'United States',
    country_code: 'us',
    latitude: 40.7128,
    longitude: -74.006,
  },
]

/** Mirror the backend's relevance filter so the mock feels realistic. */
export function mockCitySuggestions(
  text: string,
  limit: number,
): CitySuggestion[] {
  const query = fold(text)
  if (query.length < 2) return []
  return MOCK_CITIES.filter((city) => {
    const name = fold(city.name)
    return (
      name.startsWith(query) ||
      name.split(' ').some((word) => word.startsWith(query))
    )
  }).slice(0, Math.max(1, limit))
}

export function mockPlaceDetails(placeId: string): PlaceDetails {
  return {
    place_id: placeId,
    name: 'Mock place',
    category: 'tourism.sights',
    address: '1 Mock Street',
    description:
      'This place detail is generated in mock mode; no live provider was called.',
    latitude: 41.9028,
    longitude: 12.4964,
    rating: 4.5,
    website: 'https://example.com/place',
    opening_hours: 'Mo-Su 09:00-18:00',
    phone: '+00 000 000',
    email: null,
    wikipedia: null,
  }
}

function isoDatePlus(startIso: string, days: number): string {
  const base = new Date(`${startIso}T00:00:00Z`)
  if (Number.isNaN(base.getTime())) return startIso
  return new Date(base.getTime() + days * MS_PER_DAY).toISOString().slice(0, 10)
}

function tripDays(request: TravelRequest): number {
  const departure = Date.parse(`${request.departure_date}T00:00:00Z`)
  const arrival = Date.parse(`${request.return_date}T00:00:00Z`)
  if (Number.isNaN(departure) || Number.isNaN(arrival) || arrival <= departure) {
    return 1
  }
  return Math.min(Math.max(Math.round((arrival - departure) / MS_PER_DAY), 1), 7)
}

function buildMockPlan(request: TravelRequest): TravelPlan {
  const currency = request.currency ?? 'EUR'
  const nights = tripDays(request)

  const flight: FlightOption = {
    airline: 'LOT Polish Airlines',
    flight_number: 'LO 301',
    departure_airport: `${request.origin} Airport`,
    arrival_airport: `${request.destination} Airport`,
    departure_at: `${request.departure_date}T07:30:00`,
    arrival_at: `${request.departure_date}T10:15:00`,
    duration_minutes: 165,
    stops: 0,
    price: '412.50',
    currency,
    booking_url: 'https://example.com/flights/mock',
    return_airline: 'LOT Polish Airlines',
    return_flight_number: 'LO 302',
    return_departure_airport: `${request.destination} Airport`,
    return_arrival_airport: `${request.origin} Airport`,
    return_departure_at: `${request.return_date}T18:40:00`,
    return_arrival_at: `${request.return_date}T21:25:00`,
    return_duration_minutes: 165,
    return_stops: 0,
  }

  const cheaperFlight: FlightOption = {
    ...flight,
    airline: 'Ryanair',
    flight_number: 'FR 4021',
    departure_at: `${request.departure_date}T12:20:00`,
    arrival_at: `${request.departure_date}T15:10:00`,
    duration_minutes: 170,
    price: '342.00',
    return_airline: 'Ryanair',
    return_flight_number: 'FR 4022',
    return_departure_at: `${request.return_date}T16:00:00`,
    return_arrival_at: `${request.return_date}T18:50:00`,
    return_duration_minutes: 170,
  }

  const oneStopFlight: FlightOption = {
    ...flight,
    airline: 'Lufthansa',
    flight_number: 'LH 1354',
    departure_at: `${request.departure_date}T06:00:00`,
    arrival_at: `${request.departure_date}T10:20:00`,
    duration_minutes: 260,
    stops: 1,
    price: '389.00',
    return_airline: 'Lufthansa',
    return_flight_number: 'LH 1355',
    return_departure_at: `${request.return_date}T13:10:00`,
    return_arrival_at: `${request.return_date}T17:35:00`,
    return_duration_minutes: 265,
    return_stops: 1,
  }

  const premiumFlight: FlightOption = {
    ...flight,
    airline: 'Swiss',
    flight_number: 'LX 1345',
    departure_at: `${request.departure_date}T15:40:00`,
    arrival_at: `${request.departure_date}T19:05:00`,
    duration_minutes: 205,
    price: '505.00',
    return_airline: 'Swiss',
    return_flight_number: 'LX 1346',
    return_departure_at: `${request.return_date}T09:30:00`,
    return_arrival_at: `${request.return_date}T12:55:00`,
    return_duration_minutes: 205,
  }

  const hotel: HotelOption = {
    name: 'Hotel Aurora',
    address: `${request.destination} city centre`,
    rating: 4.6,
    review_count: 1280,
    hotel_class: 4,
    price_total: '400.00',
    price_per_night: (400 / nights).toFixed(2),
    currency,
    check_in_date: request.departure_date,
    check_out_date: request.return_date,
    amenities: ['Wi-Fi', 'Breakfast', 'Air conditioning'],
    images: [],
    website_url: 'https://example.com/hotels/mock',
    booking_url: 'https://example.com/hotels/mock',
    latitude: 41.9028,
    longitude: 12.4964,
    id: 'mock-hotel-aurora',
  }
  const budgetHotel: HotelOption = {
    ...hotel,
    name: 'Hotel Bellavista',
    rating: 4.3,
    hotel_class: 3,
    price_total: '310.00',
    price_per_night: (310 / nights).toFixed(2),
    id: 'mock-hotel-bellavista',
  }
  const premiumHotel: HotelOption = {
    ...hotel,
    name: 'Hotel Splendido',
    rating: 4.9,
    review_count: 2400,
    hotel_class: 5,
    price_total: '720.00',
    price_per_night: (720 / nights).toFixed(2),
    id: 'mock-hotel-splendido',
  }

  const places: Place[] = [
    {
      name: `${request.destination} Old Town`,
      category: 'tourism.sights',
      address: null,
      description: 'Historic centre with cafés, markets and viewpoints.',
      latitude: 41.9028,
      longitude: 12.4964,
      rating: 4.7,
      website: null,
      estimated_visit_duration_minutes: 120,
      source_categories: ['tourism.sights'],
      coordinates_verified: true,
      place_id: 'mock-place-1',
    },
    {
      name: `${request.destination} Cathedral`,
      category: 'tourism.sights.cathedral',
      address: null,
      description: 'Landmark cathedral with a panoramic tower.',
      latitude: 41.8956,
      longitude: 12.4823,
      rating: 4.8,
      website: 'https://example.com/cathedral',
      estimated_visit_duration_minutes: 60,
      source_categories: ['tourism.sights.cathedral'],
      coordinates_verified: true,
      place_id: 'mock-place-2',
    },
    {
      name: 'Central Market',
      category: 'catering.marketplace',
      address: null,
      description: 'Bustling market with local produce and street food.',
      latitude: 41.8871,
      longitude: 12.4923,
      rating: 4.5,
      website: null,
      estimated_visit_duration_minutes: 90,
      source_categories: ['catering.marketplace'],
      coordinates_verified: true,
      place_id: 'mock-place-3',
    },
  ]

  const weather: WeatherForecast = {
    latitude: places[0].latitude,
    longitude: places[0].longitude,
    timezone: 'Europe/Rome',
    forecast_available: true,
    days: Array.from({ length: nights }, (_, index) => ({
      date: isoDatePlus(request.departure_date, index),
      weather_code: 1,
      temperature_max: 22 + index,
      temperature_min: 14 + index,
      precipitation_probability: 10,
      precipitation_sum: 0,
      wind_speed_max: 12,
    })),
  }

  const itinerary: ItineraryDay[] = Array.from({ length: nights }, (_, index) => {
    const place = places[index % places.length]
    return {
      date: isoDatePlus(request.departure_date, index),
      title:
        index === 0
          ? `Arrival & ${request.destination} Old Town`
          : `Day ${index + 1} in ${request.destination}`,
      activities: [
        {
          time: '09:00',
          end_time: '11:00',
          name: place.name,
          category: place.category,
          meal_period: null,
          description: place.description,
          location: request.destination,
          latitude: place.latitude,
          longitude: place.longitude,
          coordinates_verified: true,
          duration_minutes: 120,
          travel_distance_km: null,
          travel_duration_minutes: null,
          estimated_cost: '20.00',
          currency,
        },
        {
          time: '13:00',
          end_time: '14:30',
          name: 'Lunch at a local trattoria',
          category: 'catering.restaurant',
          meal_period: 'lunch',
          description: null,
          location: request.destination,
          latitude: 41.9028,
          longitude: 12.4964,
          coordinates_verified: true,
          duration_minutes: 90,
          travel_distance_km: 0.6,
          travel_duration_minutes: 8,
          estimated_cost: '25.00',
          currency,
        },
      ],
    }
  })

  const hotelOptions = [hotel, budgetHotel, premiumHotel]
  const estimatedTotal = (
    Number(flight.price) + Number(hotel.price_total ?? 0)
  ).toFixed(2)

  return {
    request,
    flight_options: [flight, cheaperFlight, oneStopFlight, premiumFlight],
    hotel_options: hotelOptions,
    hotel_categories: {
      Budget: [budgetHotel],
      Comfort: [hotel],
      Premium: [premiumHotel],
    },
    weather,
    places,
    itinerary,
    estimated_total_cost: estimatedTotal,
    currency,
    selected_flight: flight,
    selected_hotel: hotel,
    ai_recommended_hotel: hotel,
    notes: [
      'Mock mode: this plan was generated locally and no live providers were called.',
    ],
  }
}

let mockLastPlan: TravelPlan | null = null

function mockTripRecord(plan: TravelPlan): TripRecord {
  const request = plan.request
  return {
    id: 'mock-trip',
    origin: request.origin,
    destination: request.destination,
    departure_date: request.departure_date,
    return_date: request.return_date,
    created_at: new Date().toISOString(),
    adults: request.adults,
    children_ages: request.children_ages ?? [],
    estimated_total_cost: plan.estimated_total_cost,
    currency: plan.currency,
    destination_latitude: plan.places[0]?.latitude ?? null,
    destination_longitude: plan.places[0]?.longitude ?? null,
    plan,
  }
}

/** Re-select a hotel on the last generated mock plan (mirrors the backend). */
function reselectMockHotel(hotelId: string): TripRecord {
  const plan = mockLastPlan
  if (!plan) throw new Error('No mock trip has been generated yet.')
  const selected = plan.hotel_options.find((hotel) => hotel.id === hotelId)
  if (!selected) throw new Error('Hotel not found in this trip.')
  const hotel_options = [
    selected,
    ...plan.hotel_options.filter((hotel) => hotel.id !== selected.id),
  ]
  const estimated_total_cost =
    plan.selected_flight && selected.price_total !== null
      ? (
          Number(plan.selected_flight.price) + Number(selected.price_total)
        ).toFixed(2)
      : plan.estimated_total_cost
  return mockTripRecord({
    ...plan,
    hotel_options,
    selected_hotel: selected,
    estimated_total_cost,
  })
}

/** Replace `apiRequest` in mock mode; only the supported paths resolve. */
export async function mockApiRequest<T>(
  path: string,
  options: { method?: string; body?: unknown; signal?: AbortSignal } = {},
): Promise<T> {
  await sleep(250)
  if (options.signal?.aborted) throw abortError()

  const url = new URL(path, 'https://mock.local')
  if (url.pathname === '/api/v1/trips') {
    // Creation returns a saved-trip record; the history list is empty in mock mode.
    if (options.method === 'POST') {
      const plan = buildMockPlan(options.body as TravelRequest)
      mockLastPlan = plan
      return mockTripRecord(plan) as T
    }
    return [] as unknown as T
  }
  if (/^\/api\/v1\/trips\/[^/]+\/hotel$/.test(url.pathname)) {
    const body = (options.body ?? {}) as { hotel_id?: string }
    return reselectMockHotel(String(body.hotel_id)) as T
  }
  if (/^\/api\/v1\/trips\/[^/]+$/.test(url.pathname)) {
    // Opening the last generated mock trip (the results page loads it by id).
    if (!mockLastPlan) throw new Error('No mock trip has been generated yet.')
    return mockTripRecord(mockLastPlan) as T
  }
  if (url.pathname === '/api/v1/places/cities') {
    const text = url.searchParams.get('text') ?? ''
    const limit = Number(url.searchParams.get('limit') ?? 5)
    return mockCitySuggestions(text, limit) as T
  }

  const placeMatch = url.pathname.match(/^\/api\/v1\/places\/(.+)$/)
  if (placeMatch) {
    return mockPlaceDetails(decodeURIComponent(placeMatch[1])) as T
  }

  throw new Error(`No mock is defined for ${path}.`)
}

const MOCK_STAGES: { stage: string; message: string }[] = [
  { stage: 'initializing', message: 'Preparing your trip…' },
  { stage: 'transport', message: 'Searching flights and hotels…' },
  { stage: 'destination', message: 'Finding places and weather…' },
  { stage: 'hotel_selection', message: 'Choosing the best options…' },
  { stage: 'itinerary', message: 'Building your itinerary…' },
  { stage: 'finalizing', message: 'Finalizing your plan…' },
]

/** Replace `streamTrip` in mock mode: emit progress, then resolve the plan. */
export async function mockStreamTrip(
  request: TravelRequest,
  options: StreamTripOptions = {},
): Promise<StreamTripResult> {
  const { onProgress, signal } = options
  const stages = [...MOCK_STAGES]
  if (request.telegram_chat_id) {
    stages.push({ stage: 'notification', message: 'Sending the plan to Telegram…' })
  }

  for (const { stage, message } of stages) {
    if (signal?.aborted) throw abortError()
    onProgress?.({ stage, status: 'started', message } satisfies TripProgressEvent)
    await sleep(400)
    if (signal?.aborted) throw abortError()
    onProgress?.({
      stage,
      status: 'completed',
      message,
    } satisfies TripProgressEvent)
  }

  const plan = buildMockPlan(request)
  mockLastPlan = plan
  return { plan, tripId: 'mock-trip' }
}
