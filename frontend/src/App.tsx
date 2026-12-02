import TripForm from './features/trip/TripForm'

function App() {
  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <main className="mx-auto flex max-w-4xl flex-col gap-8 px-6 py-16">
        <header className="flex flex-col gap-2">
          <h1 className="text-3xl font-semibold tracking-tight">AI Travel Planner</h1>
          <p className="text-slate-600">
            Describe your trip and let the agent research flights, hotels and places.
            Generating a plan can take a minute or more.
          </p>
        </header>
        <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <TripForm />
        </section>
      </main>
    </div>
  )
}

export default App
