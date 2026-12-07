import {
  BadgePercent,
  Calendar,
  Compass,
  Info,
  MapPin,
  Plane,
  Sparkles,
  Wallet,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";

import heroImage from "@/assets/santorini-sunset.png";

import { Navigate, Route, Routes, useNavigate } from "react-router-dom";

import AccessPage from "./features/access/AccessPage";
import RequireAccess from "./features/access/RequireAccess";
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

function ResultsPage() {
  const { plan } = useTrip();
  const navigate = useNavigate();

  if (!plan) {
    return <NoResultsState onPlanAnother={() => navigate("/")} />;
  }

  return <TripResults plan={plan} onPlanAnother={() => navigate("/")} />;
}

function App() {
  return (
    <Routes>
      <Route element={<RequireAccess />}>
        <Route path="/" element={<HomePage />} />
        <Route path="/results" element={<ResultsPage />} />
      </Route>
      <Route path="/access" element={<AccessPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export default App;
