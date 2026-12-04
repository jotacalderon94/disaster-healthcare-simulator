"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiUrl } from "@/lib/api";
import type { CapacityScenarioTransfer, DemandScenarioTransfer, ScenarioTransferAction } from "@/lib/scenario-transfer";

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
type EdBucket = {
  bucket_id: string;
  additional_ed_treatment_requirements: number;
  estimated_additional_ed_treatment_slots: number | null;
  potential_slot_shortfall: number | null;
  resource_pressure_ratio: number | null;
  known_capacity_hospitals: number;
  excluded_by_receiving_policy_hospitals: number;
  total_hospitals: number;
  coverage_status: string;
};
type AssessmentScenario = {
  emergency_department: { by_arrival_bucket: EdBucket[] };
  inpatient: { non_icu_gac: Resource; icu: Resource };
};
type AssessmentResult = {
  demand: {
    total_unique_additional_patients: number;
    totals_by_severity: Record<string, number>;
    totals_by_arrival_bucket: Record<string, number>;
    arrival_bucket_order: Bucket[];
    coverage: { status: string; county_area_covered_percent?: number | null };
  };
  scenarios: Record<"baseline" | "disrupted" | "mitigated", AssessmentScenario>;
  mitigation_changes_vs_disrupted: {
    inpatient: Record<string, { available_bed_change_mitigated_vs_disrupted: number | null; potential_shortfall_reduction_mitigated_vs_disrupted: number | null; comparison_valid: boolean }>;
    emergency_department: Array<{ bucket_id: string; potential_shortfall_reduction_mitigated_vs_disrupted: number | null; comparison_valid: boolean }>;
  };
  resource_requirements: Record<"disrupted" | "mitigated", {
    emergency_department: {
      additional_treatment_slots: number | null;
      critical_interval: string | null;
      theoretical_station_lower_bound: number | null;
      model_verified_additional_stations_per_hospital: number | null;
      validation_scope: string;
      has_unknown_or_excluded_capacity: boolean;
    };
    inpatient: Record<"non_icu_gac" | "icu", {
      peak_concurrent_shortfall_beds: number | null;
      additional_beds_lower_bound: number | null;
      model_verified_additional_beds_per_hospital: number | null;
      validation_scope: string;
      has_unknown_capacity: boolean;
    }>;
  }>;
  assumptions_and_limitations: string[];
};

const scenarioNames = ["baseline", "disrupted", "mitigated"] as const;
const defaults = {
  buckets: [
    { bucket_id: "0_6_hours", start_hour: 0, end_hour: 6, proportion: 0.4 },
    { bucket_id: "6_12_hours", start_hour: 6, end_hour: 12, proportion: 0.25 },
    { bucket_id: "12_24_hours", start_hour: 12, end_hour: 24, proportion: 0.2 },
    { bucket_id: "24_48_hours", start_hour: 24, end_hour: 48, proportion: 0.15 },
  ],
};
const fmt = (value: number | null | undefined, digits = 1) => value == null || !Number.isFinite(value)
  ? "Unknown"
  : new Intl.NumberFormat("en-US", { maximumFractionDigits: digits }).format(value);

type ComparisonRow = {
  key: string;
  resource: string;
  interval: string;
  unit: "beds" | "ED slots";
  requirement: number;
  baselineCapacity: number | null;
  baselineShortfall: number | null;
  disruptedCapacity: number | null;
  disruptedShortfall: number | null;
  mitigatedCapacity: number | null;
  mitigatedShortfall: number | null;
  disruptedPressure: number | null;
  baselinePressure: number | null;
  mitigatedPressure: number | null;
  reduction: number | null;
  comparisonValid: boolean;
  known: string;
};

