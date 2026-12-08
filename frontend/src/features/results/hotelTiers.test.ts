import { describe, expect, it } from 'vitest'

import type { HotelOption, TravelPlan } from '../../types/api'

import {
  MAX_HOTELS_PER_CATEGORY,
  aiRecommendedHotelKey,
  hotelKey,
  limitCategoryHotels,
} from './hotelTiers'

function makeHotel(id: string, name: string = id): HotelOption {
  return {
    id,
    name,
    address: null,
    rating: null,
    review_count: null,
    hotel_class: null,
    price_total: null,
    price_per_night: null,
    currency: null,
    check_in_date: '2026-12-15',
    check_out_date: '2026-12-18',
    amenities: [],
    images: [],
    website_url: null,
    booking_url: null,
    latitude: null,
    longitude: null,
  }
}

const ids = (hotels: HotelOption[]) => hotels.map((hotel) => hotel.id)

describe('limitCategoryHotels', () => {
  it('returns every hotel when the category is within the limit', () => {
    const hotels = [makeHotel('A'), makeHotel('B')]

    expect(limitCategoryHotels(hotels, [])).toEqual(hotels)
  })

  it('caps a long category to the maximum, preserving ranked order', () => {
    const hotels = Array.from({ length: 15 }, (_, index) =>
      makeHotel(`H${index}`),
    )

    const visible = limitCategoryHotels(hotels, [])

    expect(visible).toHaveLength(MAX_HOTELS_PER_CATEGORY)
    expect(ids(visible)).toEqual(['H0', 'H1', 'H2', 'H3', 'H4'])
  })

  it('keeps a must-keep hotel ranked below the cut, dropping the lowest shown', () => {
    const hotels = Array.from({ length: 7 }, (_, index) =>
      makeHotel(`H${index}`),
    )

    const visible = limitCategoryHotels(hotels, [hotelKey(hotels[6])])

    expect(visible).toHaveLength(MAX_HOTELS_PER_CATEGORY)
    expect(ids(visible)).toEqual(['H0', 'H1', 'H2', 'H3', 'H6'])
  })

  it('keeps both the selected and AI-recommended hotels visible when both rank low', () => {
    const hotels = Array.from({ length: 8 }, (_, index) =>
      makeHotel(`H${index}`),
    )

    const visible = limitCategoryHotels(hotels, [
      hotelKey(hotels[6]),
      hotelKey(hotels[7]),
    ])

    expect(visible).toHaveLength(MAX_HOTELS_PER_CATEGORY)
    expect(ids(visible)).toEqual(['H0', 'H1', 'H2', 'H6', 'H7'])
  })

  it('does not duplicate a must-keep hotel already inside the limit', () => {
    const hotels = Array.from({ length: 7 }, (_, index) =>
      makeHotel(`H${index}`),
    )

    const visible = limitCategoryHotels(hotels, [hotelKey(hotels[1])])

    expect(ids(visible)).toEqual(['H0', 'H1', 'H2', 'H3', 'H4'])
  })
})

describe('aiRecommendedHotelKey', () => {
  const recommended = makeHotel('recommended', 'Recommended Inn')
  const selected = makeHotel('selected', 'Selected Inn')
  const planWith = (fields: Partial<TravelPlan>) =>
    fields as unknown as TravelPlan

  it('badges the backend AI recommendation', () => {
    const plan = planWith({
      ai_recommended_hotel: recommended,
      selected_hotel: selected,
    })

    expect(aiRecommendedHotelKey(plan)).toBe(hotelKey(recommended))
  })

  it('stays fixed when the user selects a different hotel', () => {
    const plan = planWith({
      ai_recommended_hotel: recommended,
      // The user's current choice differs from the AI recommendation.
      selected_hotel: selected,
    })

    expect(aiRecommendedHotelKey(plan)).toBe(hotelKey(recommended))
    expect(aiRecommendedHotelKey(plan)).not.toBe(hotelKey(selected))
  })

  it('falls back to selected_hotel for plans saved before the field existed', () => {
    const plan = planWith({ selected_hotel: recommended })

    expect(aiRecommendedHotelKey(plan)).toBe(hotelKey(recommended))
  })

  it('returns null when no hotel is recommended or selected', () => {
    expect(aiRecommendedHotelKey(planWith({}))).toBeNull()
  })
})
