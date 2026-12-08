import {
  BadgePercent,
  Calendar,
  Compass,
  History,
  Info,
  Loader2,
  MapPin,
  Plane,
  RotateCcw,
  Sparkles,
  TriangleAlert,
  Wallet,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";

import heroImage from "@/assets/santorini-sunset.png";

import {
  Link,
  Navigate,
  Route,
  Routes,
  useNavigate,
  useSearchParams,
} from "react-router-dom";

import { ApiError } from "./api/client";
import { getTrip } from "./api/trips";
import AccessPage from "./features/access/AccessPage";
import RequireAccess from "./features/access/RequireAccess";
import HistoryPage from "./features/history/HistoryPage";
import NoResultsState from "./features/results/NoResultsState";
import TripResults from "./features/results/TripResults";
import TripForm from "./features/trip/TripForm";
import { useTrip } from "./state/tripStore";

const HERO_IMAGE = heroImage;

const FEATURES: { icon: LucideIcon; label: string }[] = [
  { icon: Sparkles, label: "Smart recommendations" },
  { icon: Compass, label: "Personalized itinerary" },
  { icon: BadgePercent, label: "Best deals" },
];

const CAPABILITIES: {
  icon: LucideIcon;
  title: string;
  description: string;
}[] = [
  {
    icon: Plane,
    title: "Search flights and hotels",
    description: "Find available travel options.",
  },
  {
    icon: MapPin,
    title: "Discover places",
    description: "Explore attractions, restaurants, and points of interest.",
  },
  {
    icon: Calendar,
    title: "Generate itineraries",
    description: "Create personalized day-by-day travel plans.",
  },
  {
    icon: Wallet,
    title: "Estimate trip costs",
    description: "Get an overview of expected travel expenses.",
  },
];

const TECH_STACK = [
  "Python",
  "FastAPI",
  "LangGraph",
  "MCP",
  "SerpApi",
  "Geoapify",
  "React",
  "TypeScript",
];

function HomePage() {
  return (
    <div className="relative min-h-screen overflow-x-clip bg-[#f1f6fd] text-foreground">
      <section className="relative">
        {/*
          Santorini hero photo covering the hero: white buildings on the left,
          sunset and sea on the right.
        */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 overflow-hidden"
        >
          <img
            src={HERO_IMAGE}
            alt=""
            className="h-full w-full object-cover object-top"
          />
          {/* Left fade so the sea side blends into the page. */}
          <div className="absolute inset-0 bg-[linear-gradient(to_right,#f1f6fd_0%,#f1f6fd_16%,rgba(241,246,253,0.85)_32%,rgba(241,246,253,0.15)_50%,rgba(241,246,253,0)_60%)]" />
          {/* Bottom fade into the page. */}
          <div className="absolute inset-x-0 bottom-0 h-28 bg-linear-to-t from-[#f1f6fd] via-[#f1f6fd]/75 to-transparent" />
        </div>

        {/* Soft clouds scattered around the background. */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 overflow-hidden"
        >
          <div className="absolute -top-12 left-1/4 h-32 w-64 rounded-full bg-white/70 blur-3xl" />
          <div className="absolute left-1/2 top-4 h-24 w-72 rounded-full bg-white/50 blur-3xl" />
          <div className="absolute -left-10 top-1/3 h-40 w-64 rounded-full bg-sky-100/70 blur-3xl" />
          <div className="absolute bottom-10 left-1/3 h-28 w-56 rounded-full bg-white/60 blur-3xl" />
          <div className="absolute right-[6%] top-6 hidden h-24 w-56 rounded-full bg-white/25 blur-3xl sm:block" />
          <div className="absolute bottom-12 right-[16%] hidden h-24 w-64 rounded-full bg-sky-100/40 blur-3xl sm:block" />
        </div>

        <div className="relative mx-auto max-w-6xl px-4 sm:px-6">
          <header className="flex items-center justify-between py-6">
            <a
              href="#"
              className="flex items-center gap-2 text-lg font-bold text-slate-900"
            >
              <Plane className="size-6 text-blue-600" />
              Travel Planning Agent
            </a>
            <div className="flex items-center gap-2">
              <Button
                asChild
                variant="outline"
                size="sm"
                className="rounded-full bg-white/70 backdrop-blur"
              >
                <Link to="/history">
                  <History className="size-4" />
                  My trips
                </Link>
              </Button>
              <Dialog>
                <DialogTrigger asChild>
                  <Button
                    variant="outline"
                    size="sm"
                    className="rounded-full bg-white/70 backdrop-blur"
                  >
                    <Info className="size-4" />
                    About
                  </Button>
                </DialogTrigger>
                <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-lg">
                  <DialogHeader>
                    <DialogTitle>Travel Planning Agent</DialogTitle>
                    <DialogDescription>
                      Your AI-powered travel planning assistant
                    </DialogDescription>
                  </DialogHeader>

                  <p className="text-sm text-muted-foreground">
                    Plan your next trip with an AI agent that searches real travel
                    options and builds a personalized itinerary.
                  </p>

                  <section className="flex flex-col gap-3">
                    <h3 className="text-sm font-semibold text-foreground">
                      What it can do
                    </h3>
                    <ul className="flex flex-col gap-3">
                      {CAPABILITIES.map(({ icon: Icon, title, description }) => (
                        <li key={title} className="flex items-start gap-3">
                          <span className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-lg bg-blue-50 text-blue-600">
                            <Icon className="size-4" />
                          </span>
                          <span className="flex flex-col">
                            <span className="text-sm font-medium text-foreground">
                              {title}
                            </span>
                            <span className="text-sm text-muted-foreground">
                              {description}
                            </span>
                          </span>
                        </li>
                      ))}
                    </ul>
                  </section>

                  <section className="flex flex-col gap-2">
                    <h3 className="text-sm font-semibold text-foreground">
                      How it works
                    </h3>
                    <p className="text-sm text-muted-foreground">
                      Powered by an AI agent built with LangGraph, using MCP
                      servers to connect external travel search and location
                      services.
                    </p>
                  </section>

                  <section className="flex flex-col gap-2">
                    <h3 className="text-sm font-semibold text-foreground">
                      Technology stack
                    </h3>
                    <ul className="flex flex-wrap gap-1.5">
                      {TECH_STACK.map((tech) => (
                        <li
                          key={tech}
                          className="rounded-full border border-border bg-muted px-2.5 py-1 text-xs font-medium text-muted-foreground"
                        >
                          {tech}
                        </li>
                      ))}
                    </ul>
                  </section>

                  <p className="border-t border-border pt-4 text-xs text-muted-foreground">
                    An AI engineering portfolio project demonstrating practical AI
                    agents, tool calling, MCP integrations, and end-to-end
                    application development.
                  </p>
                </DialogContent>
              </Dialog>
            </div>
          </header>

          <div id="about" className="max-w-2xl pb-16 pt-8 sm:pt-12">
            <h1 className="text-4xl font-extrabold leading-[1.05] tracking-tight text-slate-900 sm:text-5xl lg:text-6xl">
              Plan Your Perfect Trip
            </h1>
            <p className="mt-5 max-w-xl text-base text-slate-700 sm:text-lg">
              Tell us your travel preferences, and our AI agent will create a
              personalized travel plan for you.
            </p>
            <ul className="mt-8 flex flex-wrap gap-x-8 gap-y-3">
              {FEATURES.map(({ icon: Icon, label }) => (
                <li
                  key={label}
                  className="flex items-center gap-2 text-sm font-medium text-slate-800"
                >
                  <Icon className="size-5 text-blue-600" />
                  {label}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </section>

      <main className="relative z-10 mx-auto -mt-8 max-w-6xl px-4 pb-16 sm:px-6">
        <TripForm />
      </main>
    </div>
  );
}

function ResultsStatus({
  variant,
  title,
  message,
  onRetry,
}: {
  variant: "loading" | "error";
  title: string;
  message?: string;
  onRetry?: () => void;
}) {
  const isError = variant === "error";
  return (
    <div className="flex min-h-screen items-center justify-center bg-[#f1f6fd] px-4 py-16 text-foreground">
      <Card className="flex max-w-md flex-col items-center gap-4 rounded-3xl border-0 bg-white p-8 text-center shadow-2xl shadow-slate-900/10 ring-1 ring-slate-200/70">
        <span
          className={`flex size-14 items-center justify-center rounded-full ${
            isError ? "bg-red-50 text-red-600" : "bg-blue-50 text-blue-600"
          }`}
        >
          {isError ? (
            <TriangleAlert className="size-7" />
          ) : (
            <Loader2 className="size-7 animate-spin" />
          )}
        </span>
        <div className="flex flex-col gap-2">
          <h1 className="text-xl font-bold text-slate-900">{title}</h1>
          {message ? (
            <p className="text-sm text-muted-foreground">{message}</p>
          ) : null}
        </div>
        {onRetry ? (
          <Button className="mt-2 h-11 rounded-full px-6" onClick={onRetry}>
            <RotateCcw className="size-4" />
            Retry
          </Button>
        ) : null}
      </Card>
    </div>
  );
}

export function ResultsPage() {
  const { plan, generatedTripId, setPlan } = useTrip();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const tripId = searchParams.get("tripId");

  // A trip generated in this session already has its plan in memory (the SSE
  // `completed` result), so it must not be fetched again. Any other trip id —
  // opened from history, a direct link, or after a reload (which clears the
  // transient marker) — is loaded from the backend below.
  const hasFreshPlan = tripId !== null && generatedTripId === tripId;

  // Start in the loading state only when a saved trip must be fetched, so the
  // results UI is not shown before the stored plan arrives.
  const [loading, setLoading] = useState(tripId !== null && !hasFreshPlan);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  // Opening a saved trip loads its stored plan (a DB read, never a new run).
  // A trip generated in this session is skipped: its plan is already in memory.
  useEffect(() => {
    if (!tripId) return;
    if (generatedTripId === tripId) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    getTrip(tripId)
      .then((record) => {
        if (!cancelled) setPlan(record.plan);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(
            err instanceof ApiError
              ? err.message
              : "We couldn't open this trip. Please try again.",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [tripId, attempt, setPlan, generatedTripId]);

  if (tripId && loading) {
    return <ResultsStatus variant="loading" title="Opening your trip…" />;
  }

  if (tripId && error) {
    return (
      <ResultsStatus
        variant="error"
        title="We couldn't open this trip"
        message={error}
        onRetry={() => setAttempt((value) => value + 1)}
      />
    );
  }

  if (!plan) {
    return <NoResultsState onPlanAnother={() => navigate("/")} />;
  }

  return (
    <TripResults
      plan={plan}
      tripId={tripId}
      onPlanAnother={() => navigate("/")}
    />
  );
}

function App() {
  return (
    <Routes>
      <Route element={<RequireAccess />}>
        <Route path="/" element={<HomePage />} />
        <Route path="/results" element={<ResultsPage />} />
        <Route path="/history" element={<HistoryPage />} />
      </Route>
      <Route path="/access" element={<AccessPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export default App;
