import { CalendarDays } from 'lucide-react'

import type { ItineraryDay } from '../../types/api'

import SectionCard from './SectionCard'
import {
  formatDate,
  formatDuration,
  formatMoney,
  formatTime,
} from './format'

export default function DailyItinerary({
  days,
  currency,
}: {
  days: ItineraryDay[]
  currency: string
}) {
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
                  const duration = formatDuration(activity.duration_minutes)
                  const cost = formatMoney(
                    activity.estimated_cost,
                    activity.currency ?? currency,
                  )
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
                        <span className="text-sm font-medium text-slate-900">
                          {activity.name}
                        </span>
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
                      {duration || activity.location || cost ? (
                        <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
                          {duration ? <span>{duration}</span> : null}
                          {activity.location ? (
                            <span>{activity.location}</span>
                          ) : null}
                          {cost ? <span>{cost}</span> : null}
                        </div>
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
    </SectionCard>
  )
}