function comparisonRows(result: AssessmentResult): ComparisonRow[] {
  const rows: ComparisonRow[] = [];
  const addBedRow = (key: "non_icu_gac" | "icu", resource: string) => {
    const baseline = result.scenarios.baseline.inpatient[key];
    const disrupted = result.scenarios.disrupted.inpatient[key];
    const mitigated = result.scenarios.mitigated.inpatient[key];
    const comparison = result.mitigation_changes_vs_disrupted.inpatient[key];
    rows.push({
      key,
      resource,
      interval: `${[...disrupted.concurrent_additional_bed_requirements_by_time_bucket].sort((a, b) => b.peak_requirement - a.peak_requirement)[0]?.bucket_id.replaceAll("_", " ") ?? "Unknown interval"} peak concurrent need`,
      unit: "beds",
      requirement: disrupted.peak_additional_bed_requirement,
      baselineCapacity: baseline.estimated_available_beds,
      baselineShortfall: baseline.potential_bed_shortfall_at_peak,
      disruptedCapacity: disrupted.estimated_available_beds,
      disruptedShortfall: disrupted.potential_bed_shortfall_at_peak,
      mitigatedCapacity: mitigated.estimated_available_beds,
      mitigatedShortfall: mitigated.potential_bed_shortfall_at_peak,
      disruptedPressure: disrupted.resource_pressure_ratio_at_peak,
      baselinePressure: baseline.resource_pressure_ratio_at_peak,
      mitigatedPressure: mitigated.resource_pressure_ratio_at_peak,
      reduction: comparison.potential_shortfall_reduction_mitigated_vs_disrupted,
      comparisonValid: comparison.comparison_valid,
      known: `${disrupted.known_capacity_hospitals}/${disrupted.total_hospitals} hospitals report known capacity`,
    });
  };
  addBedRow("non_icu_gac", "Non-ICU general acute care beds");
  addBedRow("icu", "Intensive care unit (ICU) beds");
  result.scenarios.disrupted.emergency_department.by_arrival_bucket.forEach((disrupted, index) => {
    const baseline = result.scenarios.baseline.emergency_department.by_arrival_bucket[index];
    const mitigated = result.scenarios.mitigated.emergency_department.by_arrival_bucket[index];
    const comparison = result.mitigation_changes_vs_disrupted.emergency_department.find((item) => item.bucket_id === disrupted.bucket_id);
    rows.push({
      key: disrupted.bucket_id,
      resource: "Emergency department treatment slots",
      interval: `${disrupted.bucket_id.replaceAll("_", " ")} arrival bucket`,
      unit: "ED slots",
      requirement: disrupted.additional_ed_treatment_requirements,
      baselineCapacity: baseline?.estimated_additional_ed_treatment_slots ?? null,
      baselineShortfall: baseline?.potential_slot_shortfall ?? null,
      disruptedCapacity: disrupted.estimated_additional_ed_treatment_slots,
      disruptedShortfall: disrupted.potential_slot_shortfall,
      mitigatedCapacity: mitigated?.estimated_additional_ed_treatment_slots ?? null,
      mitigatedShortfall: mitigated?.potential_slot_shortfall ?? null,
      disruptedPressure: disrupted.resource_pressure_ratio,
      baselinePressure: baseline?.resource_pressure_ratio ?? null,
      mitigatedPressure: mitigated?.resource_pressure_ratio ?? null,
      reduction: comparison?.potential_shortfall_reduction_mitigated_vs_disrupted ?? null,
      comparisonValid: comparison?.comparison_valid ?? false,
      known: `${disrupted.known_capacity_hospitals}/${disrupted.total_hospitals} hospitals eligible with known ED capacity; ${disrupted.excluded_by_receiving_policy_hospitals} excluded by receiving policy`,
    });
  });
  return rows;
}

function pressureLabel(ratio: number | null) {
  return ratio == null ? "Unknown" : `${fmt(ratio * 100, 0)}% of estimated capacity`;
}

type Props = {
  demandTransfer: DemandScenarioTransfer | null;
  capacityTransfer: CapacityScenarioTransfer | null;
  demandImportAction: ScenarioTransferAction<DemandScenarioTransfer> | null;
  capacityImportAction: ScenarioTransferAction<CapacityScenarioTransfer> | null;
};

