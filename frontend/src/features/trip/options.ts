import type { TravelPace } from '../../types/api'

/** Interest options offered in the form; sent as free-text strings. */
export const INTEREST_OPTIONS = [
  'history',
  'architecture',
  'museums',
  'art',
  'local food',
  'nature',
  'shopping',
  'nightlife',
] as const

export const TRAVEL_PACE_OPTIONS: { value: TravelPace; label: string }[] = [
  { value: 'relaxed', label: 'Relaxed' },
  { value: 'moderate', label: 'Moderate' },
  { value: 'packed', label: 'Packed' },
]

/** Common currency codes for the datalist; any 3-letter code is accepted. */
export const CURRENCY_OPTIONS = ['EUR', 'USD', 'GBP', 'PLN'] as const
