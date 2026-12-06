import type { LucideIcon } from 'lucide-react'
import type { ComponentProps, ReactNode } from 'react'

import { Input } from '@/components/ui/input'
import { useFormField } from '@/components/ui/form'

/** Text input with a leading icon and a focus ring that reacts to validation. */
export default function IconInput({
  icon: Icon,
  trailing,
  className,
  ref,
  ...props
}: ComponentProps<typeof Input> & { icon: LucideIcon; trailing?: ReactNode }) {
  const { error } = useFormField()
  return (
    <div
      className={`flex h-11 flex-1 items-center gap-2 rounded-lg border bg-transparent px-3 transition-colors focus-within:ring-3 focus-within:ring-ring/50 ${
        error
          ? 'border-destructive focus-within:border-destructive focus-within:ring-destructive/20'
          : 'border-input focus-within:border-ring'
      }`}
    >
      <Icon className="size-4 shrink-0 text-muted-foreground" />
      <Input
        ref={ref}
        className={`h-auto w-full border-0 bg-transparent px-0 py-0 text-sm shadow-none focus-visible:border-0 focus-visible:ring-0 aria-invalid:ring-0 ${className ?? ''}`}
        {...props}
      />
      {trailing}
    </div>
  )
}
