# Frontend Specification — Travel Planning Agent

## 1. Project Context

This repository contains an existing Travel Planning Agent backend built with Python, LangGraph, and MCP.

The backend is already implemented and deployed on Render.

The goal is to add a frontend that allows users to interact with the existing travel planning agent through a web interface.

This is an extension of the existing project, not a rewrite.

## 2. Technology Stack

- React
- TypeScript
- Vite
- Tailwind CSS
- React Router (only if routing is needed)
- Azure Static Web Apps for deployment

Do not use Next.js.

## 3. Repository Structure

Keep the existing backend structure unchanged.

Add the frontend as a separate application:

```text
travel-planning-agent/
├── frontend/
│   ├── src/
│   ├── public/
│   ├── package.json
│   ├── vite.config.ts
│   └── ...
├── src/
│   └── travel_agent/
├── tests/
├── pyproject.toml
├── README.md
└── ...
```

Frontend dependencies and configuration must remain inside `frontend/`.

Do not introduce monorepo tooling.

## 4. Application Features

### 4.1 Trip Creation

Provide a form with the following fields:

- Origin
- Destination
- Departure date
- Return date
- Number of adults
- Children ages (if supported by the existing API)
- Total budget
- Currency
- Travel interests

Interests should support selecting multiple options.

The form must use the existing backend request schema. Inspect the backend implementation and API documentation before defining frontend types.

### 4.2 Travel Plan Generation

When the user submits the form:

- Validate required fields.
- Send the request to the existing backend API.
- Display a loading state while the request is being processed.
- Prevent accidental duplicate submissions.
- Display meaningful errors if the request fails.

Do not simulate generation progress or invent backend status updates.

### 4.3 Travel Plan Results

Display the generated travel plan in clearly separated sections.

**Flights**
- Outbound flight
- Return flight
- Airline and flight number
- Airports
- Departure and arrival times
- Duration
- Direct or connecting flight information
- Flight price

Important: the existing backend may provide the total round-trip flight price. Preserve its semantics. Do not treat it as a one-way price or calculate a different price.

**Hotels**
- List of available hotels
- Hotel name
- Location
- Price
- Selected hotel, if provided by the backend

**Cost Breakdown**
- Round-trip flight cost
- Hotel cost
- Number of nights
- Estimated total cost
- Currency

Use the backend's calculated values. Do not duplicate business logic in the frontend.

**Itinerary**
- Organize activities by day.
- Display place names and descriptions.
- Display available location information.

**Map**
- Display discovered places on a map when coordinates are available.
- Use an appropriate lightweight mapping solution.
- Do not invent coordinates or locations.
- If the backend does not provide sufficient data, report this limitation rather than generating fake markers.

### 4.4 Visitor Identification

There will be no authentication or user accounts.

Generate a UUID for each visitor using `crypto.randomUUID()` and store it in `localStorage`.

Use a small reusable utility to retrieve or create the visitor ID.

The ID will later be used to associate trips with visitors in PostgreSQL.

Do not introduce database integration in this frontend phase.

Do not assume the backend already accepts a visitor ID. Inspect the existing API contract first. Do not modify the backend API solely to add this functionality without documenting the requirement.

## 5. Backend Integration

The frontend must communicate directly with the existing deployed backend.

Use an environment variable:

```env
VITE_API_BASE_URL=https://your-backend.onrender.com
```

Create a dedicated API service layer.

Keep HTTP communication separate from UI components.

Use TypeScript types matching the actual backend request and response schemas.

Inspect the existing OpenAPI/Swagger documentation and backend schemas before implementing API integration.

Do not invent API endpoints, request fields, response properties, or default values.

Check whether the backend CORS configuration allows requests from the frontend deployment domain. If changes are required, document them separately.

## 6. UI/UX Requirements

The application should look like a modern travel planning dashboard.

Priorities:

- Clean and intuitive interface.
- Responsive layout.
- Clear form validation.
- Good loading and error states.
- Readable flight and hotel cards.
- Clear cost breakdown.
- Easy navigation between trip creation and results.

Avoid unnecessary animations and visual complexity.

Do not build a generic admin dashboard.

## 7. Out of Scope

Do not implement the following features in this phase:

- Authentication or registration.
- User accounts.
- PostgreSQL or Neon integration.
- Trip history and persistence.
- LangGraph checkpointer configuration.
- Payment functionality.
- Booking functionality.
- Complex state management libraries unless genuinely required.

These features can be considered in later iterations.

## 8. Deployment

The frontend must be independently deployable from the existing backend.

Target hosting: Azure Static Web Apps Free.

Deployment requirements:

- Build using Vite.
- Output directory: `dist`.
- Configure the frontend root directory as `frontend`.
- Use environment variables for the backend URL.
- Configure SPA fallback routing if client-side routing is introduced.

Do not change the existing Render deployment configuration.

## 9. Development Approach

Work incrementally.

### Phase 1 — Project Setup
- Initialize React + TypeScript + Vite inside `frontend/`.
- Configure Tailwind CSS.
- Set up the basic application structure.
- Verify that the application runs locally.

### Phase 2 — Backend Integration
- Inspect the existing API contract.
- Implement API client and TypeScript types.
- Connect the trip creation form.
- Verify that requests and responses work with the deployed backend.

### Phase 3 — Results UI
- Implement flight, hotel, cost breakdown, and itinerary sections.
- Handle loading, empty, and error states.
- Add a map if the available response data supports it.

### Phase 4 — Polish
- Improve responsive layout.
- Test the complete user flow.
- Prepare Azure Static Web Apps deployment configuration.

After each phase, run relevant checks and report what was implemented.

## 10. Important Engineering Constraints

- Preserve the existing backend architecture.
- Avoid unnecessary abstractions and dependencies.
- Keep components reasonably modular without overengineering.
- Do not duplicate backend business logic.
- Do not invent API behavior.
- Do not modify unrelated files.
- Keep frontend code and dependencies isolated in `frontend/`.
- Follow existing repository conventions where applicable.

Before implementation, inspect the repository and existing API contract. If a requirement cannot be implemented without a backend change, explain why before making that change.
