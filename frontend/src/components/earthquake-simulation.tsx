"use client";

import { useEffect, useMemo, useState } from "react";

import type { EarthquakeExposureResult, EarthquakeScenario } from "@/lib/earthquake";
import { apiUrl } from "@/lib/api";

type Props = { onResult: (result: EarthquakeExposureResult | null) => void };
type LoadState = "loading" | "ready" | "error";

function number(value: number, digits = 0) {
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: digits }).format(value);
}

function dateTime(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? value : new Intl.DateTimeFormat("en-US", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" }).format(date) + " UTC";
}

export default function EarthquakeSimulation({ onResult }: Props) {
  const [scenarios, setScenarios] = useState<EarthquakeScenario[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [loadState, setLoadState] = useState<LoadState>("loading");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<EarthquakeExposureResult | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${apiUrl}/api/disasters/earthquakes`, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error(`Scenario list returned ${response.status}`);
        return (await response.json()) as { supported_scenarios: EarthquakeScenario[] };
      })
      .then((data) => {
        const supported = Array.isArray(data.supported_scenarios) ? data.supported_scenarios : [];
        setScenarios(supported);
        setSelectedId(supported[0]?.event_id ?? "");
        setLoadState(supported.length ? "ready" : "error");
      })
      .catch((requestError: unknown) => {
        if (requestError instanceof Error && requestError.name === "AbortError") return;
        setError("Historical earthquake scenarios are unavailable. Run the local ingestion pipeline and check the API.");
        setLoadState("error");
      });
    return () => controller.abort();
  }, []);

  const selected = useMemo(() => scenarios.find((scenario) => scenario.event_id === selectedId) ?? null, [scenarios, selectedId]);

  async function runSimulation() {
    if (!selected) return;
    setRunning(true);
    setError(null);
    try {
      const response = await fetch(`${apiUrl}/api/simulations/exposure`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ disaster_type: "earthquake", event_id: selected.event_id }),
      });
      const data = (await response.json()) as EarthquakeExposureResult | { detail?: string };
      if (!response.ok) {
        throw new Error("detail" in data ? data.detail ?? `Simulation returned ${response.status}` : `Simulation returned ${response.status}`);
      }
      const exposure = data as EarthquakeExposureResult;
      setResult(exposure);
      onResult(exposure);
    } catch (requestError: unknown) {
      setError(requestError instanceof Error ? requestError.message : "Unable to run this exposure analysis.");
    } finally {
      setRunning(false);
    }
  }

  function changeScenario(eventId: string) {
    setSelectedId(eventId);
    setResult(null);
    setError(null);
    onResult(null);
  }

  return (
    <>
      <section className="panel-card config-card" aria-labelledby="config-heading">
        <div className="card-heading">
          <div><div className="section-kicker">HISTORICAL SCENARIO</div><h2 id="config-heading">Disaster configuration</h2></div>
          <span className="step-number">01</span>
        </div>
        {loadState === "loading" && <p className="summary-status" role="status">Loading validated USGS scenarios...</p>}
        {loadState === "error" && <p className="summary-status summary-error" role="alert">{error ?? "No historical scenarios are available."}</p>}
        {loadState === "ready" && selected && (
          <>
            <label className="scenario-select-label" htmlFor="earthquake-scenario">Earthquake scenario</label>
            <select id="earthquake-scenario" className="scenario-select" value={selectedId} onChange={(event) => changeScenario(event.target.value)}>
              {scenarios.map((scenario) => (
                <option value={scenario.event_id} key={scenario.event_id}>{scenario.name} · M{scenario.magnitude.toFixed(1)}</option>
              ))}
            </select>
            <div className="event-details">
              <strong>{selected.name}</strong>
              <span>{dateTime(selected.event_timestamp)}</span>
              <span>Magnitude {selected.magnitude.toFixed(2)} {selected.magnitude_type.toUpperCase()} · depth {number(selected.depth_km, 1)} km</span>
              <span>Epicenter {number(selected.epicenter.latitude, 4)}°, {number(selected.epicenter.longitude, 4)}°</span>
              <span>ShakeMap v{selected.shakemap_version} · grid step about {number(selected.grid_resolution_degrees, 4)}°</span>
            </div>
            <button className="run-simulation-button" type="button" disabled={running} onClick={() => void runSimulation()}>
              {running ? "Loading precomputed exposure..." : "Run exposure analysis"}
            </button>
            <div className="scenario-chips" aria-label="Other scenario types"><span>Earthquake · available</span><span className="scenario-disabled">Wildfire · not implemented</span></div>
          </>
        )}
        {error && loadState === "ready" && <p className="summary-status summary-error" role="alert">{error}</p>}
      </section>

      <section className="panel-card results-card exposure-results-card" aria-labelledby="results-heading">
        <div className="card-heading">
          <div><div className="section-kicker">SPATIAL EXPOSURE · NOT DAMAGE</div><h2 id="results-heading">Simulation results</h2></div>
          <span className="step-number">02</span>
        </div>
        {!result && <div className="results-empty exposure-empty"><strong>Ready for a historical scenario</strong><p>Choose an earthquake and run the precomputed population and hospital exposure analysis.</p></div>}
        {result && (
          <div className="exposure-result-content">
            <div className="exposure-result-heading"><strong>{result.event.name}</strong><span>{result.coverage.covered_area_percent.toFixed(1)}% of county area covered</span></div>
            <div className="exposure-result-section">
              <strong>Estimated population by MMI</strong>
              {result.population_exposure.population_by_intensity.map((zone) => (
                <div className="exposure-row" key={zone.id}><span><i style={{ backgroundColor: zone.color }} />{zone.label}</span><b>{number(zone.estimated_population)}</b></div>
              ))}
              <div className="exposure-row exposure-row-muted"><span>Outside valid ShakeMap coverage</span><b>{number(result.population_exposure.population_outside_shakemap_coverage)}</b></div>
              <small>Estimated residential population; uniform distribution within each tract.</small>
            </div>
            <div className="exposure-result-section">
              <strong>Hospital network by MMI</strong>
              {result.hospital_exposure.by_intensity.map((zone) => (
                <div className="exposure-row" key={zone.id}><span>{zone.label}</span><b>{zone.hospital_count} hospitals · {zone.ed_level_reported_count} ED levels · {number(zone.total_licensed_beds)} beds</b></div>
              ))}
              <small>{result.hospital_exposure.outside_valid_shakemap_coverage_count} hospitals outside valid coverage. Exposure does not imply damage or service loss.</small>
            </div>
            <div className="exposure-limitations">
              <strong>Coverage and assumptions</strong>
              <span>{result.coverage.partially_covered_tract_count} partially covered tracts · {result.coverage.uncovered_tract_count} fully uncovered tracts</span>
              <span>Population conservation: {result.population_exposure.population_conservation.conserved ? "passed" : "failed"}</span>
              <small>{result.model_configuration.tract_geometry_basis}</small>
              {result.data_quality_warnings.map((warning) => <small className="exposure-warning" key={warning}>{warning}</small>)}
            </div>
            <small className="exposure-source">Sources: USGS ShakeMap · 2020–2024 ACS 5-Year Estimates · HCAI 2025</small>
          </div>
        )}
      </section>
    </>
  );
}
