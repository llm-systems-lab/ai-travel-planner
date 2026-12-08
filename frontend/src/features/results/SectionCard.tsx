import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

import { Card } from '@/components/ui/card'

/** Consistent section card: icon + title header over arbitrary content. */
export default function SectionCard({
  icon: Icon,
  title,
  action,
  className,
  children,
}: {
  icon: LucideIcon
  title: string
  action?: ReactNode
  className?: string
  children: ReactNode
}) {
  return (
    <Card
      className={`flex flex-col gap-4 rounded-3xl border-0 bg-white p-5 shadow-lg shadow-slate-900/5 ring-1 ring-slate-200/70 sm:p-6 ${className ?? ''}`}
    >
      <div className="flex items-center gap-2">
        <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-blue-50 text-blue-600">
          <Icon className="size-4" />
        </span>
        <h2 className="text-base font-semibold text-slate-900">{title}</h2>
        {action ? <div className="ml-auto">{action}</div> : null}
      </div>
      {children}
    </Card>
  )
}
