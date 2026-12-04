"use client";

import dynamic from "next/dynamic";
import { useEffect, useRef, useState } from "react";

import PopulationSummary from "@/components/population-summary";
import HospitalSummary from "@/components/hospital-summary";
import EarthquakeSimulation from "@/components/earthquake-simulation";
import MedicalDemand from "@/components/medical-demand";
import HospitalCapacity from "@/components/hospital-capacity";
import NetworkAssessment from "@/components/network-assessment";
import AccessibilitySimulation from "@/components/accessibility-simulation";
import type { AccessibilityResult } from "@/lib/accessibility";
import type { EarthquakeExposureResult } from "@/lib/earthquake";
import type { MedicalDemandResult } from "@/lib/medical-demand";
import type { CapacityScenarioTransfer, DemandScenarioTransfer, ScenarioTransferAction } from "@/lib/scenario-transfer";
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
  { id: "assessment", label: "Assessment" },
  { id: "accessibility", label: "Accessibility" },
] as const;
type SideTabId = (typeof SIDE_TABS)[number]["id"];

export default function Dashboard() {
  const [connection, setConnection] = useState<ConnectionState>("checking");
  const [activeTab, setActiveTab] = useState<SideTabId>("population");
  const [mapVisibility, setMapVisibility] = useState<Record<SideTabId, boolean>>({
    population: true, hospitals: true, earthquake: true, demand: true, capacity: false, assessment: false, accessibility: true,
  });
  const [simulationResult, setSimulationResult] = useState<EarthquakeExposureResult | null>(null);
  const [medicalDemandResult, setMedicalDemandResult] = useState<MedicalDemandResult | null>(null);
  const [demandTransfer, setDemandTransfer] = useState<DemandScenarioTransfer | null>(null);
  const [capacityTransfer, setCapacityTransfer] = useState<CapacityScenarioTransfer | null>(null);
  const [demandImportAction, setDemandImportAction] = useState<ScenarioTransferAction<DemandScenarioTransfer> | null>(null);
  const [capacityImportAction, setCapacityImportAction] = useState<ScenarioTransferAction<CapacityScenarioTransfer> | null>(null);
  const transferActionToken = useRef(0);
  const [accessResult, setAccessResult] = useState<AccessibilityResult | null>(null);
  const [threshold, setThreshold] = useState(15);
  const [selectedGeoid, setSelectedGeoid] = useState<string | null>(null);
  const [overview, setOverview] = useState<{ population: number | null; hospitals: number | null; beds: number | null }>({ population: null, hospitals: null, beds: null });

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

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      fetch(`${apiUrl}/api/population/summary`, { signal: controller.signal }).then((response) => response.ok ? response.json() : null),
      fetch(`${apiUrl}/api/hospitals/summary`, { signal: controller.signal }).then((response) => response.ok ? response.json() : null),
    ]).then(([population, hospitals]) => setOverview({
      population: population?.tract_population_total ?? null,
      hospitals: hospitals?.summary?.hospital_count ?? null,
      beds: hospitals?.summary?.total_reported_licensed_beds ?? null,
    })).catch(() => undefined);
    return () => controller.abort();
  }, []);

  function goTo(tab: SideTabId) {
    setActiveTab(tab);
    document.getElementById(`dashboard-tab-${tab}`)?.focus();
  }

  function selectTab(tab: SideTabId) {
    setActiveTab(tab);
  }

  const mapVisible = mapVisibility[activeTab];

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
            <h1>Is your healthcare network prepared for the next emergency?</h1>
            <p className="page-intro">Explore how disruptive events could affect communities, hospital resources, and access to emergency care.</p>
          </div>
          <div className="location-tag"><span aria-hidden="true">⌖</span> LOS ANGELES COUNTY, CA</div>
        </div>

        <div className="overview-metrics" aria-label="Los Angeles County overview">
          <div><span>Estimated county population</span><strong>{overview.population == null ? "—" : new Intl.NumberFormat("en-US").format(overview.population)}</strong><small>2020–2024 ACS estimate</small></div>
          <div><span>Modeled hospitals</span><strong>{overview.hospitals == null ? "—" : new Intl.NumberFormat("en-US").format(overview.hospitals)}</strong><small>HCAI reporting network</small></div>
          <div><span>Reported licensed beds</span><strong>{overview.beds == null ? "—" : new Intl.NumberFormat("en-US").format(overview.beds)}</strong><small>Historical reported snapshot</small></div>
        </div>
        <nav className="goal-links" aria-label="Start with a planning goal">
          <button type="button" onClick={() => goTo("earthquake")}>Explore disaster exposure <span>Earthquake</span></button>
          <button type="button" onClick={() => goTo("assessment")}>Test hospital preparedness <span>Network assessment</span></button>
          <button type="button" onClick={() => goTo("accessibility")}>Analyze emergency care access <span>Palisades routes</span></button>
        </nav>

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
        <p className="page-intro">Workflow: explore the population and hospitals, review earthquake exposure, estimate demand, configure capacity, then run a network preparedness analysis. Open any step directly. Accessibility is a separate geographic vulnerability analysis.</p>

        <nav className="dashboard-tabs" role="tablist" aria-label="Dashboard functions">
          {SIDE_TABS.map((tab) => <button
            key={tab.id}
            id={`dashboard-tab-${tab.id}`}
            type="button"
            role="tab"
            aria-selected={activeTab === tab.id}
            aria-controls={`side-panel-${tab.id}`}
            className={`side-tab${activeTab === tab.id ? " side-tab-active" : ""}`}
            onClick={() => selectTab(tab.id)}
          >{tab.label}</button>)}
        </nav>
        <div className="map-visibility-control">
          <button type="button" className="map-context-toggle" aria-controls="county-map-card" aria-pressed={mapVisible} onClick={() => setMapVisibility((current) => ({ ...current, [activeTab]: !current[activeTab] }))}>
            {mapVisible ? "Hide map" : "Show map"}
          </button>
        </div>
        <div className="workspace-grid">
          <section className="map-card" id="county-map-card" aria-labelledby="map-heading" hidden={!mapVisible}>
            <div className="card-heading map-card-heading">
              <div><div className="section-kicker">{activeTab === "accessibility" ? "PALISADES REPORTED CLOSURES" : "GEOGRAPHIC OVERVIEW"}</div><h2 id="map-heading">{activeTab === "accessibility" ? "Modeled road access" : "County map"}</h2></div>
              <span className="map-badge"><span /> {activeTab === "accessibility" ? "SCENARIO" : "BASE MAP"}</span>
            </div>
            <div className="map-wrap"><CountyMap
              simulationResult={simulationResult}
              medicalDemandResult={medicalDemandResult}
              accessibilityActive={activeTab === "accessibility"}
              accessResult={activeTab === "accessibility" ? accessResult : null}
              threshold={threshold}
              selectedGeoid={selectedGeoid}
              onSelectOrigin={setSelectedGeoid}
              mapVisible={mapVisible}
              layoutKey={activeTab}
            /></div>
            <div className="map-caption"><span>{activeTab === "accessibility" ? "Western Los Angeles · OpenStreetMap" : "Los Angeles County · OpenStreetMap"}</span><span>Pan and zoom to explore</span></div>
          </section>

          <section className="analysis-panels" aria-label="Selected function">
            <div className="side-scroll">
              {/* Keep every panel mounted so scenario results and user inputs survive tab switches. */}
              <div className="side-tabpanel" role="tabpanel" id="side-panel-population" aria-labelledby="dashboard-tab-population" hidden={activeTab !== "population"}>
                <PopulationSummary />
              </div>
              <div className="side-tabpanel" role="tabpanel" id="side-panel-hospitals" aria-labelledby="dashboard-tab-hospitals" hidden={activeTab !== "hospitals"}>
                <HospitalSummary />
              </div>
              <div className="side-tabpanel" role="tabpanel" id="side-panel-earthquake" aria-labelledby="dashboard-tab-earthquake" hidden={activeTab !== "earthquake"}>
                <EarthquakeSimulation onResult={setSimulationResult} />
              </div>
              <div className="side-tabpanel" role="tabpanel" id="side-panel-demand" aria-labelledby="dashboard-tab-demand" hidden={activeTab !== "demand"}>
                <MedicalDemand onResult={setMedicalDemandResult} onScenarioReady={setDemandTransfer} onContinue={(scenario) => {
                  setDemandImportAction({ token: ++transferActionToken.current, scenario });
                  goTo("assessment");
                }} />
              </div>
              <div className="side-tabpanel" role="tabpanel" id="side-panel-capacity" aria-labelledby="dashboard-tab-capacity" hidden={activeTab !== "capacity"}>
                <HospitalCapacity onScenarioReady={setCapacityTransfer} onContinue={(scenario) => {
                  setCapacityImportAction({ token: ++transferActionToken.current, scenario });
                  goTo("assessment");
                }} />
              </div>
              <div className="side-tabpanel" role="tabpanel" id="side-panel-assessment" aria-labelledby="dashboard-tab-assessment" hidden={activeTab !== "assessment"}>
                <NetworkAssessment demandTransfer={demandTransfer} capacityTransfer={capacityTransfer} demandImportAction={demandImportAction} capacityImportAction={capacityImportAction} />
              </div>
              <div className="side-tabpanel" role="tabpanel" id="side-panel-accessibility" aria-labelledby="dashboard-tab-accessibility" hidden={activeTab !== "accessibility"}>
                <AccessibilitySimulation result={accessResult} onResult={setAccessResult} threshold={threshold} onThreshold={setThreshold} selectedGeoid={selectedGeoid} onSelect={setSelectedGeoid} />
              </div>
            </div>
          </section>
        </div>

        <footer className="page-footer">
          <span>EXPERIMENTAL MVP <span className="footer-separator">/</span> LOS ANGELES COUNTY</span>
          <span>Planning view · No live incident data</span>
        </footer>
      </section>
    </main>
  );
}
