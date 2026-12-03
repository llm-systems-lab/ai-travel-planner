import { Check, ExternalLink, Hotel, Sparkles, Star } from 'lucide-react'

import { Button } from '@/components/ui/button'

import type { HotelOption } from '../../types/api'

import SectionCard from './SectionCard'
import { formatDate, formatMoney, nightsBetween, safeUrl } from './format'

export default function HotelsSection({
  options,
  selectedIndex,
  recommendedIndex,
  onSelect,
}: {
  options: HotelOption[]
  selectedIndex: number
  recommendedIndex: number
  onSelect: (index: number) => void
}) {
  if (options.length === 0) return null

  return (
    <SectionCard icon={Hotel} title="Hotels">
      <div className="grid gap-4 sm:grid-cols-2">
        {options.map((hotel, index) => {
          const selected = index === selectedIndex
          const recommended = index === recommendedIndex
          const price = formatMoney(hotel.price_total, hotel.currency)
          const perNight = formatMoney(hotel.price_per_night, hotel.currency)
          const nights = nightsBetween(hotel.check_in_date, hotel.check_out_date)
          const url = safeUrl(hotel.booking_url) ?? safeUrl(hotel.website_url)
          return (
            <div
              key={index}
              className={`flex flex-col gap-2 rounded-2xl border p-4 transition ${
                selected
                  ? 'border-blue-600 bg-blue-50/40 ring-2 ring-blue-500/20'
                  : 'border-border'
              }`}
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-bold text-slate-900">
                  {hotel.name}
                </span>
                <div className="ml-auto flex items-center gap-2">
                  {recommended ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-700">
                      <Sparkles className="size-3" />
                      AI Recommended
                    </span>
                  ) : null}
                  <Button
                    type="button"
                    size="sm"
                    variant={selected ? 'default' : 'outline'}
                    aria-pressed={selected}
                    onClick={() => onSelect(index)}
                    className="rounded-full"
                  >
                    {selected ? (
                      <>
                        <Check className="size-3.5" />
                        Selected
                      </>
                    ) : (
                      'Select'
                    )}
                  </Button>
                </div>
              </div>

              {hotel.rating !== null || hotel.hotel_class !== null ? (
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-600">
                  {hotel.rating !== null ? (
                    <span className="inline-flex items-center gap-1">
                      <Star className="size-3.5 text-amber-500" />
                      {hotel.rating}
                    </span>
                  ) : null}
                  {hotel.hotel_class !== null ? (
                    <span className="text-muted-foreground">
                      {hotel.hotel_class}-star
                    </span>
                  ) : null}
                </div>
              ) : null}

              {hotel.address ? (
                <p className="text-xs text-muted-foreground">{hotel.address}</p>
              ) : null}

              {price || perNight ? (
                <p className="text-sm">
                  {price ? (
                    <span className="font-semibold text-slate-900">
                      {price}
                      {nights
                        ? ` · ${nights} ${nights === 1 ? 'night' : 'nights'}`
                        : ''}
                    </span>
                  ) : null}
                  {price && perNight ? (
                    <span className="text-muted-foreground"> · </span>
                  ) : null}
                  {perNight ? (
                    <span className="text-muted-foreground">
                      {perNight} / night
                    </span>
                  ) : null}
                </p>
              ) : null}

              <p className="text-xs text-muted-foreground">
                Check-in {formatDate(hotel.check_in_date) ?? '—'} &middot;
                Check-out {formatDate(hotel.check_out_date) ?? '—'}
              </p>

              {hotel.amenities.length > 0 ? (
                <ul className="flex flex-wrap gap-1.5">
                  {hotel.amenities.slice(0, 6).map((amenity) => (
                    <li
                      key={amenity}
                      className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground"
                    >
                      {amenity}
                    </li>
                  ))}
                </ul>
              ) : null}

              {url ? (
                <a
                  href={url}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="mt-auto inline-flex items-center gap-1.5 pt-1 text-xs font-medium text-blue-600 hover:underline"
                >
                  View hotel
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
