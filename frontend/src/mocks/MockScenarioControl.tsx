import { useSyncExternalStore } from 'react'

import {
  MOCK_SCENARIOS,
  getMockScenario,
  setMockScenario,
  subscribeMockScenario,
} from './scenarios'

/** Development-only control to switch the active mock scenario. */
export default function MockScenarioControl() {
  const scenario = useSyncExternalStore(
    subscribeMockScenario,
    getMockScenario,
    getMockScenario,
  )

  return (
    <div className="fixed bottom-4 right-4 z-[70] flex max-w-[calc(100vw-2rem)] flex-wrap items-center gap-1.5 rounded-2xl border border-border bg-white/95 p-2 shadow-lg backdrop-blur">
      <span className="px-1 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
        Mock
      </span>
      {MOCK_SCENARIOS.map((option) => (
        <button
          key={option.id}
          type="button"
          onClick={() => setMockScenario(option.id)}
          className={`rounded-full px-2.5 py-1 text-xs font-medium transition ${
            scenario === option.id
              ? 'bg-blue-600 text-white'
              : 'bg-muted text-slate-700 hover:bg-slate-200'
          }`}
        >
          {option.label}
        </button>
      ))}
    </div>
  )
}
