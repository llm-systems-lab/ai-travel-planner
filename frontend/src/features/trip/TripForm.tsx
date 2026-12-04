import { zodResolver } from '@hookform/resolvers/zod'
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { useNavigate } from 'react-router-dom'

import { ApiValidationError } from '../../api/client'
import { createTrip } from '../../api/trips'
import { useTrip } from '../../state/tripStore'

import { Card } from '@/components/ui/card'
import { Form } from '@/components/ui/form'

import TripError from '../results/TripError'

import AdditionalNotesSection from './components/AdditionalNotesSection'
import FormFooter from './components/FormFooter'
import PreferencesSection from './components/PreferencesSection'
import TravelersBudgetSection from './components/TravelersBudgetSection'
import TripDetailsSection from './components/TripDetailsSection'
import { describeError, describeFatalError } from './formErrors'
import { toTravelRequest, tripFormSchema } from './schema'
import type { TripFormValues } from './schema'
import TripLoading from './TripLoading'

function TripForm() {
  const navigate = useNavigate()
  const { formValues, setFormValues, setPlan } = useTrip()
  const form = useForm<TripFormValues>({
    resolver: zodResolver(tripFormSchema),
    defaultValues: formValues,
    mode: 'onTouched',
  })
  const { handleSubmit, formState } = form
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [fatalError, setFatalError] = useState<{ message: string } | null>(null)
  const isSubmitting = formState.isSubmitting

  async function onSubmit(values: TripFormValues) {
    if (isSubmitting) return
    setSubmitError(null)
    setFatalError(null)
    try {
      const plan = await createTrip(toTravelRequest(values))
      setFormValues(values)
      setPlan(plan)
      navigate('/results')
    } catch (error) {
      if (error instanceof ApiValidationError) {
        setSubmitError(describeError(error))
      } else {
        const fatal = describeFatalError(error)
        console.error('Trip planning failed:', fatal.detail)
        setFatalError({ message: fatal.message })
      }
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
          <FormFooter isSubmitting={isSubmitting} submitError={submitError} />
        </Card>
        {isSubmitting ? (
          <TripLoading request={toTravelRequest(form.getValues())} />
        ) : null}
      </form>
    </Form>
  )
}

export default TripForm
