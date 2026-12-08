// TypeScript mirrors of the backend Pydantic schemas
// (src/travel_agent/schemas.py). Pydantic serializes ``Decimal`` fields as
// JSON strings, so every price/cost field is typed as ``string``.

export type TravelPace = 'relaxed' | 'moderate' | 'packed'
export type MealPeriod = 'breakfast' | 'lunch' | 'dinner'
/** Backend hotel presentation categories (`TravelPlan.hotel_categories`). */
export type HotelCategory = 'Budget' | 'Comfort' | 'Premium'

/**
 * Request/response for `POST /api/v1/auth/access`, which exchanges the shared
 * access password for a short-lived Bearer JWT (`expires_in` is in seconds).
 */
export interface AccessTokenRequest {
  password: string
}

export interface AccessTokenResponse {
  access_token: string
  token_type: string
  expires_in: number
}

/**
 * Request body for `POST /api/v1/trips`.
 *
 * `telegram_chat_id` is optional; when set, the backend also delivers the
 * finished plan to that Telegram chat (in addition to returning it here).
 */
export interface TravelRequest {
  origin: string
  destination: string
  /** ISO date, e.g. "2026-12-15". */
  departure_date: string
  /** ISO date; must be later than `departure_date`. */
  return_date: string
  adults: number
  children_ages?: number[]
  total_budget?: number | null
  currency?: string
  interests?: string[]
  travel_pace?: TravelPace
  hotel_preferences?: string[]
  additional_notes?: string | null
  /** Telegram chat id to also receive the plan; null/omitted to skip. */
  telegram_chat_id?: string | null
}

/** One leg of a flight direction (a single departure/arrival pair). */
export interface FlightSegment {
  airline: string | null
  flight_number: string | null
  departure_airport: string | null
  arrival_airport: string | null
  /** ISO datetime. */
  departure_at: string | null
  /** ISO datetime. */
  arrival_at: string | null
  duration_minutes: number | null
}

export interface FlightOption {
  airline: string
  flight_number: string | null
  departure_airport: string
  arrival_airport: string
  /** ISO datetime. */
  departure_at: string
  /** ISO datetime. */
  arrival_at: string
  duration_minutes: number
  stops: number
  /** Whole round-trip itinerary price (Decimal serialized as a string). */
  price: string
  currency: string
  booking_url: string | null
  /**
   * Individual legs of the outbound direction, in order. Absent on plans saved
   * before the backend exposed segments, so consumers must tolerate `undefined`.
   */
  segments?: FlightSegment[]
  return_airline: string | null
  return_flight_number: string | null
  return_departure_airport: string | null
  return_arrival_airport: string | null
  return_departure_at: string | null
  return_arrival_at: string | null
  return_duration_minutes: number | null
  return_stops: number | null
  /**
   * Individual legs of the return direction, in order. Absent on plans saved
   * before the backend exposed segments.
   */
  return_segments?: FlightSegment[]
}

export interface HotelOption {
  name: string
  address: string | null
  rating: number | null
  review_count: number | null
  hotel_class: number | null
  /** Decimal serialized as a string. */
  price_total: string | null
  /** Decimal serialized as a string. */
  price_per_night: string | null
  currency: string | null
  /** ISO date. */
  check_in_date: string
  /** ISO date. */
  check_out_date: string
  amenities: string[]
  /** Verified absolute photo URLs; empty when the provider returned none. */
  images: string[]
  website_url: string | null
  booking_url: string | null
  latitude: number | null
  longitude: number | null
  /** Stable, content-derived id; used to re-select this hotel in a saved trip. */
  id: string
}

export interface Place {
  name: string
  category: string
  address: string | null
  description: string | null
  latitude: number
  longitude: number
  rating: number | null
  website: string | null
  estimated_visit_duration_minutes: number | null
  source_categories: string[] | null
  coordinates_verified: boolean
  /** Geoapify place id; null when the provider did not return one. */
  place_id: string | null
}

