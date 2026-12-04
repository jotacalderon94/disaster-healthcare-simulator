"use client";

import { useEffect, useState } from "react";

import { apiUrl } from "@/lib/api";

type Bucket = { bucket_id: string; start_hour: number; end_hour: number; proportion: number };
type Resource = {
  peak_additional_bed_requirement: number;
  concurrent_additional_bed_requirements_by_time_bucket: Array<{ bucket_id: string; peak_requirement: number; potential_shortfall_at_bucket_peak: number | null }>;
  estimated_available_beds: number | null;
  potential_bed_shortfall_at_peak: number | null;
  resource_pressure_ratio_at_peak: number | null;
  known_capacity_hospitals: number;
  total_hospitals: number;
  coverage_status: string;
};
type AssessmentResult = {
  demand: {
    total_unique_additional_patients: number;
    totals_by_severity: Record<string, number>;
    totals_by_arrival_bucket: Record<string, number>;
    arrival_bucket_order: Bucket[];
    coverage: { status: string; county_area_covered_percent?: number | null };
  };
  scenarios: Record<string, {
    emergency_department: { by_arrival_bucket: Array<{
      bucket_id: string; additional_ed_treatment_requirements: number;
      estimated_additional_ed_treatment_slots: number | null; potential_slot_shortfall: number | null;
      resource_pressure_ratio: number | null; known_capacity_hospitals: number; excluded_by_receiving_policy_hospitals: number; total_hospitals: number; coverage_status: string;
    }> };
    inpatient: { non_icu_gac: Resource; icu: Resource };
  }>;
  mitigation_changes_vs_disrupted: { inpatient: Record<string, { available_bed_change_mitigated_vs_disrupted: number | null; potential_shortfall_reduction_mitigated_vs_disrupted: number | null; comparison_valid: boolean }>; emergency_department: Array<{ bucket_id: string; potential_shortfall_reduction_mitigated_vs_disrupted: number | null; comparison_valid: boolean }> };
  assumptions_and_limitations: string[];
};

const defaults = {
  buckets: [
    { bucket_id: "0_6_hours", start_hour: 0, end_hour: 6, proportion: 0.4 },
    { bucket_id: "6_12_hours", start_hour: 6, end_hour: 12, proportion: 0.25 },
    { bucket_id: "12_24_hours", start_hour: 12, end_hour: 24, proportion: 0.2 },
    { bucket_id: "24_48_hours", start_hour: 24, end_hour: 48, proportion: 0.15 },
  ],
};
const fmt = (value: number | null | undefined, digits = 1) => value == null ? "Unknown" : new Intl.NumberFormat("en-US", { maximumFractionDigits: digits }).format(value);

