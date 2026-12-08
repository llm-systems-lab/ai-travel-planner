import { useState } from 'react'

import { ApiError } from '../../api/client'
import { selectTripHotel } from '../../api/trips'
import type { FlightOption, HotelOption, TravelPlan } from '../../types/api'
import { useTrip } from '../../state/tripStore'

import BudgetSummary from './BudgetSummary'
import DailyItinerary from './DailyItinerary'
import EmptySearchNotice from './EmptySearchNotice'
import FlightsSection from './FlightsSection'
import HotelsSection from './HotelsSection'
import PlacesGrid from './PlacesGrid'
import TripNotes from './TripNotes'
import TripOverview from './TripOverview'
import WeatherSummary from './WeatherSummary'
import { remainingHotelBudget } from './budget'
import { indexOfByKey } from './format'
import { hotelKey } from './hotelTiers'

const flightKey = (flight: FlightOption) =>
  `${flight.airline}|${flight.flight_number ?? ''}|${flight.departure_at}|${flight.arrival_at}|${flight.price}`

export default function TripResults({
  plan,
  tripId,
  onPlanAnother,
}: {
  plan: TravelPlan
  /**
   * Persisted trip id for hotel re-selection. Present for trips opened from
   * history and for newly created trips (the results URL carries it); `null`
   * only when the backend did not persist the trip (no database configured).
   */
  tripId: string | null
  onPlanAnother: () => void
}) {
  const {
    flightIndex,
    hotelIndex,
    setFlightIndex,
    setHotelIndex,
    updatePlan,
  } = useTrip()
  const [pendingHotelKey, setPendingHotelKey] = useState<string | null>(null)
  const [selectError, setSelectError] = useState<string | null>(null)

  const recommendedFlightIndex = indexOfByKey(
    plan.flight_options,
    flightKey,
    plan.selected_flight,
  )
  const recommendedHotelIndex = indexOfByKey(
    plan.hotel_options,
    hotelKey,
    plan.selected_hotel,
  )

  const selectedFlightIndex =
    flightIndex ?? (recommendedFlightIndex >= 0 ? recommendedFlightIndex : 0)
  const selectedHotelIndex =
    hotelIndex ?? (recommendedHotelIndex >= 0 ? recommendedHotelIndex : 0)

  const selectedFlight = plan.flight_options[selectedFlightIndex] ?? null
  const selectedHotel = plan.hotel_options[selectedHotelIndex] ?? null

  // Budget available for accommodation once the selected flight is paid for.
  const remainingBudget = remainingHotelBudget(
    selectedFlight,
    plan.request.total_budget,
    plan.currency,
  )

  // On a saved trip the selection is persisted by the backend; otherwise fall
  // back to the in-memory index selection (the plan is not regenerated).
  const handleSelectHotel = async (hotel: HotelOption) => {
    if (!tripId) {
      const index = plan.hotel_options.findIndex(
        (option) => hotelKey(option) === hotelKey(hotel),
      )
      if (index >= 0) setHotelIndex(index)
      return
    }

    setSelectError(null)
    setPendingHotelKey(hotelKey(hotel))
    try {
      const record = await selectTripHotel(tripId, hotel.id)
      updatePlan(record.plan)
    } catch (err) {
      setSelectError(
        err instanceof ApiError && err.message
          ? err.message
          : "We couldn't update your hotel selection. Please try again.",
      )
    } finally {
      setPendingHotelKey(null)
    }
  }

  // Show weather only for dates inside the requested trip period.
  const tripWeatherDays = plan.weather
    ? plan.weather.days.filter(
        (day) =>
          day.date >= plan.request.departure_date &&
          day.date <= plan.request.return_date,
      )
    : []
  const weather =
    plan.weather && tripWeatherDays.length > 0
      ? { ...plan.weather, days: tripWeatherDays }
      : null
  const hasWeather = weather !== null
  const noFlights = plan.flight_options.length === 0
  const noHotels = plan.hotel_options.length === 0

  return (
    <div className="fixed inset-0 z-40 overflow-y-auto overscroll-contain bg-[#f1f6fd] text-foreground">
      <main className="mx-auto flex max-w-6xl flex-col gap-6 px-4 py-8 sm:px-6">
        <BudgetSummary
          flight={selectedFlight}
          hotel={selectedHotel}
          budgetInput={plan.request.total_budget}
          currency={plan.currency}
        />

        <TripOverview plan={plan} onPlanAnother={onPlanAnother} />

        {hasWeather ? <WeatherSummary weather={weather} /> : null}

        {noFlights && noHotels ? (
          <EmptySearchNotice kind="both" notes={plan.notes} />
        ) : (
          <>
            {noFlights ? (
              <EmptySearchNotice kind="flights" notes={plan.notes} />
            ) : (
              <FlightsSection
                options={plan.flight_options}
                selectedIndex={selectedFlightIndex}
                recommendedIndex={recommendedFlightIndex}
                onSelect={setFlightIndex}
              />
            )}

            {noHotels ? (
              <EmptySearchNotice kind="hotels" notes={plan.notes} />
            ) : (
              <HotelsSection
                options={plan.hotel_options}
                categories={plan.hotel_categories}
                selectedHotelKey={selectedHotel ? hotelKey(selectedHotel) : null}
                recommendedHotelKey={
                  plan.selected_hotel ? hotelKey(plan.selected_hotel) : null
                }
                remainingBudget={remainingBudget}
                currency={plan.currency}
                onSelect={(hotel) => void handleSelectHotel(hotel)}
                pendingHotelKey={pendingHotelKey}
                error={selectError}
              />
            )}
          </>
        )}

        <DailyItinerary days={plan.itinerary} />
        <PlacesGrid places={plan.places} />
        <TripNotes notes={plan.notes} />
      </main>
    </div>
  )
}
