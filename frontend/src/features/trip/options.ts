import { Leaf, SlidersHorizontal, Zap } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

import type { TravelPace } from '../../types/api'

export interface PaceOption {
  value: TravelPace
  label: string
  icon: LucideIcon
}

export const TRAVEL_PACE_OPTIONS: PaceOption[] = [
  { value: 'relaxed', label: 'Relaxed', icon: Leaf },
  { value: 'moderate', label: 'Moderate', icon: SlidersHorizontal },
  { value: 'packed', label: 'Packed', icon: Zap },
]

/** Common currency codes for the selector; the backend accepts any 3-letter code. */
export const CURRENCY_OPTIONS = [
  'EUR',
  'USD',
  'GBP',
  'PLN',
  'CHF',
  'SEK',
  'NOK',
  'CZK',
  'HUF',
] as const

export interface PreferenceOption {
  value: string
  label: string
}

export const HOTEL_PREFERENCE_OPTIONS: PreferenceOption[] = [
  { value: 'none', label: 'No preference' },
  { value: 'central', label: 'Central location' },
  { value: 'quiet', label: 'Quiet area' },
  { value: 'budget-friendly', label: 'Budget-friendly' },
  { value: 'luxury', label: 'Luxury' },
  { value: 'family-friendly', label: 'Family-friendly' },
]

export const TRANSPORT_PREFERENCE_OPTIONS: PreferenceOption[] = [
  { value: 'none', label: 'No preference' },
  { value: 'direct flights', label: 'Direct flights' },
  { value: 'flexible times', label: 'Flexible times' },
  { value: 'train-friendly', label: 'Train-friendly' },
]