import type { LucideIcon } from 'lucide-react'
import type { ComponentProps } from 'react'

import { Textarea } from '@/components/ui/textarea'

/** Textarea with a leading icon in the top-left corner. */
export default function IconTextarea({
  icon: Icon,
  className,
  ref,
  ...props
}: ComponentProps<typeof Textarea> & { icon: LucideIcon }) {
  return (
    <div className="relative flex">
      <span className="pointer-events-none absolute left-3 top-3">
        <Icon className="size-4 text-muted-foreground" />
      </span>
      <Textarea
        ref={ref}
        className={`min-h-24 pl-9 ${className ?? ''}`}
        {...props}
      />
    </div>
  )
}