export default function NetworkAssessment() {
  const [patients, setPatients] = useState(1000);
  const [geography, setGeography] = useState<"population_weighted" | "earthquake_exposure_weighted">("population_weighted");
  const [events, setEvents] = useState<Array<{ event_id: string; name: string; magnitude: number }>>([]);
  const [eventId, setEventId] = useState("");
  const [severity, setSeverity] = useState([80, 17, 3]);
  const [arrival, setArrival] = useState([40, 25, 20, 15]);
  const [reductions, setReductions] = useState([25, 25, 25]);
  const [additions, setAdditions] = useState([2, 1, 1]);
  const [duration, setDuration] = useState(4);
  const [acuteLos, setAcuteLos] = useState(72);
  const [criticalLos, setCriticalLos] = useState(120);
  const [acuteEd, setAcuteEd] = useState(1);
  const [criticalEd, setCriticalEd] = useState(1);
  const [result, setResult] = useState<AssessmentResult | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${apiUrl}/api/disasters/earthquakes`, { signal: controller.signal })
      .then((response) => response.json())
      .then((data: { supported_scenarios?: Array<{ event_id: string; name: string; magnitude: number }> }) => {
        const scenarios = data.supported_scenarios ?? [];
        setEvents(scenarios);
        setEventId(scenarios[0]?.event_id ?? "");
      })
      .catch(() => setError("Earthquake scenario list could not be loaded. Population weighted demand remains available."));
    return () => controller.abort();
  }, []);

  async function run() {
    setRunning(true); setError(null);
    const buckets: Bucket[] = defaults.buckets.map((bucket, i) => ({ ...bucket, proportion: arrival[i] / 100 }));
    const baseCapacity = {
      time_horizon_hours: 48,
      arrival_distribution: buckets,
      ed_treatment_duration_hours: duration,
      acute_inpatient_los_hours: acuteLos,
      critical_inpatient_los_hours: criticalLos,
    };
    const disruptedIntervention = {
      non_icu_gac_capacity_reduction_percent: reductions[0],
      icu_capacity_reduction_percent: reductions[1],
      ed_station_capacity_reduction_percent: reductions[2],
    };
    const request = {
      demand: {
        mode: "custom_stress_test",
        geographic_distribution: geography,
        ...(geography === "earthquake_exposure_weighted" ? { event_id: eventId } : {}),
        total_patients: patients,
        severity_distribution: { ed_only: severity[0] / 100, acute_inpatient: severity[1] / 100, critical_inpatient: severity[2] / 100 },
        arrival_distribution: buckets,
      },
      baseline: baseCapacity,
      disrupted: { ...baseCapacity, network_intervention: disruptedIntervention },
      mitigated: { ...baseCapacity, network_intervention: { ...disruptedIntervention, additional_non_icu_gac_beds: additions[0], additional_icu_beds: additions[1], additional_ed_treatment_stations: additions[2] } },
      acute_inpatient_ed_fraction: acuteEd,
      critical_inpatient_ed_fraction: criticalEd,
    };
    try {
      const response = await fetch(`${apiUrl}/api/simulations/network-assessment`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(request),
      });
      const data = await response.json() as AssessmentResult | { detail?: string };
      if (!response.ok) throw new Error("detail" in data ? data.detail ?? `Assessment returned ${response.status}` : `Assessment returned ${response.status}`);
      setResult(data as AssessmentResult);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to calculate network assessment.");
      setResult(null);
    } finally { setRunning(false); }
  }

  return <section className="panel-card network-assessment-card" aria-labelledby="network-assessment-heading">
    <div className="card-heading"><div><div className="section-kicker">DEMAND × SUPPLY · SCENARIO COMPARISON</div><h2 id="network-assessment-heading">Network assessment</h2></div><span className="step-number">07</span></div>
    <p className="assessment-note">One demand scenario is compared with baseline, disrupted, and mitigated HCAI-based resources. All counts are modeled estimates.</p>
    <label className="demand-field-label" htmlFor="assessment-patients">Additional patients seeking care<input id="assessment-patients" type="number" min="0" value={patients} onChange={(e) => setPatients(Number(e.target.value))} /></label>
    <label className="scenario-select-label" htmlFor="assessment-geography">Demand geography</label>
    <select id="assessment-geography" className="scenario-select" value={geography} onChange={(e) => setGeography(e.target.value as typeof geography)}>
      <option value="population_weighted">Population weighted</option><option value="earthquake_exposure_weighted">Earthquake exposure weighted</option>
    </select>
    {geography === "earthquake_exposure_weighted" && <select className="scenario-select" aria-label="Earthquake scenario" value={eventId} onChange={(e) => setEventId(e.target.value)}>
      {events.map((event) => <option key={event.event_id} value={event.event_id}>{event.name} · M{event.magnitude.toFixed(1)}</option>)}
    </select>}
    <details className="demand-advanced"><summary>Demand distribution and resource assumptions</summary>
      <strong>Mutually exclusive severity mix (%)</strong>
      {(["ED only", "Acute inpatient", "Critical inpatient"] as const).map((label, i) => <label className="demand-inline-field" key={label}><span>{label}</span><input type="number" min="0" max="100" value={severity[i]} onChange={(e) => setSeverity((values) => values.map((v, index) => index === i ? Number(e.target.value) : v))} /></label>)}
      <small>Must total 100%. Inpatient patients remain unique patients when ED treatment is also counted.</small>
      <strong>Arrival shares by existing bucket (%)</strong>
      {defaults.buckets.map((bucket, i) => <label className="demand-inline-field" key={bucket.bucket_id}><span>{bucket.start_hour}–{bucket.end_hour} h</span><input type="number" min="0" max="100" value={arrival[i]} onChange={(e) => setArrival((values) => values.map((v, index) => index === i ? Number(e.target.value) : v))} /></label>)}
      <strong>Fraction of inpatient arrivals requiring initial ED treatment</strong>
      <label className="demand-inline-field"><span>Acute (0–1)</span><input type="number" min="0" max="1" step="0.1" value={acuteEd} onChange={(e) => setAcuteEd(Number(e.target.value))} /></label>
      <label className="demand-inline-field"><span>Critical (0–1)</span><input type="number" min="0" max="1" step="0.1" value={criticalEd} onChange={(e) => setCriticalEd(Number(e.target.value))} /></label>
      <strong>Network capacity reductions (%)</strong>
      {["Non-ICU beds", "ICU beds", "ED stations"].map((label, i) => <label className="demand-inline-field" key={label}><span>{label}</span><input type="number" min="0" max="100" value={reductions[i]} onChange={(e) => setReductions((values) => values.map((v, index) => index === i ? Number(e.target.value) : v))} /></label>)}
      <strong>Additional mitigation resources per hospital</strong>
      {["Non-ICU beds", "ICU beds", "ED stations"].map((label, i) => <label className="demand-inline-field" key={label}><span>{label}</span><input type="number" min="0" value={additions[i]} onChange={(e) => setAdditions((values) => values.map((v, index) => index === i ? Number(e.target.value) : v))} /></label>)}
      <small>Uses the existing network intervention: each addition applies at every modeled hospital; closed facilities ignore surge additions.</small>
      <label className="demand-inline-field"><span>ED treatment duration (hours)</span><input type="number" min="0.1" step="0.5" value={duration} onChange={(e) => setDuration(Number(e.target.value))} /></label>
      <label className="demand-inline-field"><span>Acute inpatient LOS (hours)</span><input type="number" min="0.1" value={acuteLos} onChange={(e) => setAcuteLos(Number(e.target.value))} /></label>
      <label className="demand-inline-field"><span>Critical inpatient LOS (hours)</span><input type="number" min="0.1" value={criticalLos} onChange={(e) => setCriticalLos(Number(e.target.value))} /></label>
    </details>
    <button className="run-simulation-button" type="button" disabled={running || (geography === "earthquake_exposure_weighted" && !eventId)} onClick={run}>{running ? "Assessing network…" : "Run network assessment"}</button>
    {error && <p className="demand-warning" role="alert">{error}</p>}
    {result && <div className="assessment-results">
      <div className="assessment-demand-total"><span>Unique additional demand</span><strong>{fmt(result.demand.total_unique_additional_patients, 0)}</strong><small>ED treatment counts below are resource uses by these same patients.</small></div>
      <div className="assessment-scenarios">{(["baseline", "disrupted", "mitigated"] as const).map((name) => {
        const scenario = result.scenarios[name];
        return <section className="assessment-scenario" key={name}><h3>{name}</h3>
          <div className="assessment-metrics"><div><span>Non-ICU peak / available</span><strong>{fmt(scenario.inpatient.non_icu_gac.peak_additional_bed_requirement)} / {fmt(scenario.inpatient.non_icu_gac.estimated_available_beds)}</strong><small>Potential shortfall: {fmt(scenario.inpatient.non_icu_gac.potential_bed_shortfall_at_peak)} · pressure {scenario.inpatient.non_icu_gac.resource_pressure_ratio_at_peak == null ? "—" : `${fmt(scenario.inpatient.non_icu_gac.resource_pressure_ratio_at_peak, 2)}×`} · {scenario.inpatient.non_icu_gac.known_capacity_hospitals}/{scenario.inpatient.non_icu_gac.total_hospitals} known</small></div>
            <div><span>ICU peak / available</span><strong>{fmt(scenario.inpatient.icu.peak_additional_bed_requirement)} / {fmt(scenario.inpatient.icu.estimated_available_beds)}</strong><small>Potential shortfall: {fmt(scenario.inpatient.icu.potential_bed_shortfall_at_peak)} · pressure {scenario.inpatient.icu.resource_pressure_ratio_at_peak == null ? "—" : `${fmt(scenario.inpatient.icu.resource_pressure_ratio_at_peak, 2)}×`} · {scenario.inpatient.icu.known_capacity_hospitals}/{scenario.inpatient.icu.total_hospitals} known</small></div></div>
          <div className="assessment-ed-table"><strong>Concurrent bed requirements by time bucket (non-ICU / ICU)</strong>{scenario.inpatient.non_icu_gac.concurrent_additional_bed_requirements_by_time_bucket.map((row, index) => <div className="assessment-ed-row" key={row.bucket_id}><span>{row.bucket_id.replaceAll("_", " ")}</span><span>{fmt(row.peak_requirement)} / {fmt(scenario.inpatient.icu.concurrent_additional_bed_requirements_by_time_bucket[index]?.peak_requirement)}</span><b>potential shortfall {fmt(row.potential_shortfall_at_bucket_peak)} / {fmt(scenario.inpatient.icu.concurrent_additional_bed_requirements_by_time_bucket[index]?.potential_shortfall_at_bucket_peak)}</b></div>)}</div>
          <div className="assessment-ed-table"><strong>ED treatment by arrival bucket</strong>{scenario.emergency_department.by_arrival_bucket.map((row) => <div className="assessment-ed-row" key={row.bucket_id}><span>{row.bucket_id.replaceAll("_", " ")}</span><span>{fmt(row.additional_ed_treatment_requirements)} req / {fmt(row.estimated_additional_ed_treatment_slots)} slots</span><b>short {fmt(row.potential_slot_shortfall)} · {row.resource_pressure_ratio == null ? "—" : `${fmt(row.resource_pressure_ratio, 2)}×`}</b></div>)}<small>Slots include {scenario.emergency_department.by_arrival_bucket[0]?.known_capacity_hospitals} hospitals with known eligible estimates; {scenario.emergency_department.by_arrival_bucket[0]?.excluded_by_receiving_policy_hospitals} excluded by the existing receiving policy.</small></div>
        </section>;
      })}</div>
      <div className="assessment-improvement"><strong>Mitigation change vs. disruption</strong><span>Non-ICU shortfall reduction: {fmt(result.mitigation_changes_vs_disrupted.inpatient.non_icu_gac.potential_shortfall_reduction_mitigated_vs_disrupted)}</span><span>ICU shortfall reduction: {fmt(result.mitigation_changes_vs_disrupted.inpatient.icu.potential_shortfall_reduction_mitigated_vs_disrupted)}</span><span>ED shortfall reduction by bucket: {result.mitigation_changes_vs_disrupted.emergency_department.map((row) => `${row.bucket_id}: ${fmt(row.potential_shortfall_reduction_mitigated_vs_disrupted)}`).join(" · ")}</span></div>
      <p className="assessment-note">Demand coverage: {result.demand.coverage.status}{result.demand.coverage.county_area_covered_percent != null ? ` · ${fmt(result.demand.coverage.county_area_covered_percent)}% area` : ""}. Partial resource coverage is not a definitive countywide shortage. No geographic accessibility, patient allocation, ED queue, or outcome is inferred.</p>
      <details className="demand-advanced"><summary>Assumptions and limitations</summary><ul>{result.assumptions_and_limitations.map((item) => <li key={item}>{item}</li>)}</ul></details>
    </div>}
  </section>;
}
