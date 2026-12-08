import {
  ApiError,
  ApiNetworkError,
  ApiTimeoutError,
  ApiValidationError,
} from '../../api/client'

/** Human-readable message for a recoverable (field-level) submission error. */
export function describeError(error: unknown): string {
  if (error instanceof ApiValidationError) {
    const issues = error.issues
      .map((issue) => `${issue.loc.slice(1).join('.') || 'request'}: ${issue.msg}`)
      .join('; ')
    return `The server rejected the request: ${issues}`
  }
  if (error instanceof ApiError) return error.message
  return 'Something went wrong while generating the trip plan.'
}

/** Message (for the error screen) plus a detail string for logging. */
export function describeFatalError(error: unknown): {
  message: string
  detail: string
} {
  if (error instanceof ApiNetworkError) {
    return {
      message:
        "We couldn't reach the planning service. Please check your connection and try again.",
      detail: error.message,
    }
  }
  if (error instanceof ApiTimeoutError) {
    return {
      message:
        'The planning service took too long to respond. Please try again.',
      detail: error.message,
    }
  }
  if (error instanceof ApiError) {
    return {
      message:
        'Something went wrong while planning your trip. Please try again.',
      detail: error.message,
    }
  }
  return {
    message: 'Something went wrong while planning your trip. Please try again.',
    detail: String(error),
  }
}
