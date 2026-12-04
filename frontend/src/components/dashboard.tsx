"use client";

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";

import PopulationSummary from "@/components/population-summary";
import HospitalSummary from "@/components/hospital-summary";
import EarthquakeSimulation from "@/components/earthquake-simulation";
import MedicalDemand from "@/components/medical-demand";
import HospitalCapacity from "@/components/hospital-capacity";
import type { EarthquakeExposureResult } from "@/lib/earthquake";
import type { MedicalDemandResult } from "@/lib/medical-demand";
import { apiUrl } from "@/lib/api";

const CountyMap = dynamic(() => import("@/components/county-map"), {
  ssr: false,
  loading: () => <div className="map-loading">Loading Los Angeles County map…</div>,
});

type ConnectionState = "checking" | "connected" | "unavailable";

const SIDE_TABS = [
  { id: "population", label: "Population" },
  { id: "hospitals", label: "Hospitals" },
  { id: "earthquake", label: "Earthquake" },
  { id: "demand", label: "Demand" },
  { id: "capacity", label: "Capacity" },
] as const;
type SideTabId = (typeof SIDE_TABS)[number]["id"];

export default function Dashboard() {
  const [connection, setConnection] = useState<ConnectionState>("checking");
  const [activeTab, setActiveTab] = useState<SideTabId>("population");
  const [simulationResult, setSimulationResult] = useState<EarthquakeExposureResult | null>(null);
  const [medicalDemandResult, setMedicalDemandResult] = useState<MedicalDemandResult | null>(null);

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
            <p className="page-intro">Explore how a changing landscape could shape healthcare demand across Los Angeles County.</p>
          </div>
          <div className="location-tag"><span aria-hidden="true">⌖</span> LOS ANGELES COUNTY, CA</div>
        </div>

        <aside className="census-notice" role="note">
          <span className="notice-icon" aria-hidden="true">i</span>
          <div>
            <strong>This product uses the Census Bureau Data API but is not endorsed or certified by the Census Bureau.</strong>
            <span> Population values below are ACS estimates for 2020–2024, not exact real-time counts.</span>
          </div>
        </aside>
        <aside className="hospital-notice" role="note">
          HCAI source: Final 2025 Hospital Annual Utilization Database. Licensed beds are reported snapshots; utilization indicators are historical proxies, not real-time capacity.
        </aside>

        <div className="workspace-grid">
          <section className="map-card" aria-labelledby="map-heading">
            <div className="card-heading map-card-heading">
              <div><div className="section-kicker">GEOGRAPHIC OVERVIEW</div><h2 id="map-heading">County map</h2></div>
              <span className="map-badge"><span /> BASE MAP</span>
            </div>
            <div className="map-wrap"><CountyMap simulationResult={simulationResult} medicalDemandResult={medicalDemandResult} /></div>
            <div className="map-caption"><span>Los Angeles County · OpenStreetMap</span><span>Pan and zoom to explore</span></div>
          </section>

          <aside className="side-panels">
            <div className="side-tabs" role="tablist" aria-label="Dashboard panels">
              {SIDE_TABS.map((tab) => (
                <button
                  key={tab.id}
                  id={`side-tab-${tab.id}`}
                  type="button"
                  role="tab"
                  aria-selected={activeTab === tab.id}
                  aria-controls={`side-panel-${tab.id}`}
                  className={`side-tab${activeTab === tab.id ? " side-tab-active" : ""}`}
                  onClick={() => setActiveTab(tab.id)}
                >
                  {tab.label}
                </button>
              ))}
            </div>
            <div className="side-scroll">
            {/* All panels stay mounted (hidden) so form inputs and results survive tab switches. */}
            <div className="side-tabpanel" role="tabpanel" id="side-panel-population" aria-labelledby="side-tab-population" hidden={activeTab !== "population"}>
              <PopulationSummary />
            </div>
            <div className="side-tabpanel" role="tabpanel" id="side-panel-hospitals" aria-labelledby="side-tab-hospitals" hidden={activeTab !== "hospitals"}>
              <HospitalSummary />
            </div>
            <div className="side-tabpanel" role="tabpanel" id="side-panel-earthquake" aria-labelledby="side-tab-earthquake" hidden={activeTab !== "earthquake"}>
              <EarthquakeSimulation onResult={setSimulationResult} />
            </div>
            <div className="side-tabpanel" role="tabpanel" id="side-panel-demand" aria-labelledby="side-tab-demand" hidden={activeTab !== "demand"}>
              <MedicalDemand onResult={setMedicalDemandResult} />
            </div>
            <div className="side-tabpanel" role="tabpanel" id="side-panel-capacity" aria-labelledby="side-tab-capacity" hidden={activeTab !== "capacity"}>
              <HospitalCapacity />
            </div>
            </div>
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
