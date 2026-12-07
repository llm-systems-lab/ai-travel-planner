# AI Travel Planner — Frontend

React + TypeScript + Vite + Tailwind CSS frontend for the AI Travel Planner backend.

This is a **Phase 1 (project setup)** scaffold only: it runs and builds, but no
application features are implemented yet. See `FRONTEND_SPEC.md` for the full plan.

## Requirements

- Node.js `^20.19.0 || >=22.12.0`
- npm

## Setup

```bash
cd frontend
npm install
cp .env.example .env   # set VITE_API_BASE_URL for later phases
```

## Run locally

```bash
npm run dev
```

Vite serves the app at `http://localhost:5173` by default.

## Production build

```bash
npm run build     # type-checks (tsc --noEmit) then builds to dist/
npm run preview   # serve the production build locally
```

Build output directory: `dist/`.

## Environment variables

| Variable | Purpose |
|---|---|
| `VITE_API_BASE_URL` | Base URL of the deployed backend (used from Phase 2 onward) |
| `VITE_USE_MOCKS` | `true` to serve the API from local mock fixtures instead of the backend |

Do not commit real secrets; only `VITE_*` values are exposed to the browser bundle.

## Mock mode (offline success flow)

Mocks are **off by default**, so the app talks to the real backend. When enabled,
the full flow (city autocomplete → generate plan → results) runs from
`src/api/mock.ts` (city suggestions, simulated progress and a complete
`TravelPlan` fixture) with no backend running.

Enable it explicitly (first match wins):

| Control | Effect |
|---|---|
| `?mock=1` / `?mock=0` in the URL | Force on/off for this session (no restart) |
| `localStorage.setItem('mock-api', 'true'/'false')` | Force on/off |
| `VITE_USE_MOCKS=true` in `.env.local` | Force on (restart dev server) |

To go back to real data, use `?mock=0`, `localStorage.removeItem('mock-api')`, or
remove/`false` `VITE_USE_MOCKS`.

## Place map (Google Static Maps)

The place-details dialog shows a simple, non-interactive Google static map with
a marker when the place has verified coordinates. It uses the public browser key
`PUBLIC_GOOGLE_MAPS_API_KEY` from the repo-root `.env`, which `vite.config.ts`
exposes to the client (or supply it as the `PUBLIC_GOOGLE_MAPS_API_KEY` build
env var on the host).

Enable **Maps Static API** for that key's Google Cloud project; otherwise the
image fails to load and the dialog shows a short "Map preview is unavailable."
note. No key → the map is simply omitted.
