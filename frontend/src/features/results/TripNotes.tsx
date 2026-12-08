import { Info } from 'lucide-react'

import SectionCard from './SectionCard'

export default function TripNotes({ notes }: { notes: string[] }) {
  if (notes.length === 0) return null

  return (
    <SectionCard icon={Info} title="Notes">
      <ul className="flex flex-col gap-2">
        {notes.map((note, index) => (
          <li
            key={`${note}-${index}`}
            className="flex gap-2 text-sm text-muted-foreground"
          >
            <span
              aria-hidden="true"
              className="mt-1.5 size-1.5 shrink-0 rounded-full bg-amber-500"
            />
            {note}
          </li>
        ))}
      </ul>
    </SectionCard>
  )
}
