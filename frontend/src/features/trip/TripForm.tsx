import { useState } from 'react'
import type { FormEvent, ReactNode } from 'react'

import { ApiError, ApiValidationError } from '../../api/client'
import { createTrip } from '../../api/trips'
import {
  createEmptyForm,
  toTravelRequest,
  validateTripForm,
} from '../../lib/requestValidation'
import type { TripFormErrors, TripFormValues } from '../../lib/requestValidation'
import type { TravelPace, TravelPlan } from '../../types/api'

import { CURRENCY_OPTIONS, INTEREST_OPTIONS, TRAVEL_PACE_OPTIONS } from './options'

type SubmitStatus = 'idle' | 'submitting' | 'success' | 'error'

const inputClass =
  'w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm outline-none focus:border-sky-500 focus:ring-2 focus:ring-sky-200'
const labelClass = 'text-sm font-medium text-slate-700'
const errorClass = 'text-xs text-red-600'

function Field({
  label,
  htmlFor,
  error,
  children,
}: {
  label: string
  htmlFor: string
  error?: string
  children: ReactNode
}) {
  return (
    <div className="flex flex-col gap-1">
      <label className={labelClass} htmlFor={htmlFor}>
        {label}
      </label>
      {children}
      {error ? <p className={errorClass}>{error}</p> : null}
    </div>
  )
}

function describeError(error: unknown): string {
  if (error instanceof ApiValidationError) {
    const issues = error.issues
      .map((issue) => `${issue.loc.slice(1).join('.') || 'request'}: ${issue.msg}`)
      .join('; ')
    return `The server rejected the request: ${issues}`
  }
  if (error instanceof ApiError) return error.message
  return 'Something went wrong while generating the trip plan.'
}

function describePlan(plan: TravelPlan): string {
  return (
    'Trip plan generated successfully: ' +
    `${plan.flight_options.length} flight option(s), ` +
    `${plan.hotel_options.length} hotel option(s), ` +
    `${plan.itinerary.length} itinerary day(s). ` +
    'Detailed results will be added in a later phase.'
  )
}

