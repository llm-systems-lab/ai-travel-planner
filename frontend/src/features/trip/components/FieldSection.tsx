import type { ReactNode } from 'react'

/** Numbered form section: a circled step number and title over arbitrary content. */
export default function FieldSection({
  number,
  title,
  first = false,
  children,
}: {
  number: number
  title: string
  first?: boolean
  children: ReactNode
}) {
  return (
    <section className={first ? '' : 'mt-5 border-t border-border pt-5'}>
      <div className="mb-4 flex items-center gap-3">
        <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-sm font-semibold text-primary-foreground">
          {number}
        </span>
        <h2 className="text-lg font-semibold text-foreground">{title}</h2>
      </div>
      {children}
    </section>
  )
}
