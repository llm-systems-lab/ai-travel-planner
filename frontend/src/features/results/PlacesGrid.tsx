import { ExternalLink, MapPin, Star } from 'lucide-react'

import type { Place } from '../../types/api'

import SectionCard from './SectionCard'
import { safeUrl } from './format'

export default function PlacesGrid({ places }: { places: Place[] }) {
  if (places.length === 0) return null

  return (
    <SectionCard icon={MapPin} title="Places to explore">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {places.map((place, index) => {
          const website = safeUrl(place.website)
          return (
            <div
              key={`${place.name}-${index}`}
              className="flex flex-col gap-1.5 rounded-2xl border border-border/70 p-3"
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
              </span>
              {place.address ? (
                <p className="text-xs text-muted-foreground">{place.address}</p>
              ) : null}
              {place.description ? (
                <p className="line-clamp-3 text-xs text-muted-foreground">
                  {place.description}
                </p>
              ) : null}
              {website ? (
                <a
                  href={website}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="mt-auto inline-flex items-center gap-1 text-xs font-medium text-blue-600 hover:underline"
                >
                  More
                  <ExternalLink className="size-3" />
                </a>
              ) : null}
            </div>
          )
        })}
      </div>
    </SectionCard>
  )
}
