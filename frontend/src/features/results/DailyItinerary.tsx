import { CalendarDays } from 'lucide-react'
import { useState } from 'react'

import type { ItineraryActivity, ItineraryDay, Place } from '../../types/api'

import PlaceDetailsDialog from './PlaceDetailsDialog'
import SectionCard from './SectionCard'
import { formatDate, formatTime } from './format'

/**
 * Walk leg to reach an activity, mirroring the backend's Telegram note
 * ("↳ 7 min · 0.6 km walk"). Returns null when the leg was not calculated
 * (e.g. the first activity of a day).
 */
function walkLeg(activity: ItineraryActivity): string | null {
  const parts: string[] = []
  if (activity.travel_duration_minutes !== null) {
    parts.push(`${activity.travel_duration_minutes} min`)
  }
  if (activity.travel_distance_km !== null) {
    parts.push(`${activity.travel_distance_km.toFixed(1)} km`)
  }
  if (parts.length === 0) return null
  return `${parts.join(' · ')} walk`
}

/**
 * Adapt an itinerary activity to the `Place` shape the details dialog expects.
 *
 * The itinerary carries no Geoapify `place_id`, so the dialog shows the
 * plan-provided fields (name, category, description, coordinates) and does not
 * fetch extra details.
 */
function activityToPlace(
  activity: ItineraryActivity,
  latitude: number,
  longitude: number,
): Place {
  return {
    name: activity.name,
    category: activity.category,
    address: activity.location,
    description: activity.description,
    latitude,
    longitude,
    rating: null,
    website: null,
    estimated_visit_duration_minutes: activity.duration_minutes,
    source_categories: activity.category ? [activity.category] : null,
    coordinates_verified: activity.coordinates_verified,
    place_id: null,
  }
}

export default function DailyItinerary({ days }: { days: ItineraryDay[] }) {
  const [activePlace, setActivePlace] = useState<Place | null>(null)

  if (days.length === 0) return null

  return (
    <SectionCard icon={CalendarDays} title="Daily itinerary">
      <div className="flex flex-col gap-6">
        {days.map((day) => (
          <div key={day.date}>
            <div className="flex flex-wrap items-baseline gap-x-2">
              <span className="text-sm font-semibold text-slate-900">
                {formatDate(day.date) ?? day.date}
              </span>
              {day.title && day.activities.length > 0 ? (
                <span className="text-sm text-muted-foreground">
                  {day.title}
                </span>
              ) : null}
            </div>

            {day.activities.length > 0 ? (
              <ol className="mt-3 flex flex-col border-l border-border pl-5">
                {day.activities.map((activity, index) => {
                  const time = formatTime(activity.time)
                  const endTime = formatTime(activity.end_time)
                  // The first activity of the day is where you start, so there
                  // is no walk leg to it.
                  const walk = index === 0 ? null : walkLeg(activity)
                  const latitude = activity.latitude
                  const longitude = activity.longitude
                  const place =
                    latitude !== null && longitude !== null
                      ? activityToPlace(activity, latitude, longitude)
                      : null
                  return (
                    <li
                      key={`${activity.name}-${index}`}
                      className="relative pb-4 last:pb-0"
                    >
                      <span
                        aria-hidden="true"
                        className="absolute -left-[26px] top-1.5 size-2.5 rounded-full bg-blue-600 ring-4 ring-white"
                      />
                      <div className="flex flex-wrap items-baseline gap-x-2">
                        {time ? (
                          <span className="text-xs font-semibold text-blue-600">
                            {endTime ? `${time}\u2013${endTime}` : time}
                          </span>
                        ) : null}
                        {place ? (
                          <button
                            type="button"
                            onClick={() => setActivePlace(place)}
                            className="text-left text-sm font-medium text-slate-900 hover:text-blue-600 hover:underline"
                          >
                            {activity.name}
                          </button>
                        ) : (
                          <span className="text-sm font-medium text-slate-900">
                            {activity.name}
                          </span>
                        )}
                        {activity.category ? (
                          <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">
                            {activity.category.split('.').pop()}
                          </span>
                        ) : null}
                      </div>
                      {activity.description ? (
                        <p className="mt-1 text-xs text-muted-foreground">
                          {activity.description}
                        </p>
                      ) : null}
                      {walk ? (
                        <p className="mt-1 text-[11px] text-muted-foreground">
                          ↳ {walk}
                        </p>
                      ) : null}
                    </li>
                  )
                })}
              </ol>
            ) : (
              <p className="mt-2 text-xs text-muted-foreground">
                {day.title || 'No activities planned for this day.'}
              </p>
            )}
          </div>
        ))}
      </div>

      <PlaceDetailsDialog
        place={activePlace}
        open={activePlace !== null}
        onOpenChange={(open) => {
          if (!open) setActivePlace(null)
        }}
      />
    </SectionCard>
  )
}
