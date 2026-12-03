import { useState } from 'react'

import type { FlightOption, HotelOption, TravelPlan } from '../../types/api'

import CostSummary from './CostSummary'
import DailyItinerary from './DailyItinerary'
import FlightsSection from './FlightsSection'
import HotelsSection from './HotelsSection'
import PlacesGrid from './PlacesGrid'
import TripNotes from './TripNotes'
import TripOverview from './TripOverview'
import WeatherSummary from './WeatherSummary'
import { indexOfByKey } from './format'

const flightKey = (flight: FlightOption) =>
  `${flight.airline}|${flight.flight_number ?? ''}|${flight.departure_at}|${flight.arrival_at}|${flight.price}`

const hotelKey = (hotel: HotelOption) =>
  `${hotel.name}|${hotel.check_in_date}|${hotel.check_out_date}`

export default function TripResults({
  plan,
  onPlanAnother,
}: {
  plan: TravelPlan
  onPlanAnother: () => void
}) {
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

  const [flightIndex, setFlightIndex] = useState(
    recommendedFlightIndex >= 0 ? recommendedFlightIndex : 0,
  )
  const [hotelIndex, setHotelIndex] = useState(
    recommendedHotelIndex >= 0 ? recommendedHotelIndex : 0,
  )

  const selectedFlight = plan.flight_options[flightIndex] ?? null
  const selectedHotel = plan.hotel_options[hotelIndex] ?? null
  const hasWeather = Boolean(plan.weather && plan.weather.days.length > 0)

  return (
    <div className="fixed inset-0 z-40 overflow-y-auto overscroll-contain bg-[#f1f6fd] text-foreground">
      <main className="mx-auto flex max-w-6xl flex-col gap-6 px-4 py-8 sm:px-6">
        <TripOverview plan={plan} onPlanAnother={onPlanAnother} />

        {hasWeather ? (
          <div className="grid gap-6 lg:grid-cols-2">
            <CostSummary
              currency={plan.currency}
              flight={selectedFlight}
              hotel={selectedHotel}
            />
            <WeatherSummary weather={plan.weather} />
          </div>
        ) : (
          <CostSummary
            currency={plan.currency}
            flight={selectedFlight}
            hotel={selectedHotel}
          />
        )}

        <FlightsSection
          options={plan.flight_options}
          selectedIndex={flightIndex}
          recommendedIndex={recommendedFlightIndex}
          onSelect={setFlightIndex}
        />

        <HotelsSection
          options={plan.hotel_options}
          selectedIndex={hotelIndex}
          recommendedIndex={recommendedHotelIndex}
          onSelect={setHotelIndex}
        />

        <DailyItinerary days={plan.itinerary} currency={plan.currency} />
        <PlacesGrid places={plan.places} />
        <TripNotes notes={plan.notes} />
      </main>
    </div>
  )
}
