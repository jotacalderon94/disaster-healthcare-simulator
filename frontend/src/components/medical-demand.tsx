"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { apiUrl } from "@/lib/api";
import type { DemandMode, GeographicDistribution, MedicalDemandResult, SeverityCategory } from "@/lib/medical-demand";
import type { EarthquakeScenario } from "@/lib/earthquake";
import type { DemandScenarioTransfer } from "@/lib/scenario-transfer";

type Props = {
  onResult: (result: MedicalDemandResult | null) => void;
  onScenarioReady: (scenario: DemandScenarioTransfer | null) => void;
  onContinue: (scenario: DemandScenarioTransfer) => void;
};
type LoadState = "loading" | "ready" | "error";
type SeverityValues = Record<SeverityCategory, number>;
type IntensityBinId =
  | "mmi_below_4_5"
  | "mmi_4_5_to_5_5"
  | "mmi_5_5_to_6_5"
  | "mmi_6_5_to_7_5"
  | "mmi_7_5_to_8_5"
  | "mmi_8_5_and_above";

const initialSeverity: SeverityValues = { ed_only: 80, acute_inpatient: 17, critical_inpatient: 3 };
const initialArrival = [40, 25, 20, 15];
const intensityLabels: Array<{ id: IntensityBinId; label: string; defaultWeight: number }> = [
  { id: "mmi_below_4_5", label: "Below 4.5", defaultWeight: 0 },
  { id: "mmi_4_5_to_5_5", label: "4.5 to <5.5", defaultWeight: 1 },
  { id: "mmi_5_5_to_6_5", label: "5.5 to <6.5", defaultWeight: 2 },
  { id: "mmi_6_5_to_7_5", label: "6.5 to <7.5", defaultWeight: 5 },
  { id: "mmi_7_5_to_8_5", label: "7.5 to <8.5", defaultWeight: 15 },
  { id: "mmi_8_5_and_above", label: "8.5 and above", defaultWeight: 40 },
];
const arrivalBuckets = [
  { bucket_id: "0_6_hours", start_hour: 0, end_hour: 6, label: "0–6 hours" },
  { bucket_id: "6_12_hours", start_hour: 6, end_hour: 12, label: "6–12 hours" },
  { bucket_id: "12_24_hours", start_hour: 12, end_hour: 24, label: "12–24 hours" },
  { bucket_id: "24_48_hours", start_hour: 24, end_hour: 48, label: "24–48 hours" },
];

function number(value: number, digits = 1) {
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: digits }).format(value);
}