export default function NetworkAssessment({ demandTransfer, capacityTransfer, demandImportAction, capacityImportAction }: Props) {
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
  const [importedDemand, setImportedDemand] = useState<DemandScenarioTransfer | null>(null);
  const [importedCapacity, setImportedCapacity] = useState<CapacityScenarioTransfer | null>(null);
  const [importedLabel, setImportedLabel] = useState<string | null>(null);
  const importedDemandRef = useRef<DemandScenarioTransfer | null>(null);
  const importedCapacityRef = useRef<CapacityScenarioTransfer | null>(null);
  const [resultsNeedRefresh, setResultsNeedRefresh] = useState(false);
  const [result, setResult] = useState<AssessmentResult | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const resultsRef = useRef<HTMLDivElement | null>(null);

  const importDemand = useCallback((transfer: DemandScenarioTransfer) => {
    const config = transfer.request as Record<string, unknown>;
    const severityConfig = config.severity_distribution as Record<string, number>;
    const arrivalConfig = config.arrival_distribution as Array<{ proportion: number }>;
    setPatients(Number(config.total_patients));
    setGeography(config.geographic_distribution as typeof geography);
    if (typeof config.event_id === "string") setEventId(config.event_id);
    setSeverity([severityConfig.ed_only * 100, severityConfig.acute_inpatient * 100, severityConfig.critical_inpatient * 100]);
    setArrival(arrivalConfig.map((bucket) => bucket.proportion * 100));
    setImportedDemand(transfer);
    importedDemandRef.current = transfer;
    setImportedLabel([transfer.label, importedCapacityRef.current?.label].filter(Boolean).join(" + "));
    setResultsNeedRefresh(true);
  }, []);

  const importCapacity = useCallback((transfer: CapacityScenarioTransfer) => {
    const config = transfer.request;
    const net = config.network_intervention;
    const pick = (key: string) => Number(net[key] ?? 0);
    setReductions([pick("non_icu_gac_capacity_reduction_percent"), pick("icu_capacity_reduction_percent"), pick("ed_station_capacity_reduction_percent")]);
    setAdditions([pick("additional_non_icu_gac_beds"), pick("additional_icu_beds"), pick("additional_ed_treatment_stations")]);
    setDuration(config.ed_treatment_duration_hours);
    setAcuteLos(config.acute_inpatient_los_hours);
    setCriticalLos(config.critical_inpatient_los_hours);
    setImportedCapacity(transfer);
    importedCapacityRef.current = transfer;
    setImportedLabel([importedDemandRef.current?.label, transfer.label].filter(Boolean).join(" + "));
    setResultsNeedRefresh(true);
  }, []);

  useEffect(() => {
    if (!demandImportAction) return;
    const frame = requestAnimationFrame(() => importDemand(demandImportAction.scenario));
    return () => cancelAnimationFrame(frame);
  }, [demandImportAction, importDemand]);

  useEffect(() => {
    if (!capacityImportAction) return;
    const frame = requestAnimationFrame(() => importCapacity(capacityImportAction.scenario));
    return () => cancelAnimationFrame(frame);
  }, [capacityImportAction, importCapacity]);

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${apiUrl}/api/disasters/earthquakes`, { signal: controller.signal })
      .then((response) => response.json())
      .then((data: { supported_scenarios?: Array<{ event_id: string; name: string; magnitude: number }> }) => {
        const scenarios = data.supported_scenarios ?? [];
        setEvents(scenarios);
        setEventId(scenarios[0]?.event_id ?? "");
      })
      .catch(() => setError("Earthquake scenario list could not be loaded. Population-weighted demand remains available."));
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!result) return;
    const frame = requestAnimationFrame(() => resultsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
    return () => cancelAnimationFrame(frame);
  }, [result]);

  async function run() {
    setRunning(true);
    setError(null);
    const buckets: Bucket[] = defaults.buckets.map((bucket, index) => ({ ...bucket, proportion: arrival[index] / 100 }));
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
    const transferredDemand = importedDemand?.request as Record<string, unknown> | undefined;
    const request = {
      demand: {
        ...(transferredDemand ?? {}),
        mode: "custom_stress_test",
        geographic_distribution: geography,
        ...(geography === "earthquake_exposure_weighted" ? { event_id: eventId } : {}),
        total_patients: patients,
        severity_distribution: { ed_only: severity[0] / 100, acute_inpatient: severity[1] / 100, critical_inpatient: severity[2] / 100 },
        arrival_distribution: buckets,
      },
      baseline: baseCapacity,
      disrupted: {
        ...baseCapacity,
        ...(importedCapacity ? { ed_available_hours_per_day: importedCapacity.request.ed_available_hours_per_day } : {}),
        network_intervention: {
          ...disruptedIntervention,
          closed: Boolean(importedCapacity?.request.network_intervention.closed),
        },
        hospital_interventions: Object.fromEntries(Object.entries(importedCapacity?.request.hospital_interventions ?? {}).map(([id, intervention]) => [id, {
          ...intervention,
          additional_non_icu_gac_beds: 0,
          additional_icu_beds: 0,
          additional_ed_treatment_stations: 0,
        }])),
      },
      mitigated: {
        ...baseCapacity,
        ...(importedCapacity ? { ed_available_hours_per_day: importedCapacity.request.ed_available_hours_per_day } : {}),
        network_intervention: { ...disruptedIntervention, additional_non_icu_gac_beds: additions[0], additional_icu_beds: additions[1], additional_ed_treatment_stations: additions[2], closed: Boolean(importedCapacity?.request.network_intervention.closed) },
        hospital_interventions: importedCapacity?.request.hospital_interventions ?? {},
      },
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
      setResultsNeedRefresh(false);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to calculate network assessment.");
      setResult(null);
    } finally {
      setRunning(false);
    }
  }

  const rows = result ? comparisonRows(result) : [];
  const constrained = rows.filter((row) => row.disruptedShortfall != null && row.disruptedShortfall > 0);
  const rankedConstraints = constrained.filter((row) => row.disruptedPressure != null).sort((a, b) => (b.disruptedPressure ?? 0) - (a.disruptedPressure ?? 0));
  const primary = rankedConstraints[0] ?? null;
  const partialCapacity = rows.some((row) => row.disruptedShortfall == null || row.disruptedCapacity == null);
  const primaryReduction = primary?.comparisonValid ? primary.reduction : null;
  const primaryReductionPercent = primary?.disruptedShortfall != null && primary.disruptedShortfall > 0 && primaryReduction != null
    ? primaryReduction / primary.disruptedShortfall * 100
    : null;

  return <section className="panel-card network-assessment-card" aria-labelledby="network-assessment-heading">
    <div className="card-heading"><div><div className="section-kicker">DEMAND AND HOSPITAL RESOURCES</div><h2 id="network-assessment-heading">Network preparedness analysis</h2></div></div>
    {result && <button className="jump-results-button" type="button" onClick={() => resultsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })}>Jump to latest results</button>}
    <p className="assessment-note">Compare expected healthcare demand with estimated hospital resources, identify potential shortages, and evaluate mitigation strategies.</p>
    {(demandTransfer || capacityTransfer || importedLabel) && <div className="assessment-primary-finding">
      <strong>{importedLabel ? `Imported scenario: ${importedLabel}` : "Import a completed scenario"}</strong>
      {demandTransfer?.supported && <button className="jump-results-button" type="button" onClick={() => importDemand(demandTransfer)}>Import demand: {demandTransfer.label}</button>}
      {demandTransfer && !demandTransfer.supported && <small>{demandTransfer.unsupportedReason}</small>}
      {capacityTransfer && <button className="jump-results-button" type="button" onClick={() => importCapacity(capacityTransfer)}>Import capacity: {capacityTransfer.label}</button>}
      {resultsNeedRefresh && <small>Assessment inputs were updated. Run the analysis again to see results for this imported configuration. Other Assessment settings remain as they were.</small>}
    </div>}

    <div className="assessment-primary-config">
      <label className="demand-field-label" htmlFor="assessment-patients">Additional people seeking care<input id="assessment-patients" type="number" min="0" value={patients} onChange={(event) => setPatients(Number(event.target.value))} /></label>
      <label className="scenario-select-label" htmlFor="assessment-geography">Geographic distribution
        <select id="assessment-geography" className="scenario-select" value={geography} onChange={(event) => setGeography(event.target.value as typeof geography)}>
          <option value="population_weighted">Population weighted</option><option value="earthquake_exposure_weighted">Earthquake exposure weighted</option>
        </select>
      </label>
      {geography === "earthquake_exposure_weighted" && <label className="scenario-select-label" htmlFor="assessment-event">Earthquake scenario
        <select id="assessment-event" className="scenario-select" value={eventId} onChange={(event) => setEventId(event.target.value)}>
          {events.map((event) => <option key={event.event_id} value={event.event_id}>{event.name} · M{event.magnitude.toFixed(1)}</option>)}
        </select>
      </label>}
    </div>
    {geography === "population_weighted" && <small>Population weighting follows estimated residents; earthquake exposure does not affect this distribution.</small>}

    <section className="assessment-resource-inputs" aria-label="Network intervention settings">
      <h3>Network-wide disruption and intervention</h3>
      <p>Reductions apply across modeled hospitals. Additions are per hospital and represent a hypothetical intervention.</p>
      <div className="assessment-input-grid">
        {(["Non-ICU bed reduction (%)", "ICU bed reduction (%)", "ED station reduction (%)"] as const).map((label, index) => <label className="demand-inline-field" key={label}><span>{label}</span><input type="number" min="0" max="100" value={reductions[index]} onChange={(event) => setReductions((values) => values.map((value, item) => item === index ? Number(event.target.value) : value))} /></label>)}
        {(["Add non-ICU beds per hospital", "Add ICU beds per hospital", "Add ED stations per hospital"] as const).map((label, index) => <label className="demand-inline-field" key={label}><span>{label}</span><input type="number" min="0" value={additions[index]} onChange={(event) => setAdditions((values) => values.map((value, item) => item === index ? Number(event.target.value) : value))} /></label>)}
      </div>
    </section>

    <details className="demand-advanced">
      <summary>Advanced demand mix and timing assumptions</summary>
      <strong>Unique patient categories (%)</strong>
      {(["ED only", "Acute inpatient", "Critical inpatient"] as const).map((label, index) => <label className="demand-inline-field" key={label}><span>{label}</span><input type="number" min="0" max="100" value={severity[index]} onChange={(event) => setSeverity((values) => values.map((value, item) => item === index ? Number(event.target.value) : value))} /></label>)}
      <small>Must total 100%. Inpatient patients remain unique people even when they also use ED resources.</small>
      <strong>Arrival shares over 48 hours (%)</strong>
      {defaults.buckets.map((bucket, index) => <label className="demand-inline-field" key={bucket.bucket_id}><span>{bucket.start_hour}–{bucket.end_hour} hours</span><input type="number" min="0" max="100" value={arrival[index]} onChange={(event) => setArrival((values) => values.map((value, item) => item === index ? Number(event.target.value) : value))} /></label>)}
      <strong>Inpatient arrivals receiving initial ED treatment</strong>
      <label className="demand-inline-field"><span>Acute fraction</span><input type="number" min="0" max="1" step="0.1" value={acuteEd} onChange={(event) => setAcuteEd(Number(event.target.value))} /></label>
      <label className="demand-inline-field"><span>Critical fraction</span><input type="number" min="0" max="1" step="0.1" value={criticalEd} onChange={(event) => setCriticalEd(Number(event.target.value))} /></label>
      <strong>Resource timing assumptions (hours)</strong>
      <label className="demand-inline-field"><span>ED treatment duration</span><input type="number" min="0.1" step="0.5" value={duration} onChange={(event) => setDuration(Number(event.target.value))} /></label>
      <label className="demand-inline-field"><span>Acute inpatient length of stay</span><input type="number" min="0.1" value={acuteLos} onChange={(event) => setAcuteLos(Number(event.target.value))} /></label>
      <label className="demand-inline-field"><span>Critical inpatient length of stay</span><input type="number" min="0.1" value={criticalLos} onChange={(event) => setCriticalLos(Number(event.target.value))} /></label>
    </details>
    <button className="run-simulation-button" type="button" disabled={running || (geography === "earthquake_exposure_weighted" && !eventId)} onClick={run}>{running ? "Assessing the network…" : "Run network assessment"}</button>
    {error && <p className="demand-warning" role="alert">{error}</p>}

    {result && <div className="assessment-results" ref={resultsRef} tabIndex={-1} aria-live="polite">
      <div className="assessment-results-heading"><div><span>RESULTS · LAST RUN CONFIGURATION</span><h3>Modeled resource comparison</h3></div><div className="unique-demand"><span>Unique additional people</span><strong>{fmt(result.demand.total_unique_additional_patients, 0)}</strong></div></div>
      <p className="assessment-last-run">{resultsNeedRefresh ? "These results use the previous settings. Run the assessment again to evaluate the imported configuration." : "If you edit any inputs above, run the assessment again to update these results."} Resource requirements are not additional unique patients.</p>

      {primary ? <section className="assessment-primary-finding" aria-label="Primary modeled constraint">
        <div className="assessment-primary-title"><span>Primary modeled resource constraint</span><strong>{primary.resource} · {primary.interval}</strong><small>Required {fmt(primary.requirement)} versus estimated available {fmt(primary.disruptedCapacity)} {primary.unit}. Disrupted demand is {pressureLabel(primary.disruptedPressure)}.</small></div>
        <div className="assessment-kpis">
          <div><span>Potential shortfall before mitigation</span><strong>{fmt(primary.disruptedShortfall)} {primary.unit}</strong></div>
          <div><span>Potential shortfall after mitigation</span><strong>{fmt(primary.mitigatedShortfall)} {primary.unit}</strong></div>
          <div><span>Shortfall reduction</span><strong>{fmt(primaryReduction)} {primary.unit}</strong><small>{primaryReductionPercent == null ? "Percentage unavailable" : `${fmt(primaryReductionPercent, 1)}% of the initial modeled shortfall`}</small></div>
        </div>
        {constrained.length > 1 && <p>{constrained.length - 1} additional resource and interval combination(s) also have positive modeled shortfalls; see the comparison table.</p>}
        {rows.some((row) => row.mitigatedShortfall != null && row.mitigatedShortfall > 0) ? <p>Modeled shortfalls remain after mitigation; see the remaining resource gaps below.</p> : partialCapacity ? <p>No positive shortfall is reported for known resources, but some capacity remains unknown or partial.</p> : <p>No modeled aggregate shortfalls remain after mitigation. This does not prove every patient can receive care.</p>}
      </section> : <p className="assessment-no-shortfall">{result.demand.total_unique_additional_patients === 0 ? "No additional demand in this scenario." : "No positive potential shortfall is reported for known resources."}{partialCapacity ? " Some resource capacity is unknown or partial, so this is not a complete network finding." : ""}</p>}
      {!primary && constrained.length > 0 && <p className="assessment-no-shortfall">Positive shortfalls are present, but reported capacity does not support ranking them by pressure. Review each resource separately in the table.</p>}
      {primary && partialCapacity && <p className="assessment-coverage-note">Partial capacity coverage remains: unknown hospitals are not counted as zero. A modeled shortfall reduction is not evidence that patients were treated.</p>}

      <section className="assessment-primary-finding" aria-label="Planning implications and additional resource requirements">
        <div className="assessment-primary-title"><span>Planning implications · modeled resource requirements</span><small>Aggregate estimates from existing demand and capacity calculations. These do not establish location, staffing, routing, or operational feasibility.</small></div>
        <div className="assessment-kpis">
          {([ ["Additional ED treatment capacity", result.resource_requirements.disrupted.emergency_department, result.resource_requirements.mitigated.emergency_department], ["Additional non-ICU beds", result.resource_requirements.disrupted.inpatient.non_icu_gac, result.resource_requirements.mitigated.inpatient.non_icu_gac], ["Additional ICU beds", result.resource_requirements.disrupted.inpatient.icu, result.resource_requirements.mitigated.inpatient.icu] ] as const).map(([label, before, after]) => <div key={label}>
            <span>{label} · after disruption, before mitigation</span>
            {"additional_treatment_slots" in before ? <strong>{fmt(before.additional_treatment_slots)} slots{before.critical_interval ? ` · ${before.critical_interval.replaceAll("_", " ")}` : ""}</strong> : <strong>{fmt(before.additional_beds_lower_bound, 0)} beds (lower bound)</strong>}
            {"additional_treatment_slots" in before ? <small>Station lower bound: {fmt(before.theoretical_station_lower_bound, 0)} · model-verified: {fmt(before.model_verified_additional_stations_per_hospital, 0)} additional stations per hospital</small> : <small>Peak shortfall {fmt(before.peak_concurrent_shortfall_beds)} · model-verified: {fmt(before.model_verified_additional_beds_per_hospital, 0)} additional beds per hospital</small>}
            <span>Remaining after selected mitigation</span>
            {"additional_treatment_slots" in after ? <strong>{fmt(after.additional_treatment_slots)} slots{after.critical_interval ? ` · ${after.critical_interval.replaceAll("_", " ")}` : ""}</strong> : <strong>{fmt(after.additional_beds_lower_bound, 0)} beds (lower bound)</strong>}
            {"additional_treatment_slots" in after ? <small>Station lower bound: {fmt(after.theoretical_station_lower_bound, 0)} · model-verified: {fmt(after.model_verified_additional_stations_per_hospital, 0)} per hospital</small> : <small>Peak shortfall {fmt(after.peak_concurrent_shortfall_beds)} · model-verified: {fmt(after.model_verified_additional_beds_per_hospital, 0)} per hospital</small>}
            <small>{before.validation_scope}{("has_unknown_or_excluded_capacity" in before ? before.has_unknown_or_excluded_capacity : before.has_unknown_capacity) ? " · partial/limited coverage" : ""}</small>
          </div>)}
        </div>
        <p>Emergency department (ED) stations are physical treatment resources; ED treatment slots are modeled throughput. Intensive care unit (ICU) and non-ICU general acute care beds are separate inpatient resources. The station lower bound converts the largest interval shortfall using treatment duration and available interval hours. It can understate additions needed because it does not resolve baseline deficits, closures, or eligibility; the model-verified per-hospital estimate reruns existing capacity calculations. Bed lower bounds are aggregate peak concurrent gaps; verified additions are reported per hospital.</p>
        {!primary && constrained.length > 0 && <p className="assessment-coverage-note">Positive modeled shortfalls remain, but current capacity values do not support ranking them. Review each resource separately.</p>}
        {!primary && constrained.length === 0 && partialCapacity && <p className="assessment-coverage-note">No positive shortfalls are reported for known resources. Some capacity is unknown or partial, so this is not a complete network finding.</p>}
        {!primary && constrained.length === 0 && !partialCapacity && <p className="assessment-coverage-note">No modeled aggregate shortfalls remain. This does not prove every patient can receive care; geographic feasibility, staffing, and facility-level matching are not modeled.</p>}
      </section>

      <section className="assessment-pressure-chart" aria-label="Resource pressure comparison">
        <h4>Demand as a share of estimated capacity</h4>
        {scenarioNames.map((name) => <div className="pressure-chart-row" data-scenario={name} key={name}><strong>{name}</strong>
          {([ ["ED treatment slots", result.scenarios[name].emergency_department.by_arrival_bucket.reduce((peak, row) => row.resource_pressure_ratio != null && (peak == null || row.resource_pressure_ratio > peak) ? row.resource_pressure_ratio : peak, null as number | null)], ["Non-ICU beds", result.scenarios[name].inpatient.non_icu_gac.resource_pressure_ratio_at_peak], ["ICU beds", result.scenarios[name].inpatient.icu.resource_pressure_ratio_at_peak] ] as Array<[string, number | null]>).map(([label, ratio]) => <div className="pressure-chart-metric" key={label}><span>{label}</span><div className="pressure-track" role="img" aria-label={`${name} ${label}: ${pressureLabel(ratio)}`}><i style={{ width: `${ratio == null ? 0 : Math.min(ratio * 50, 100)}%` }} /></div><b>{pressureLabel(ratio)}</b></div>)}
        </div>)}
        <small>Bars cap at 200% for display. Exact pressure ratios are available in the time-bucket details below.</small>
      </section>

      <section className="assessment-resource-table-wrap" aria-label="Baseline, disruption, and mitigation resource table">
        <h4>Resources by interval</h4>
        <div className="assessment-table-container"><table className="assessment-resource-table"><thead><tr><th>Resource</th><th>Interval</th><th>Additional requirement</th><th>Baseline capacity</th><th>Baseline shortfall</th><th>Disrupted capacity</th><th>Disrupted shortfall</th><th>Mitigated capacity</th><th>Mitigated shortfall</th><th>Shortfall reduction</th></tr></thead>
          <tbody>{rows.map((row) => {
            const percent = row.disruptedShortfall != null && row.disruptedShortfall > 0 && row.reduction != null && row.comparisonValid ? row.reduction / row.disruptedShortfall * 100 : null;
            const change = row.disruptedShortfall === 0 ? "No initial shortfall" : row.comparisonValid && row.reduction != null ? `${fmt(row.reduction)} ${row.unit}${percent == null ? "" : ` (${fmt(percent, 1)}%)`}` : "Unknown";
            return <tr key={row.key}>
              <td data-label="Resource">{row.resource}</td><td data-label="Interval">{row.interval}</td><td data-label="Additional requirement">{fmt(row.requirement)}</td>
              <td data-label="Baseline capacity">{fmt(row.baselineCapacity)}</td><td data-label="Baseline shortfall">{fmt(row.baselineShortfall)}</td>
              <td data-label="Disrupted capacity">{fmt(row.disruptedCapacity)}</td><td data-label="Disrupted shortfall">{fmt(row.disruptedShortfall)}</td>
              <td data-label="Mitigated capacity">{fmt(row.mitigatedCapacity)}</td><td data-label="Mitigated shortfall">{fmt(row.mitigatedShortfall)}</td><td data-label="Shortfall reduction">{change}</td>
            </tr>;
          })}</tbody></table></div>
        <small>{rows.map((row) => `${row.resource}: ${row.known}`).filter((value, index, all) => all.indexOf(value) === index).join(" · ")}</small>
      </section>

      <details className="assessment-details">
        <summary>Time-bucket results and technical details</summary>
        {scenarioNames.map((name) => <section className="assessment-detail-scenario" key={name}><h4>{name} scenario</h4>
          <div className="assessment-time-buckets"><strong>ED treatment requirements and slots</strong>{result.scenarios[name].emergency_department.by_arrival_bucket.map((row) => <div key={row.bucket_id}><span>{row.bucket_id.replaceAll("_", " ")}</span><span>{fmt(row.additional_ed_treatment_requirements)} requirements / {fmt(row.estimated_additional_ed_treatment_slots)} slots</span><b>Shortfall {fmt(row.potential_slot_shortfall)} · pressure {row.resource_pressure_ratio == null ? "Unknown" : `${fmt(row.resource_pressure_ratio, 2)}×`}</b></div>)}</div>
          {([ ["Non-ICU beds", result.scenarios[name].inpatient.non_icu_gac], ["ICU beds", result.scenarios[name].inpatient.icu] ] as Array<[string, Resource]>).map(([label, resource]) => <div className="assessment-time-buckets" key={label}><strong>{label} concurrent need by interval</strong>{resource.concurrent_additional_bed_requirements_by_time_bucket.map((row) => <div key={row.bucket_id}><span>{row.bucket_id.replaceAll("_", " ")}</span><span>Peak need {fmt(row.peak_requirement)}</span><b>Potential shortfall {fmt(row.potential_shortfall_at_bucket_peak)}</b></div>)}<small>Peak need {fmt(resource.peak_additional_bed_requirement)} · known available capacity {fmt(resource.estimated_available_beds)} · exact pressure ratio {resource.resource_pressure_ratio_at_peak == null ? "Unknown" : `${fmt(resource.resource_pressure_ratio_at_peak, 3)}×`}</small></div>)}
        </section>)}
        <p className="assessment-coverage-note">Demand coverage: {result.demand.coverage.status}{result.demand.coverage.county_area_covered_percent != null ? ` · ${fmt(result.demand.coverage.county_area_covered_percent)}% area` : ""}. Additional resource requirements and unique patient counts are distinct. These comparisons do not model patient allocation, queues, actual care, or geographic accessibility.</p>
        <ul>{result.assumptions_and_limitations.map((item) => <li key={item}>{item}</li>)}</ul>
      </details>
    </div>}
  </section>;
}
