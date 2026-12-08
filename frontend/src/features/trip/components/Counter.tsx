import { Minus, Plus } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

import { Button } from '@/components/ui/button'

/** Stepper control with a leading icon and decrease/increase buttons. */
export default function Counter({
  icon: Icon,
  value,
  onDecrease,
  onIncrease,
  decreaseDisabled = false,
  decreaseLabel,
  increaseLabel,
}: {
  icon: LucideIcon
  value: number
  onDecrease: () => void
  onIncrease: () => void
  decreaseDisabled?: boolean
  decreaseLabel: string
  increaseLabel: string
}) {
  return (
    <div className="flex h-11 items-stretch rounded-lg border border-input bg-transparent">
      <div className="flex flex-1 items-center gap-2 px-3">
        <Icon className="size-4 shrink-0 text-muted-foreground" />
        <span className="text-sm font-medium text-foreground">{value}</span>
      </div>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label={decreaseLabel}
        disabled={decreaseDisabled}
        onClick={onDecrease}
        className="h-full rounded-none border-l border-input"
      >
        <Minus className="size-4" />
      </Button>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label={increaseLabel}
        onClick={onIncrease}
        className="h-full rounded-none rounded-r-lg border-l border-input"
      >
        <Plus className="size-4" />
      </Button>
    </div>
  )
}
