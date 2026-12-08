import { zodResolver } from '@hookform/resolvers/zod'
import { useEffect, useRef, useState } from 'react'
import { useForm } from 'react-hook-form'
import { useNavigate } from 'react-router-dom'

import { ApiValidationError } from '../../api/client'
import { streamTrip } from '../../api/stream'
import type { TripProgressEvent } from '../../api/stream'
import { useTrip } from '../../state/tripStore'

import { Card } from '@/components/ui/card'
import { Form } from '@/components/ui/form'

import TripError from '../results/TripError'

import AdditionalNotesSection from './components/AdditionalNotesSection'
import FormFooter from './components/FormFooter'
import NotificationsSection from './components/NotificationsSection'
import PreferencesSection from './components/PreferencesSection'
import TravelersBudgetSection from './components/TravelersBudgetSection'
import TripDetailsSection from './components/TripDetailsSection'
import { describeError, describeFatalError } from './formErrors'
import { toTravelRequest, tripFormSchema } from './schema'
import type { TripFormValues } from './schema'
import TripLoading from './TripLoading'

function TripForm() {
  const navigate = useNavigate()
  const { formValues, setFormValues, setGeneratedPlan } = useTrip()
  const form = useForm<TripFormValues>({
    resolver: zodResolver(tripFormSchema),
    defaultValues: formValues,
    mode: 'onTouched',
  })
  const { handleSubmit, formState } = form
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [fatalError, setFatalError] = useState<{ message: string } | null>(null)
  const [progress, setProgress] = useState<TripProgressEvent[]>([])
  const isSubmitting = formState.isSubmitting
  const abortRef = useRef<AbortController | null>(null)

  // Aborting on unmount closes the server stream instead of leaving it running.
  useEffect(() => () => abortRef.current?.abort(), [])

  async function onSubmit(values: TripFormValues) {
    if (isSubmitting) return
    setSubmitError(null)
    setFatalError(null)
    setProgress([])

    const controller = new AbortController()
    abortRef.current = controller
    try {
      const { plan, tripId } = await streamTrip(toTravelRequest(values), {
        signal: controller.signal,
        onProgress: (event) => setProgress((current) => [...current, event]),
      })
      setFormValues(values)
      // The SSE `completed` event already carries the full plan and the trip id;
      // store them (tagged with the id) so the results page renders this plan
      // directly instead of re-fetching it with GET.
      setGeneratedPlan(plan, tripId)
      // Carry the persisted trip id so the results page can persist hotel
      // selections through the existing endpoint.
      navigate(
        tripId ? `/results?tripId=${encodeURIComponent(tripId)}` : '/results',
      )
    } catch (error) {
      if (controller.signal.aborted) return
      if (error instanceof ApiValidationError) {
        setSubmitError(describeError(error))
      } else {
        const fatal = describeFatalError(error)
        console.error('Trip planning failed:', fatal.detail)
        setFatalError({ message: fatal.message })
      }
    } finally {
      abortRef.current = null
    }
  }

  if (fatalError) {
    return (
      <TripError
        message={fatalError.message}
        onRetry={() => setFatalError(null)}
      />
    )
  }

  return (
    <Form {...form}>
      <form onSubmit={handleSubmit(onSubmit)} noValidate>
        <Card className="flex flex-col gap-0 rounded-3xl border-0 bg-white/95 p-5 shadow-2xl shadow-slate-900/10 ring-1 ring-slate-200/70 backdrop-blur sm:p-6 lg:p-8">
          <TripDetailsSection />
          <TravelersBudgetSection />
          <PreferencesSection />
          <AdditionalNotesSection />
          <NotificationsSection />
          <FormFooter isSubmitting={isSubmitting} submitError={submitError} />
        </Card>
        {isSubmitting ? (
          <TripLoading
            request={toTravelRequest(form.getValues())}
            events={progress}
          />
        ) : null}
      </form>
    </Form>
  )
}

export default TripForm