function TripForm() {
  const [values, setValues] = useState<TripFormValues>(createEmptyForm)
  const [errors, setErrors] = useState<TripFormErrors>({})
  const [status, setStatus] = useState<SubmitStatus>('idle')
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [resultSummary, setResultSummary] = useState<string | null>(null)

  function clearError(key: keyof TripFormValues) {
    setErrors((prev) => {
      if (!(key in prev)) return prev
      const next = { ...prev }
      delete next[key]
      return next
    })
  }

  function update<K extends keyof TripFormValues>(key: K, value: TripFormValues[K]) {
    setValues((prev) => ({ ...prev, [key]: value }))
    clearError(key)
  }

  function updateChildAge(index: number, value: string) {
    setValues((prev) => {
      const next = [...prev.childrenAges]
      next[index] = value
      return { ...prev, childrenAges: next }
    })
    clearError('childrenAges')
  }

  function addChildAge() {
    setValues((prev) => ({ ...prev, childrenAges: [...prev.childrenAges, ''] }))
  }

  function removeChildAge(index: number) {
    setValues((prev) => ({
      ...prev,
      childrenAges: prev.childrenAges.filter((_, itemIndex) => itemIndex !== index),
    }))
  }

  function toggleInterest(interest: string) {
    setValues((prev) => ({
      ...prev,
      interests: prev.interests.includes(interest)
        ? prev.interests.filter((item) => item !== interest)
        : [...prev.interests, interest],
    }))
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (status === 'submitting') return

    const validationErrors = validateTripForm(values)
    setErrors(validationErrors)
    if (Object.keys(validationErrors).length > 0) {
      setStatus('error')
      setSubmitError('Please fix the highlighted fields before submitting.')
      return
    }

    setStatus('submitting')
    setSubmitError(null)
    setResultSummary(null)
    try {
      const plan = await createTrip(toTravelRequest(values))
      setStatus('success')
      setResultSummary(describePlan(plan))
    } catch (error) {
      setStatus('error')
      setSubmitError(describeError(error))
    }
  }

  const submitting = status === 'submitting'

  return (
    <form className="flex flex-col gap-6" onSubmit={handleSubmit} noValidate>
      <div className="grid gap-6 sm:grid-cols-2">
        <Field label="Origin" htmlFor="origin" error={errors.origin}>
          <input
            id="origin"
            className={inputClass}
            value={values.origin}
            onChange={(event) => update('origin', event.target.value)}
            placeholder="Warsaw, Poland"
            autoComplete="off"
          />
        </Field>
        <Field label="Destination" htmlFor="destination" error={errors.destination}>
          <input
            id="destination"
            className={inputClass}
            value={values.destination}
            onChange={(event) => update('destination', event.target.value)}
            placeholder="London, United Kingdom"
            autoComplete="off"
          />
        </Field>
        <Field label="Departure date" htmlFor="departureDate" error={errors.departureDate}>
          <input
            id="departureDate"
            type="date"
            className={inputClass}
            value={values.departureDate}
            onChange={(event) => update('departureDate', event.target.value)}
          />
        </Field>
        <Field label="Return date" htmlFor="returnDate" error={errors.returnDate}>
          <input
            id="returnDate"
            type="date"
            className={inputClass}
            value={values.returnDate}
            onChange={(event) => update('returnDate', event.target.value)}
          />
        </Field>
        <Field label="Adults" htmlFor="adults" error={errors.adults}>
          <input
            id="adults"
            type="number"
            min={1}
            step={1}
            className={inputClass}
            value={values.adults}
            onChange={(event) => update('adults', event.target.value)}
          />
        </Field>
        <Field label="Travel pace" htmlFor="travelPace">
          <select
            id="travelPace"
            className={inputClass}
            value={values.travelPace}
            onChange={(event) => update('travelPace', event.target.value as TravelPace)}
          >
            {TRAVEL_PACE_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Total budget" htmlFor="totalBudget" error={errors.totalBudget}>
          <input
            id="totalBudget"
            type="number"
            min={0}
            step="any"
            className={inputClass}
            value={values.totalBudget}
            onChange={(event) => update('totalBudget', event.target.value)}
            placeholder="1500 (optional)"
          />
        </Field>
        <Field label="Currency" htmlFor="currency" error={errors.currency}>
          <input
            id="currency"
            className={inputClass}
            value={values.currency}
            onChange={(event) => update('currency', event.target.value.toUpperCase())}
            list="currency-options"
            maxLength={3}
            placeholder="EUR"
          />
          <datalist id="currency-options">
            {CURRENCY_OPTIONS.map((currency) => (
              <option key={currency} value={currency} />
            ))}
          </datalist>
        </Field>
      </div>

      <Field label="Children ages" htmlFor="childrenAges" error={errors.childrenAges}>
        <div className="flex flex-col gap-2">
          {values.childrenAges.map((age, index) => (
            <div key={index} className="flex items-center gap-2">
              <input
                id={index === 0 ? 'childrenAges' : undefined}
                type="number"
                min={0}
                max={17}
                step={1}
                className={inputClass}
                value={age}
                onChange={(event) => updateChildAge(index, event.target.value)}
                placeholder="e.g. 8"
              />
              <button
                type="button"
                className="shrink-0 rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-600 hover:bg-slate-100"
                onClick={() => removeChildAge(index)}
              >
                Remove
              </button>
            </div>
          ))}
          <button
            type="button"
            className="self-start rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-700 hover:bg-slate-100"
            onClick={addChildAge}
          >
            Add child age
          </button>
        </div>
      </Field>

      <Field label="Travel interests" htmlFor="interests">
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {INTEREST_OPTIONS.map((interest) => (
            <label
              key={interest}
              className="flex items-center gap-2 rounded-md border border-slate-200 px-3 py-2 text-sm text-slate-700"
            >
              <input
                type="checkbox"
                checked={values.interests.includes(interest)}
                onChange={() => toggleInterest(interest)}
              />
              {interest}
            </label>
          ))}
        </div>
      </Field>

      <div className="grid gap-6 sm:grid-cols-2">
        <Field label="Hotel preferences" htmlFor="hotelPreferences">
          <input
            id="hotelPreferences"
            className={inputClass}
            value={values.hotelPreferences}
            onChange={(event) => update('hotelPreferences', event.target.value)}
            placeholder="central, quiet (comma-separated)"
          />
        </Field>
        <Field label="Transport preferences" htmlFor="transportPreferences">
          <input
            id="transportPreferences"
            className={inputClass}
            value={values.transportPreferences}
            onChange={(event) => update('transportPreferences', event.target.value)}
            placeholder="direct flights (comma-separated)"
          />
        </Field>
      </div>

      <Field label="Additional notes" htmlFor="additionalNotes">
        <textarea
          id="additionalNotes"
          className={`${inputClass} min-h-24`}
          value={values.additionalNotes}
          onChange={(event) => update('additionalNotes', event.target.value)}
          placeholder="Anything else the planner should consider (optional)"
        />
      </Field>

      <div className="flex flex-col gap-2">
        <button
          type="submit"
          disabled={submitting}
          className="rounded-md bg-sky-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-sky-700 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {submitting ? 'Planning your trip…' : 'Generate travel plan'}
        </button>
        {submitting ? (
          <p className="text-xs text-slate-500">
            The agent is researching flights, hotels and places. This can take a
            minute or more, especially if the backend is starting up.
          </p>
        ) : null}
      </div>

      {submitError ? (
        <p className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {submitError}
        </p>
      ) : null}

      {resultSummary ? (
        <p className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
          {resultSummary}
        </p>
      ) : null}
    </form>
  )
}

export default TripForm
