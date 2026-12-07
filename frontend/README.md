# AI Travel Planner — Frontend

React + TypeScript + Vite + Tailwind CSS frontend for the AI Travel Planner backend.

It implements the trip-planning flow (city autocomplete, the trip form, live
progress and a results page for flights, hotels, weather, places and the daily
itinerary), plus an offline mock mode. See `FRONTEND_SPEC.md` for design details.

## Requirements

- Node.js `^20.19.0 || >=22.12.0`
- npm

## Setup

```bash
cd frontend
npm install
cp .env.example .env   # set VITE_API_BASE_URL and, optionally, PUBLIC_GOOGLE_MAPS_API_KEY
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
| `VITE_API_BASE_URL` | Base URL of the deployed backend |
| `VITE_USE_MOCKS` | `true` to serve the API from local mock fixtures instead of the backend |
| `PUBLIC_GOOGLE_MAPS_API_KEY` | Public Google Maps browser key for the place-dialog static map |

`VITE_*` and `PUBLIC_*` values are exposed to the browser bundle (see `envPrefix`
in `vite.config.ts`); never put real secrets in the frontend env.

## Mock mode (offline success flow)

Mocks are **off by default**, so the app talks to the real backend. When enabled,
the full flow (city autocomplete → generate plan → results) runs from
`src/api/mock.ts` (city suggestions, simulated progress and a complete
`TravelPlan` fixture) with no backend running.

Enable it explicitly (first match wins):

| Control | Effect |
|---|---|
| `?mock=1` / `?mock=0` in the URL | Force on/off for this tab (remembered across navigation; no restart) |
| `localStorage.setItem('mock-api', 'true'/'false')` | Force on/off |
| `VITE_USE_MOCKS=true` in `.env.local` | Force on (restart dev server) |

To go back to real data, use `?mock=0` (remembered for the tab), or clear the
`mock-api` sessionStorage/localStorage keys and remove/`false` `VITE_USE_MOCKS`.

## Access password

The backend is protected by a shared access password. When the browser holds no
valid token, the app shows an access page (`/access`); entering the password
exchanges it for a 24-hour Bearer JWT at `POST /api/v1/auth/access`.

- The token is stored in `sessionStorage`, so it survives a refresh but is
  cleared when the tab/session is closed (the password is required again).
- Every backend request (trip generation, city autocomplete, place details)
  carries `Authorization: Bearer <token>`.
- A `401` clears the stored token and returns the user to the access page,
  remembering the page they were on.
- The shared password is never stored in the frontend bundle or environment;
  only the short-lived token is kept client-side.
- Mock mode bypasses the access page, since it never calls the backend.

## Place map (Google Static Maps)

The place-details dialog shows a simple, non-interactive Google static map with
a marker when the place has verified coordinates. It uses the public browser key
`PUBLIC_GOOGLE_MAPS_API_KEY` from the frontend env (e.g. `frontend/.env`),
exposed to the client by `vite.config.ts`'s `envPrefix`.

Enable **Maps Static API** for that key's Google Cloud project; otherwise the
image fails to load and the dialog shows a short "Map preview is unavailable."
note. No key → the map is simply omitted.
