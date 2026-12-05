import { ChevronRight, MapPin, Star } from 'lucide-react'
import { useState } from 'react'

import type { Place } from '../../types/api'

import PlaceDetailsDialog from './PlaceDetailsDialog'
import SectionCard from './SectionCard'
import { formatDuration } from './format'

export default function PlacesGrid({ places }: { places: Place[] }) {
  const [activeIndex, setActiveIndex] = useState<number | null>(null)

  if (places.length === 0) return null

  const activePlace = activeIndex === null ? null : (places[activeIndex] ?? null)

  return (
    <SectionCard icon={MapPin} title="Places to explore">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {places.map((place, index) => {
          const duration = formatDuration(place.estimated_visit_duration_minutes)
          return (
            <button
              key={`${place.name}-${index}`}
              type="button"
              onClick={() => setActiveIndex(index)}
              className="group flex flex-col gap-1.5 rounded-2xl border border-border/70 p-3 text-left transition hover:border-blue-300 hover:bg-blue-50/40"
            >
              <div className="flex items-start justify-between gap-2">
                <span className="text-sm font-medium text-slate-900">
                  {place.name}
                </span>
                {place.rating !== null ? (
                  <span className="inline-flex shrink-0 items-center gap-1 text-xs text-muted-foreground">
                    <Star className="size-3.5 text-amber-500" />
                    {place.rating}
                  </span>
                ) : null}
              </div>
              <span className="text-xs text-muted-foreground">
                {place.category.split('.').pop()}
                {duration ? ` · ${duration}` : ''}
              </span>
              {place.address ? (
                <p className="text-xs text-muted-foreground">{place.address}</p>
              ) : null}
              {place.description ? (
                <p className="line-clamp-3 text-xs text-muted-foreground">
                  {place.description}
                </p>
              ) : null}
              <span className="mt-auto inline-flex items-center gap-1 pt-1 text-xs font-medium text-blue-600">
                View details
                <ChevronRight className="size-3 transition group-hover:translate-x-0.5" />
              </span>
            </button>
          )
        })}
      </div>

      <PlaceDetailsDialog
        place={activePlace}
        open={activeIndex !== null}
        onOpenChange={(open) => {
          if (!open) setActiveIndex(null)
        }}
      />
    </SectionCard>
  )
}
