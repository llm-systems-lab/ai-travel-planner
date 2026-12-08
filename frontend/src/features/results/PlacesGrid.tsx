import { ChevronRight, MapPin, Search, Star } from 'lucide-react'
import { useMemo, useState } from 'react'

import { Input } from '@/components/ui/input'

import type { Place } from '../../types/api'

import PlaceDetailsDialog from './PlaceDetailsDialog'
import SectionCard from './SectionCard'
import { formatDuration } from './format'

/** The last category segment shown as a tag on each place card. */
function tagOf(place: Place): string {
  return place.category.split('.').pop() ?? place.category
}

function humanizeTag(tag: string): string {
  return tag.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase())
}

export default function PlacesGrid({ places }: { places: Place[] }) {
  const [activePlace, setActivePlace] = useState<Place | null>(null)
  const [query, setQuery] = useState('')
  const [selectedTags, setSelectedTags] = useState<string[]>([])

  const tags = useMemo(() => {
    const unique = new Set<string>()
    for (const place of places) unique.add(tagOf(place))
    return Array.from(unique).sort((a, b) => a.localeCompare(b))
  }, [places])

  const normalizedQuery = query.trim().toLowerCase()
  const filtered = useMemo(() => {
    return places.filter((place) => {
      const matchesName =
        normalizedQuery === '' ||
        place.name.toLowerCase().includes(normalizedQuery)
      const matchesTag =
        selectedTags.length === 0 || selectedTags.includes(tagOf(place))
      return matchesName && matchesTag
    })
  }, [places, normalizedQuery, selectedTags])

  function toggleTag(tag: string) {
    setSelectedTags((current) =>
      current.includes(tag)
        ? current.filter((value) => value !== tag)
        : [...current, tag],
    )
  }

  if (places.length === 0) return null

  return (
    <SectionCard icon={MapPin} title="Places to explore">
      <div className="flex flex-col gap-3">
        <div className="relative w-full sm:max-w-xs">
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search places by name"
            aria-label="Search places by name"
            className="pl-9"
          />
        </div>

        {tags.length > 0 ? (
          <div className="flex flex-wrap items-center gap-2">
            {tags.map((tag) => {
              const active = selectedTags.includes(tag)
              return (
                <button
                  key={tag}
                  type="button"
                  onClick={() => toggleTag(tag)}
                  aria-pressed={active}
                  className={`rounded-full border px-2.5 py-0.5 text-xs transition ${
                    active
                      ? 'border-blue-300 bg-blue-50 text-blue-700'
                      : 'border-border/70 text-muted-foreground hover:bg-muted'
                  }`}
                >
                  {humanizeTag(tag)}
                </button>
              )
            })}
            {selectedTags.length > 0 ? (
              <button
                type="button"
                onClick={() => setSelectedTags([])}
                className="rounded-full px-2.5 py-0.5 text-xs text-muted-foreground hover:underline"
              >
                Clear
              </button>
            ) : null}
          </div>
        ) : null}
      </div>

      {filtered.length === 0 ? (
        <p className="py-2 text-sm text-muted-foreground">
          No places match your search.
        </p>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {filtered.map((place) => {
            const duration = formatDuration(place.estimated_visit_duration_minutes)
            return (
              <button
                key={`${place.name}-${place.latitude}-${place.longitude}`}
                type="button"
                onClick={() => setActivePlace(place)}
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
                  {tagOf(place)}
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
      )}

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
