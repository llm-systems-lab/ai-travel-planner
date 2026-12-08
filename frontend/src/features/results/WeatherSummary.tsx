import { CloudSun } from 'lucide-react'

import type { WeatherForecast } from '../../types/api'

import SectionCard from './SectionCard'
import { formatDate, weatherInfo } from './format'

export default function WeatherSummary({
  weather,
}: {
  weather: WeatherForecast | null
}) {
  if (!weather || weather.days.length === 0) return null

  return (
    <SectionCard icon={CloudSun} title="Weather">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
        {weather.days.map((day) => {
          const { label, icon: Icon } = weatherInfo(day.weather_code)
          const high = day.temperature_max
          const low = day.temperature_min
          const temperature =
            high === null && low === null
              ? null
              : `${high === null ? '—' : `${Math.round(high)}°`}${
                  low === null ? '' : ` / ${Math.round(low)}°`
                }`
          return (
            <div
              key={day.date}
              className="flex flex-col gap-1 rounded-2xl border border-border/70 p-3"
            >
              <span className="text-xs font-medium text-slate-900">
                {formatDate(day.date) ?? day.date}
              </span>
              <div className="flex items-center gap-2 text-slate-900">
                <Icon className="size-4 shrink-0 text-blue-600" />
                <span className="text-sm font-semibold">
                  {temperature ?? '—'}
                </span>
              </div>
              {day.weather_code !== null ? (
                <span className="text-xs text-muted-foreground">{label}</span>
              ) : null}
              {day.wind_speed_max !== null ? (
                <span className="text-[11px] text-muted-foreground">
                  {Math.round(day.wind_speed_max)} km/h wind
                </span>
              ) : null}
              {day.precipitation_probability !== null ? (
                <span className="text-[11px] text-muted-foreground">
                  {Math.round(day.precipitation_probability)}% rain
                </span>
              ) : null}
            </div>
          )
        })}
      </div>
    </SectionCard>
  )
}