/**
 * Response of `GET /api/v1/places/{place_id}` (Geoapify Place Details).
 *
 * Only the fields Geoapify actually returned are present; absent fields are
 * omitted by the backend, so every field is optional.
 */
export interface PlaceDetails {
  place_id: string
  name?: string | null
  category?: string | null
  address?: string | null
  description?: string | null
  latitude?: number | null
  longitude?: number | null
  rating?: number | null
  website?: string | null
  opening_hours?: string | null
  phone?: string | null
  email?: string | null
  wikipedia?: string | null
}

/**
 * A city/town autocomplete suggestion from `GET /api/v1/places/cities`.
 *
 * The backend returns only these fields (Geoapify's raw payload is never
 * exposed); `country_code` is the provider's ISO code (lowercase).
 */
export interface CitySuggestion {
  name: string
  country: string
  country_code: string
  latitude: number
  longitude: number
}

export interface DailyWeather {
  /** ISO date. */
  date: string
  weather_code: number | null
  temperature_max: number | null
  temperature_min: number | null
  precipitation_probability: number | null
  precipitation_sum: number | null
  wind_speed_max: number | null
}

export interface WeatherForecast {
  latitude: number
  longitude: number
  timezone: string
  forecast_available: boolean
  days: DailyWeather[]
}

export interface ItineraryActivity {
  time: string | null
  end_time: string | null
  name: string
  category: string
  meal_period: MealPeriod | null
  description: string | null
  location: string | null
  latitude: number | null
  longitude: number | null
  coordinates_verified: boolean
  duration_minutes: number | null
  travel_distance_km: number | null
  travel_duration_minutes: number | null
  /** Decimal serialized as a string. */
  estimated_cost: string | null
  currency: string | null
}

export interface ItineraryDay {
  /** ISO date. */
  date: string
  title: string
  activities: ItineraryActivity[]
}

export interface TravelPlan {
  request: TravelRequest
  flight_options: FlightOption[]
  hotel_options: HotelOption[]
  /**
   * Backend grouping of the same `hotel_options` into presentation categories
   * (all three keys present). Absent on plans saved before the backend exposed
   * it, so consumers must tolerate `undefined`.
   */
  hotel_categories?: Record<HotelCategory, HotelOption[]>
  weather: WeatherForecast | null
  places: Place[]
  itinerary: ItineraryDay[]
  /** Decimal serialized as a string, or null when it cannot be computed. */
  estimated_total_cost: string | null
  currency: string
  selected_flight: FlightOption | null
  selected_hotel: HotelOption | null
  /**
   * The hotel the backend recommended when the plan was generated. It is fixed
   * and does not change when the user re-selects a hotel, so the badge derived
   * from it stays on the originally recommended option. Absent on plans saved
   * before the backend exposed it; consumers fall back to `selected_hotel`.
   */
  ai_recommended_hotel?: HotelOption | null
  notes: string[]
}

/**
 * A saved trip without its full plan, from `GET /api/v1/trips` (backend
 * `TripSummary`). Trips are scoped to the `X-Client-ID` visitor id.
 */
export interface TripSummary {
  id: string
  origin: string
  destination: string
  /** ISO date, e.g. "2026-12-15". */
  departure_date: string
  /** ISO date. */
  return_date: string
  /** ISO datetime the trip was saved. */
  created_at: string
  adults: number
  children_ages: number[]
  /** Decimal serialized as a string, or null when it could not be computed. */
  estimated_total_cost: string | null
  currency: string
  /** Destination centre for a map preview; null when unverified/unavailable. */
  destination_latitude: number | null
  destination_longitude: number | null
}

/** A saved trip including its full plan, from `GET /api/v1/trips/{id}`. */
export interface TripRecord extends TripSummary {
  plan: TravelPlan
}

export interface ValidationIssue {
  loc: (string | number)[]
  msg: string
  type: string
}

export interface ValidationErrorResponse {
  detail: ValidationIssue[]
}
