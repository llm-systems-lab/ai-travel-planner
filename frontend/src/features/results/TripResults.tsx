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
  const { flightIndex, hotelIndex, setFlightIndex, setHotelIndex } = useTrip()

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
                selectedIndex={selectedHotelIndex}
                recommendedIndex={recommendedHotelIndex}
                remainingBudget={remainingBudget}
                currency={plan.currency}
                onSelect={setHotelIndex}
              />
            )}
          </>
        )}

        <DailyItinerary days={plan.itinerary} currency={plan.currency} />
        <PlacesGrid places={plan.places} />
        <TripNotes notes={plan.notes} />
      </main>
    </div>
  )
}
