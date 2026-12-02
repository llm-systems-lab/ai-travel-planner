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

Do not commit real secrets; only `VITE_*` values are exposed to the browser bundle.
