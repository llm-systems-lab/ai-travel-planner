import { Compass } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'

/**
 * Friendly empty state shown when `/results` is opened without a generated
 * plan (e.g. direct navigation or a refresh with no stored session).
 */
export default function NoResultsState({
  onPlanAnother,
}: {
  onPlanAnother: () => void
}) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-[#f1f6fd] px-4 py-16 text-foreground">
      <Card className="flex max-w-md flex-col items-center gap-4 rounded-3xl border-0 bg-white p-8 text-center shadow-2xl shadow-slate-900/10 ring-1 ring-slate-200/70">
        <span className="flex size-14 items-center justify-center rounded-full bg-blue-50 text-blue-600">
          <Compass className="size-7" />
        </span>
        <div className="flex flex-col gap-2">
          <h1 className="text-xl font-bold text-slate-900">
            No trip results yet
          </h1>
          <p className="text-sm text-muted-foreground">
            We don&apos;t have a trip plan to show here. Create a trip and
            we&apos;ll generate your flights, hotels and itinerary.
          </p>
        </div>
        <Button
          onClick={onPlanAnother}
          size="lg"
          className="h-11 rounded-full px-6"
        >
          Create a trip
        </Button>
      </Card>
    </div>
  )
}
