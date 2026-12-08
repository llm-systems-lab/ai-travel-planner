import { z } from 'zod'

import type { TravelRequest } from '../../types/api'

// Mirrors TravelRequest.MAX_TRIP_DAYS on the backend.
const MAX_TRIP_DAYS = 90
const MS_PER_DAY = 86_400_000

const childAgeSchema = z.object({
  age: z
    .string()
    .trim()
    .min(1, 'Enter an age.')
    .regex(/^\d+$/, 'Age must be a whole number.')
    .refine((value) => Number(value) <= 17, 'Age must be between 0 and 17.'),
})

/**
 * A city chosen from the autocomplete suggestions. The backend `TravelRequest`
 * only accepts `origin`/`destination` strings, so these structured values are
 * kept in the form (name/country/coordinates) and mapped to the request
 * contract on submit.
 */
const selectedCitySchema = z.object({
  name: z.string(),
  country: z.string(),
  country_code: z.string(),
  latitude: z.number(),
  longitude: z.number(),
})

export type SelectedCity = z.infer<typeof selectedCitySchema>

/** Label shown for a selected city and sent as the backend origin/destination. */
export function cityLabel(city: Pick<SelectedCity, 'name' | 'country'>): string {
  return city.country ? `${city.name}, ${city.country}` : city.name
}

function requiredDate(label: string) {
  return z
    .string()
    .min(1, `${label} is required.`)
    .refine((value) => !Number.isNaN(Date.parse(value)), `${label} is invalid.`)
}

/**
 * Form schema mirroring the backend `TravelRequest` validation rules.
 * Children are stored as `{ age }` rows so `useFieldArray` can manage them;
 * ages are validated as whole numbers 0–17 and converted to numbers on submit.
 */
export const tripFormSchema = z
  .object({
    origin: z.string().trim().min(1, 'Origin is required.'),
    destination: z.string().trim().min(1, 'Destination is required.'),
    origin_city: selectedCitySchema.nullable(),
    destination_city: selectedCitySchema.nullable(),
    departure_date: requiredDate('Departure date'),
    return_date: requiredDate('Return date'),
    adults: z.number().int().min(1, 'At least one adult is required.'),
    children_ages: z.array(childAgeSchema),
    total_budget: z
      .string()
      .trim()
      .refine(
        (value) =>
          value === '' || (Number.isFinite(Number(value)) && Number(value) > 0),
        'Budget must be greater than 0.',
      ),
    currency: z
      .string()
      .trim()
      .regex(/^[A-Z]{3}$/, 'Currency must be a 3-letter code, e.g. EUR.'),
    travel_pace: z.enum(['relaxed', 'moderate', 'packed']),
    hotel_preferences: z.string(),
    additional_notes: z.string(),
    telegram_chat_id: z
      .string()
      .trim()
      .refine(
        (value) =>
          value === '' ||
          z.coerce.number().int().finite().safeParse(value).success,
        'Enter a numeric chat ID (e.g. 123456789).',
      ),
  })
  .superRefine((values, ctx) => {
    const origin = values.origin.trim().toLowerCase()
    const destination = values.destination.trim().toLowerCase()
    if (origin && destination && origin === destination) {
      ctx.addIssue({
        code: 'custom',
        path: ['destination'],
        message: 'Destination must be different from origin.',
      })
    }

    // Origin/destination must be a city chosen from the suggestions, not free
    // text. The empty-text case is already reported by the field's required
    // rule, so only add the selection error once some text is present.
    if (values.origin.trim() && !values.origin_city) {
      ctx.addIssue({
        code: 'custom',
        path: ['origin'],
        message: 'Select a city from the suggestions.',
      })
    }
    if (values.destination.trim() && !values.destination_city) {
      ctx.addIssue({
        code: 'custom',
        path: ['destination'],
        message: 'Select a city from the suggestions.',
      })
    }

    const departure = Date.parse(values.departure_date)
    const arrival = Date.parse(values.return_date)
    if (Number.isNaN(departure) || Number.isNaN(arrival)) return

    if (arrival <= departure) {
      ctx.addIssue({
        code: 'custom',
        path: ['return_date'],
        message: 'Return date must be after the departure date.',
      })
      return
    }
    if (Math.round((arrival - departure) / MS_PER_DAY) > MAX_TRIP_DAYS) {
      ctx.addIssue({
        code: 'custom',
        path: ['return_date'],
        message: `Trips longer than ${MAX_TRIP_DAYS} days are not supported.`,
      })
    }
  })

export type TripFormValues = z.infer<typeof tripFormSchema>

export const EMPTY_TRIP_FORM: TripFormValues = {
  origin: '',
  destination: '',
  origin_city: null,
  destination_city: null,
  departure_date: '',
  return_date: '',
  adults: 1,
  children_ages: [],
  total_budget: '',
  currency: 'EUR',
  travel_pace: 'moderate',
  hotel_preferences: 'none',
  additional_notes: '',
  telegram_chat_id: '',
}

function preferenceList(value: string): string[] {
  const trimmed = value.trim()
  if (trimmed === '' || trimmed === 'none') return []
  return trimmed
    .split(',')
    .map((item) => item.trim())
    .filter((item) => item.length > 0)
}

/** Build the API payload from validated form values. */
export function toTravelRequest(values: TripFormValues): TravelRequest {
  const budget = values.total_budget.trim()
  const notes = values.additional_notes.trim()
  const telegramChatId = values.telegram_chat_id.trim()
  return {
    origin: values.origin.trim(),
    destination: values.destination.trim(),
    departure_date: values.departure_date,
    return_date: values.return_date,
    adults: values.adults,
    children_ages: values.children_ages.map((child) => Number(child.age)),
    total_budget: budget === '' ? null : Number(budget),
    currency: values.currency,
    travel_pace: values.travel_pace,
    hotel_preferences: preferenceList(values.hotel_preferences),
    additional_notes: notes === '' ? null : notes,
    telegram_chat_id: telegramChatId === '' ? null : telegramChatId,
  }
}