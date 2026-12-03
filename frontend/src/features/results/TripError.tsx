import { RotateCcw, TriangleAlert } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'

export default function TripError({
  message,
  onRetry,
}: {
  message: string
  onRetry: () => void
}) {
  return (
    <div className="fixed inset-0 z-40 flex overflow-y-auto bg-[#f1f6fd] p-4">
      <Card
        role="alert"
        className="m-auto flex w-full max-w-md flex-col items-center gap-4 rounded-3xl border-0 bg-white p-6 text-center shadow-2xl shadow-slate-900/10 ring-1 ring-slate-200/70 sm:p-8"
      >
        <span className="flex size-12 items-center justify-center rounded-full bg-red-50 text-red-600">
          <TriangleAlert className="size-6" />
        </span>
        <h1 className="text-xl font-bold tracking-tight text-slate-900">
          We couldn&apos;t create your trip
        </h1>
        <p className="text-sm text-muted-foreground">{message}</p>
        <Button className="mt-2 h-11 px-6" onClick={onRetry}>
          <RotateCcw className="size-4" />
          Try again
        </Button>
      </Card>
    </div>
  )
}
