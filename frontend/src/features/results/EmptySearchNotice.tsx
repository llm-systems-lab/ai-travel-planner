import type { LucideIcon } from 'lucide-react'
import { Hotel, PlaneTakeoff, SearchX } from 'lucide-react'

import { Card } from '@/components/ui/card'

type EmptyKind = 'flights' | 'hotels' | 'both'

/**
 * Dedicated empty states for missing search results. Kept separate from the
 * budget notice and from API errors: it prefers the backend's own note text and
 * never fabricates options or prices.
 */
const CONTENT: Record<EmptyKind, { icon: LucideIcon; title: string; fallback: string }> = {
  flights: {
    icon: PlaneTakeoff,
    title: 'No flights found',
    fallback:
      "We couldn't find any flight options for this trip. Accommodation and the rest of your plan are shown below.",
  },
  hotels: {
    icon: Hotel,
    title: 'No accommodation found',
    fallback:
      "We couldn't find any accommodation options for this trip. Flights and the rest of your plan are shown below.",
  },
  both: {
    icon: SearchX,
    title: 'No flights or accommodation found',
    fallback:
      "We couldn't find any flight or accommodation options for this trip. Anything else we found is shown below.",
  },
}

function backendNotes(notes: string[], kind: EmptyKind): string[] {
  const includeFlight = kind === 'flights' || kind === 'both'
  const includeHotel = kind === 'hotels' || kind === 'both'
  return notes.filter(
    (note) =>
      (includeFlight && note.startsWith('No flight options are available')) ||
      (includeHotel && note.startsWith('No hotel options are available')),
  )
}

export default function EmptySearchNotice({
  kind,
  notes,
}: {
  kind: EmptyKind
  notes: string[]
}) {
  const { icon: Icon, title, fallback } = CONTENT[kind]
  const description = backendNotes(notes, kind).join(' ') || fallback

  return (
    <Card
      role="status"
      className="flex flex-col items-center gap-3 rounded-3xl border-0 bg-white p-6 text-center shadow-lg shadow-slate-900/5 ring-1 ring-slate-200/70"
    >
      <span className="flex size-12 items-center justify-center rounded-full bg-slate-100 text-slate-500">
        <Icon className="size-6" />
      </span>
      <h2 className="text-base font-semibold text-slate-900">{title}</h2>
      <p className="max-w-md text-sm text-muted-foreground">{description}</p>
    </Card>
  )
}
