export type MockScenario =
  | 'complete'
  | 'incomplete'
  | 'error'
  | 'network'
  | 'timeout'

export const MOCK_SCENARIOS: { id: MockScenario; label: string }[] = [
  { id: 'complete', label: 'Complete' },
  { id: 'incomplete', label: 'Incomplete' },
  { id: 'error', label: 'Backend 502' },
  { id: 'network', label: 'Network error' },
  { id: 'timeout', label: 'Timeout' },
]

const STORAGE_KEY = 'trippilot.mockScenario'
const listeners = new Set<() => void>()

function readInitial(): MockScenario {
  if (typeof window === 'undefined') return 'complete'
  const stored = window.localStorage.getItem(STORAGE_KEY)
  const valid = MOCK_SCENARIOS.some((scenario) => scenario.id === stored)
  return valid ? (stored as MockScenario) : 'complete'
}

let current: MockScenario = readInitial()

export function getMockScenario(): MockScenario {
  return current
}

export function setMockScenario(scenario: MockScenario): void {
  current = scenario
  if (typeof window !== 'undefined') {
    window.localStorage.setItem(STORAGE_KEY, scenario)
  }
  listeners.forEach((listener) => listener())
}

export function subscribeMockScenario(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}
