import { ArrowRight, Loader2, ShieldCheck, Sparkles } from 'lucide-react'

import { Button } from '@/components/ui/button'

/** Submit area: recoverable submit error, loading hint, security note and CTA. */
export default function FormFooter({
  isSubmitting,
  submitError,
}: {
  isSubmitting: boolean
  submitError: string | null
}) {
  return (
    <>
      {submitError ? (
        <p className="mt-6 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          {submitError}
        </p>
      ) : null}

      {isSubmitting ? (
        <p className="mt-4 text-xs text-muted-foreground">
          The agent is researching flights, hotels and places. This can take a
          minute or more, especially if the backend is starting up.
        </p>
      ) : null}

      <div className="mt-6 flex flex-col gap-4 border-t border-border pt-5 sm:flex-row sm:items-center sm:justify-between">
        <p className="flex items-center gap-2 text-xs text-muted-foreground">
          <ShieldCheck className="size-4 shrink-0 text-emerald-600" />
          Your data is secure and will only be used to create your travel plan.
        </p>
        <Button
          type="submit"
          size="lg"
          disabled={isSubmitting}
          className="h-11 px-6 text-base shadow-lg shadow-primary/25"
        >
          {isSubmitting ? (
            <>
              <Loader2 className="size-4 animate-spin" />
              Planning your trip…
            </>
          ) : (
            <>
              <Sparkles className="size-4" />
              Generate Travel Plan
              <ArrowRight className="size-4" />
            </>
          )}
        </Button>
      </div>
    </>
  )
}
