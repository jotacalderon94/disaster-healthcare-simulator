"use client";

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";

import PopulationSummary from "@/components/population-summary";
import HospitalSummary from "@/components/hospital-summary";
import EarthquakeSimulation from "@/components/earthquake-simulation";
import AccessibilitySimulation from "@/components/accessibility-simulation";
import type { AccessibilityResult } from "@/lib/accessibility";
import type { EarthquakeExposureResult } from "@/lib/earthquake";
import { apiUrl } from "@/lib/api";

const CountyMap = dynamic(() => import("@/components/county-map"), {
  ssr: false,
  loading: () => <div className="map-loading">Loading Los Angeles County map…</div>,
});

type ConnectionState = "checking" | "connected" | "unavailable";

export default function Dashboard() {
  const [connection, setConnection] = useState<ConnectionState>("checking");
  const [simulationResult, setSimulationResult] = useState<EarthquakeExposureResult | null>(null);
  const [view, setView] = useState<"access" | "earthquake">("access");
  const [accessResult, setAccessResult] = useState<AccessibilityResult | null>(null);
  const [threshold, setThreshold] = useState(15);
  const [selectedGeoid, setSelectedGeoid] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${apiUrl}/api/health`, { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error("Health check failed");
        setConnection("connected");
      })
      .catch((error: unknown) => {
        if (error instanceof Error && error.name === "AbortError") return;
        setConnection("unavailable");
      });
    return () => controller.abort();
  }, []);

  const connectionLabel = {
    checking: "Checking API",
    connected: "API connected",
    unavailable: "API unavailable",
  }[connection];

  return (
    <main className="dashboard-shell">
      <header className="topbar">
        <a className="brand" href="#overview" aria-label="Resilience dashboard home">
          <span className="brand-mark" aria-hidden="true">R</span>
          <span>resilience<span className="brand-period">.</span></span>
        </a>
        <div className="topbar-meta">
          <span className="workspace-label">SIMULATION WORKSPACE</span>
          <span className={`connection-pill connection-${connection}`}>
            <span className="connection-dot" />{connectionLabel}
          </span>
        </div>
      </header>

      <section className="page-content" id="overview">
        <div className="page-heading">
          <div>
            <div className="eyebrow"><span className="eyebrow-line" /> COUNTY RESILIENCE PLANNER</div>
            <h1>Disaster response, <span>in context.</span></h1>
            <p className="page-intro">Compare reported road closures and modeled access to emergency care across western Los Angeles.</p>
          </div>
          <div className="location-tag"><span aria-hidden="true">⌖</span> LOS ANGELES COUNTY, CA</div>
        </div>

        <aside className="census-notice" role="note">
          <span className="notice-icon" aria-hidden="true">i</span>
          <div>
            <strong>This product uses the Census Bureau Data API but is not endorsed or certified by the Census Bureau.</strong>
            <span> County population uses 2020–2024 ACS estimates; the Palisades road analysis uses 2020 Census block counts.</span>
          </div>
        </aside>
        <aside className="hospital-notice" role="note">
          HCAI source: Final 2025 Hospital Annual Utilization Database. Licensed beds are reported snapshots; utilization indicators are historical proxies, not real-time capacity.
        </aside>

        <nav className="scenario-views" aria-label="Analysis view">
          <button aria-pressed={view === "access"} onClick={() => { setView("access"); setSimulationResult(null); }}>Palisades · road access</button>
          <button aria-pressed={view === "earthquake"} onClick={() => setView("earthquake")}>County · earthquake exposure</button>
        </nav>
        <div className={`workspace-grid ${view === "access" ? "access-workspace" : ""}`}>
          <section className="map-card" aria-labelledby="map-heading">
            <div className="card-heading map-card-heading">
              <div><div className="section-kicker">{view === "access" ? "GEOGRAPHIC ACCESS NETWORK" : "GEOGRAPHIC OVERVIEW"}</div><h2 id="map-heading">{view === "access" ? "Reported closures & modeled routes" : "County map"}</h2></div>
              <span className="map-badge"><span /> {view === "access" ? "SCENARIO" : "BASE MAP"}</span>
            </div>
            <div className="map-wrap"><CountyMap simulationResult={view === "earthquake" ? simulationResult : null} accessResult={view === "access" ? accessResult : null} threshold={threshold} selectedGeoid={selectedGeoid} onSelectOrigin={setSelectedGeoid} /></div>
            <div className="map-caption"><span>Los Angeles County · OpenStreetMap</span><span>Pan and zoom to explore</span></div>
          </section>

          <aside className="side-panels">
            {view === "access" ? <AccessibilitySimulation result={accessResult} onResult={setAccessResult} threshold={threshold} onThreshold={setThreshold} selectedGeoid={selectedGeoid} onSelect={setSelectedGeoid} /> : <>
              <PopulationSummary />
              <HospitalSummary />
              <EarthquakeSimulation onResult={setSimulationResult} />
            </>}
          </aside>
        </div>

        <footer className="page-footer">
          <span>EXPERIMENTAL MVP <span className="footer-separator">/</span> LOS ANGELES COUNTY</span>
          <span>Planning view · No live incident data</span>
        </footer>
      </section>
    </main>
  );
}