export default function MedicalDemand({ onResult, onScenarioReady, onContinue }: Props) {
  const [mode, setMode] = useState<DemandMode>("custom_stress_test");
  const [geographicDistribution, setGeographicDistribution] = useState<GeographicDistribution>("population_weighted");
  const [scenarios, setScenarios] = useState<EarthquakeScenario[]>([]);
  const [eventId, setEventId] = useState("");
  const [referenceEventId, setReferenceEventId] = useState("");
  const [loadState, setLoadState] = useState<LoadState>("loading");
  const [totalPatients, setTotalPatients] = useState(1000);
  const [referencePatients, setReferencePatients] = useState(1000);
  const [referenceBasis, setReferenceBasis] = useState<"patients_seeking_care" | "people_needing_medical_attention">("patients_seeking_care");
  const [careSeekingFraction, setCareSeekingFraction] = useState(0.5);
  const [referenceSource, setReferenceSource] = useState("");
  const [referencePeriod, setReferencePeriod] = useState("");
  const [referenceOutcome, setReferenceOutcome] = useState("Patients seeking care");
  const [referenceCoverage, setReferenceCoverage] = useState("Los Angeles County");
  const [scaleByExposure, setScaleByExposure] = useState(false);
  const [demandMultiplier, setDemandMultiplier] = useState(1);
  const [severity, setSeverity] = useState<SeverityValues>(initialSeverity);
  const [arrival, setArrival] = useState(initialArrival);
  const [weights, setWeights] = useState<Record<IntensityBinId, number>>(
    Object.fromEntries(intensityLabels.map((item) => [item.id, item.defaultWeight])) as Record<IntensityBinId, number>,
  );
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<MedicalDemandResult | null>(null);
  const [successfulTransfer, setSuccessfulTransfer] = useState<DemandScenarioTransfer | null>(null);
  const resultsRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!result) return;
    const frame = requestAnimationFrame(() => resultsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
    return () => cancelAnimationFrame(frame);
  }, [result]);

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
        setEventId(supported[0]?.event_id ?? "");
        setReferenceEventId(supported[0]?.event_id ?? "");
        setLoadState(supported.length ? "ready" : "error");
      })
      .catch((requestError: unknown) => {
        if (requestError instanceof Error && requestError.name === "AbortError") return;
        setError("Earthquake scenarios are unavailable. Population-weighted custom scenarios can still run.");
        setLoadState("error");
      });
    return () => controller.abort();
  }, []);

  const eventOptions = useMemo(() => scenarios.map((scenario) => (
    <option key={scenario.event_id} value={scenario.event_id}>{scenario.name} · M{scenario.magnitude.toFixed(1)}</option>
  )), [scenarios]);
  const needsEarthquake = mode === "historical_reference" || geographicDistribution === "earthquake_exposure_weighted";
  const historicalReferenceReady = mode !== "historical_reference" || Boolean(
    referenceSource.trim() && referencePeriod.trim() && referenceCoverage.trim() && referenceOutcome.trim(),
  );

  function switchMode(nextMode: DemandMode) {
    setMode(nextMode);
    setResult(null);
    setError(null);
    onResult(null);
    if (nextMode === "historical_reference") setGeographicDistribution("earthquake_exposure_weighted");
  }

  async function runModel() {
    setRunning(true);
    setError(null);
    const needsEvent = mode === "historical_reference" || geographicDistribution === "earthquake_exposure_weighted";
    const request: Record<string, unknown> = {
      mode,
      geographic_distribution: geographicDistribution,
      severity_distribution: {
        ed_only: severity.ed_only / 100,
        acute_inpatient: severity.acute_inpatient / 100,
        critical_inpatient: severity.critical_inpatient / 100,
      },
      arrival_distribution: arrivalBuckets.map((bucket, index) => ({
        bucket_id: bucket.bucket_id,
        start_hour: bucket.start_hour,
        end_hour: bucket.end_hour,
        proportion: arrival[index] / 100,
      })),
      intensity_weights: weights,
    };
    if (needsEvent) request.event_id = eventId;
    if (mode === "custom_stress_test") {
      request.total_patients = totalPatients;
    } else {
      request.historical_reference = {
        reference_value_patients: referencePatients,
        demand_basis: referenceBasis,
        source_reference: referenceSource || "User supplied scenario anchor; no project-verified demand source is bundled",
        reference_event_id: referenceEventId,
        geographic_coverage: referenceCoverage,
        observation_period: referencePeriod || "Not specified by user",
        outcome_measured: referenceOutcome,
        known_limitations: ["Reference value and metadata are supplied by the user and are not independently verified by this application."],
        verified: false,
      };
      request.demand_multiplier = demandMultiplier;
      request.scale_by_relative_exposure = scaleByExposure;
      if (referenceBasis === "people_needing_medical_attention") request.care_seeking_fraction = careSeekingFraction;
    }
    try {
      const response = await fetch(`${apiUrl}/api/simulations/medical-demand`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(request),
      });
      const data = await response.json() as MedicalDemandResult | { detail?: string };
      if (!response.ok) throw new Error("detail" in data ? data.detail ?? `Demand model returned ${response.status}` : `Demand model returned ${response.status}`);
      const demand = data as MedicalDemandResult;
      setResult(demand);
      onResult(demand);
      const transfer: DemandScenarioTransfer = {
        label: `${number(demand.total_estimated_medical_demand, 0)}-patient ${demand.geographic_distribution.replaceAll("_", " ")} scenario${demand.event?.name ? ` · ${demand.event.name}` : ""}`,
        supported: demand.mode === "custom_stress_test",
        ...(demand.mode === "historical_reference" ? { unsupportedReason: "Historical-reference inputs are not fully represented by Assessment controls. No partial import is available." } : {}),
        request,
      };
      setSuccessfulTransfer(transfer);
      onScenarioReady(transfer);
    } catch (requestError: unknown) {
      setError(requestError instanceof Error ? requestError.message : "Unable to calculate medical demand.");
      // Preserve the last successful result and its transferable request.
    } finally {
      setRunning(false);
    }
  }

  return (
    <section className="panel-card medical-demand-card" aria-labelledby="medical-demand-heading">
      <div className="card-heading">
        <div><div className="section-kicker">HYPOTHETICAL 48-HOUR SCENARIO</div><h2 id="medical-demand-heading">What if more people needed care?</h2></div>
        <span className="step-number">03</span>
      </div>
      {result && <button className="jump-results-button" type="button" onClick={() => resultsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })}>Jump to latest results</button>}
      <p className="demand-introduction">Test how an additional group of people seeking healthcare could be distributed across the county and over time. This stress test supports preparedness planning; it is not a prediction of actual patients.</p>

      <label className="scenario-select-label" htmlFor="demand-mode">Scenario mode</label>
      <select id="demand-mode" className="scenario-select" value={mode} onChange={(event) => switchMode(event.target.value as DemandMode)}>
        <option value="historical_reference">Historical reference</option>
        <option value="custom_stress_test">Custom stress test</option>
      </select>

      {mode === "custom_stress_test" && (
        <label className="demand-field-label" htmlFor="additional-patients">
          Additional patients seeking healthcare
          <input id="additional-patients" type="number" min="0" step="1" value={totalPatients} onChange={(event) => setTotalPatients(Number(event.target.value))} />
        </label>
      )}

      <label className="scenario-select-label" htmlFor="demand-geography">How should people be distributed geographically?</label>
      <select
        id="demand-geography"
        className="scenario-select"
        value={geographicDistribution}
        disabled={mode === "historical_reference"}
        onChange={(event) => setGeographicDistribution(event.target.value as GeographicDistribution)}
      >
        <option value="population_weighted">Population weighted</option>
        <option value="earthquake_exposure_weighted">Earthquake exposure weighted</option>
      </select>
      <small className="demand-form-hint">Population weighted follows estimated residents. Earthquake exposure weighted uses the selected historical shaking scenario and its available exposure coverage.</small>

      {(mode === "historical_reference" || geographicDistribution === "earthquake_exposure_weighted") && (
        <>
          <label className="scenario-select-label" htmlFor="demand-earthquake">Earthquake scenario</label>
          <select id="demand-earthquake" className="scenario-select" value={eventId} onChange={(event) => setEventId(event.target.value)} disabled={loadState !== "ready"}>
            {eventOptions}
          </select>
        </>
      )}

      {mode === "historical_reference" && (
        <div className="demand-reference-fields">
          <div className="demand-experimental-note">
            No verified countywide demand reference is included with this project. Supply a reference value and details; unverified inputs are labeled assumption-based.
          </div>
          <label className="demand-field-label" htmlFor="reference-patients">Reference patient count<input id="reference-patients" type="number" min="0" step="1" value={referencePatients} onChange={(event) => setReferencePatients(Number(event.target.value))} /></label>
          <label className="scenario-select-label" htmlFor="reference-basis">Reference outcome basis</label>
          <select id="reference-basis" className="scenario-select" value={referenceBasis} onChange={(event) => setReferenceBasis(event.target.value as typeof referenceBasis)}>
            <option value="patients_seeking_care">Patients seeking care</option>
            <option value="people_needing_medical_attention">People needing medical attention</option>
          </select>
          <label className="demand-field-label" htmlFor="reference-event">Reference earthquake</label>
          <select id="reference-event" className="scenario-select" value={referenceEventId} onChange={(event) => setReferenceEventId(event.target.value)} disabled={loadState !== "ready"}>{eventOptions}</select>
          <label className="demand-field-label" htmlFor="reference-source">Source reference<input id="reference-source" value={referenceSource} onChange={(event) => setReferenceSource(event.target.value)} placeholder="Report, dataset, or scenario source" /></label>
          <label className="demand-field-label" htmlFor="reference-period">Observation period<input id="reference-period" value={referencePeriod} onChange={(event) => setReferencePeriod(event.target.value)} placeholder="Dates or reporting period" /></label>
          <label className="demand-field-label" htmlFor="reference-coverage">Geographic coverage<input id="reference-coverage" value={referenceCoverage} onChange={(event) => setReferenceCoverage(event.target.value)} /></label>
          <label className="demand-field-label" htmlFor="reference-outcome">Outcome measured<input id="reference-outcome" value={referenceOutcome} onChange={(event) => setReferenceOutcome(event.target.value)} /></label>
          {referenceBasis === "people_needing_medical_attention" && (
            <label className="demand-field-label" htmlFor="care-seeking-fraction">Care-seeking fraction<input id="care-seeking-fraction" type="number" min="0" max="1" step="0.01" value={careSeekingFraction} onChange={(event) => setCareSeekingFraction(Number(event.target.value))} /><small>Applied once to people needing care.</small></label>
          )}
          <label className="demand-check-label"><input type="checkbox" checked={scaleByExposure} onChange={(event) => setScaleByExposure(event.target.checked)} />Scale by relative weighted exposure <small>Unvalidated modeling assumption</small></label>
          <label className="demand-field-label" htmlFor="demand-multiplier">Demand multiplier<input id="demand-multiplier" type="number" min="0" step="0.1" value={demandMultiplier} onChange={(event) => setDemandMultiplier(Number(event.target.value))} /></label>
        </div>
      )}

      <details className="demand-advanced" open={advancedOpen} onToggle={(event) => setAdvancedOpen(event.currentTarget.open)}>
        <summary>Advanced scenario parameters</summary>
        <strong>Mutually exclusive patient categories (%)</strong>
        {(["ed_only", "acute_inpatient", "critical_inpatient"] as const).map((category) => (
          <label className="demand-inline-field" key={category}>
            <span>{category.replaceAll("_", " ")}</span>
            <input type="number" min="0" max="100" step="1" value={severity[category]} onChange={(event) => setSeverity((current) => ({ ...current, [category]: Number(event.target.value) }))} />
          </label>
        ))}
        <small>Must sum to 100%. Acute and critical inpatient patients remain unique patients and may also use ED resources.</small>
        <strong>Arrival proportions across 48 hours (%)</strong>
        {arrivalBuckets.map((bucket, index) => (
          <label className="demand-inline-field" key={bucket.bucket_id}>
            <span>{bucket.label}</span>
            <input type="number" min="0" max="100" step="1" value={arrival[index]} onChange={(event) => setArrival((current) => current.map((value, i) => i === index ? Number(event.target.value) : value))} />
          </label>
        ))}
        <small>Must sum to 100%. The same timing distribution is used for each severity.</small>
        {geographicDistribution === "earthquake_exposure_weighted" && (
          <>
            <strong>Experimental MMI weights</strong>
            {intensityLabels.map((item) => (
              <label className="demand-inline-field" key={item.id}>
                <span>{item.label}</span>
                <input type="number" min="0" step="0.1" value={weights[item.id]} onChange={(event) => setWeights((current) => ({ ...current, [item.id]: Number(event.target.value) }))} />
              </label>
            ))}
            <small>Weights are experimental relative scores, not injury probabilities.</small>
          </>
        )}
      </details>

      {mode === "historical_reference" && !historicalReferenceReady && <small className="demand-form-hint">Enter the reference source and observation period before running this assumption-based scenario.</small>}
      <button className="run-simulation-button" type="button" onClick={() => void runModel()} disabled={running || (needsEarthquake && loadState !== "ready") || !historicalReferenceReady}>
        {running ? "Calculating demand…" : "Run medical demand model"}
      </button>
      {error && <p className="summary-status summary-error" role="alert">{error}</p>}

      {!result && !error && <div className="results-empty demand-empty"><strong>Demand model ready</strong><p>Demand estimates are separate from hospital capacity and patient allocation.</p></div>}
      {result && (
        <div className="exposure-result-content demand-result" ref={resultsRef} tabIndex={-1}>
          <div className="exposure-result-heading"><strong>{number(result.total_estimated_medical_demand)} unique additional patients</strong><span>{result.mode === "custom_stress_test" ? "Hypothetical stress test" : "User supplied reference"}</span></div>
          {result.total_estimated_medical_need !== null && <small>Estimated medical need before care-seeking: {number(result.total_estimated_medical_need)} people</small>}
          <div className="exposure-result-section">
            <strong>Patients by category</strong>
              {result.severity_category_order.map((category) => {
                const titles: Record<SeverityCategory, string> = { ed_only: "Emergency department only", acute_inpatient: "Non-critical inpatient care", critical_inpatient: "Critical inpatient care" };
                const value = result.demand_totals_by_severity[category];
                const share = result.total_estimated_medical_demand > 0 ? value / result.total_estimated_medical_demand * 100 : 0;
                return <div className="demand-category-row" key={category}><div className="exposure-row"><span>{titles[category]}</span><b>{number(value)}</b></div><div className="exposure-bar-track"><i style={{ width: `${share}%` }} /></div></div>;
              })}
              <small>These categories count unique patients. Inpatient categories may also need ED treatment, so ED resource requirements can include them too.</small>
          </div>
          <div className="exposure-result-section">
            <strong>Arrival across the simulation horizon</strong>
            {result.arrival_bucket_order.map((bucket) => (
              <div className="exposure-row exposure-bar-row" key={bucket.bucket_id}><span>{bucket.start_hour}–{bucket.end_hour} hours</span><div className="exposure-bar-track"><i style={{ width: `${result.total_estimated_medical_demand > 0 ? result.demand_totals_by_arrival_bucket[bucket.bucket_id] / result.total_estimated_medical_demand * 100 : 0}%` }} /></div><b>{number(result.demand_totals_by_arrival_bucket[bucket.bucket_id])}</b></div>
            ))}
            {result.total_estimated_medical_demand > 0 && <small>Largest arrival group: {(() => { const top = result.arrival_bucket_order.reduce((best, bucket) => result.demand_totals_by_arrival_bucket[bucket.bucket_id] > result.demand_totals_by_arrival_bucket[best.bucket_id] ? bucket : best, result.arrival_bucket_order[0]); return `${top.start_hour}–${top.end_hour} hours (${number(result.demand_totals_by_arrival_bucket[top.bucket_id])} modeled patients)`; })()}.</small>}
          </div>
          {result.coverage.status === "incomplete" && <p className="demand-warning">{number(result.coverage.population_outside_shakemap_coverage ?? 0)} residents are outside valid ShakeMap coverage; their exposure and demand are unknown.</p>}
          <div className="exposure-limitations">
            <strong>Assumptions and limitations</strong>
            <span>Calibration: {result.scenario_metadata.calibration_status.replaceAll("_", " ")}</span>
            {result.assumptions_and_warnings.map((warning) => <small key={warning}>{warning}</small>)}
          </div>
          <p className="demand-map-action">To see where demand is distributed, turn on the <strong>Medical demand</strong> layer in the map controls.</p>
          {result.mode === "custom_stress_test" && successfulTransfer?.supported ? <button className="run-simulation-button" type="button" onClick={() => onContinue(successfulTransfer)}>Use this demand scenario in Assessment →</button> : <p className="demand-form-hint">This historical-reference setup cannot be imported as a complete Assessment scenario yet. No partial transfer was made.</p>}
        </div>
      )}
    </section>
  );
}
