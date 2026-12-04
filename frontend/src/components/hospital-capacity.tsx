"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { apiUrl } from "@/lib/api";
import type { CapacityScenarioTransfer } from "@/lib/scenario-transfer";

type Props = {
  onScenarioReady: (scenario: CapacityScenarioTransfer | null) => void;
  onContinue: (scenario: CapacityScenarioTransfer) => void;
};

type HospitalOption = { facility_id: string; hospital_name: string; city: string | null };
type Intervention = {
  non_icu_gac_capacity_reduction_percent?: number;
  icu_capacity_reduction_percent?: number;
  ed_station_capacity_reduction_percent?: number;
  closed?: boolean;
  additional_non_icu_gac_beds?: number;
  additional_icu_beds?: number;
  additional_ed_treatment_stations?: number;
};
type CapacityResource = {
  resource_status: string;
  capacity_status: string;
  source_licensed_beds: number | null;
  licensed_beds_for_resource: number | null;
  baseline_historical_occupancy_ratio: number | null;
  baseline_estimated_occupied_beds: number | null;
  baseline_estimated_available_beds: number | null;
  effective_capacity_beds: number | null;
  estimated_additional_capacity_beds: number | null;
  potentially_displaced_baseline_patients: number | null;
  data_quality_flags: string[];
};
type CapacityBucket = {
  bucket_id: string;
  start_hour: number;
  end_hour: number;
  theoretical_service_slots: number | null;
  estimated_baseline_demand: number | null;
  baseline_demand_deficit: number | null;
  estimated_additional_service_slots: number | null;
  availability_status: string;
};
type CapacityHospital = {
  facility_id: string;
  hospital_name: string;
  city: string | null;
  emergency_department: {
    reported_ed_level: string | null;
    receiving_eligibility: string;
    eligible_for_default_emergency_allocation: boolean;
    source_treatment_stations: number | null;
    effective_treatment_stations: number | null;
    estimated_baseline_demand_per_day: number | null;
    bucket_capacity: CapacityBucket[];
    data_quality_flags: string[];
  };
  resources: { non_icu_gac: CapacityResource; icu: CapacityResource };
  baseline_inpatient_occupied_beds: number | null;
  baseline_inpatient_available_beds: number | null;
  effective_inpatient_capacity_beds: number | null;
  estimated_additional_inpatient_capacity_beds: number | null;
  potentially_displaced_baseline_patients: number | null;
  data_quality_flags: string[];
};
type ResourceTotal = {
  source_capacity_sum_known: number;
  baseline_occupied_sum_known: number;
  baseline_available_sum_known: number;
  effective_capacity_sum_known: number;
  estimated_additional_capacity_sum_known: number;
  potentially_displaced_sum_known: number;
  hospitals_total: number;
  baseline_availability_known_hospitals: number;
  availability_complete: boolean;
};
type CapacityResult = {
  schema_version: string;
  parameters_used: {
    time_horizon_hours: number;
    ed_treatment_duration_hours: number;
    acute_inpatient_los_hours: number;
    critical_inpatient_los_hours: number;
  };
  hospital_capacity: CapacityHospital[];
  network_totals: {
    non_icu_gac: ResourceTotal;
    icu: ResourceTotal;
    emergency_department: {
      eligible_hospital_count: number;
      treatment_stations_sum_known: number;
      treatment_station_reporting_hospitals: number;
      treatment_station_unknown_hospitals: number;
      bucket_capacity: Array<{
        bucket_id: string;
        theoretical_service_slots_sum_known: number;
        additional_service_slots_sum_known: number;
        baseline_demand_deficit_sum_known: number;
        additional_capacity_known_hospitals: number;
      }>;
    };
    hospital_count: number;
  };
  assumptions_and_warnings: string[];
};

const blankIntervention: Intervention = {};

function formatted(value: number | null | undefined, digits = 1) {
  if (value == null || !Number.isFinite(value)) return "Unknown";
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: digits }).format(value);
}

function interventionHasValues(value: Intervention) {
  return Object.values(value).some((item) => item !== undefined);
}

export default function HospitalCapacity({ onScenarioReady, onContinue }: Props) {
  const [hospitals, setHospitals] = useState<HospitalOption[]>([]);
  const [selectedFacility, setSelectedFacility] = useState("");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<CapacityResult | null>(null);
  const [successfulTransfer, setSuccessfulTransfer] = useState<CapacityScenarioTransfer | null>(null);
  const resultsRef = useRef<HTMLDivElement | null>(null);
  const [edDuration, setEdDuration] = useState(4);
  const [acuteLos, setAcuteLos] = useState(72);
  const [criticalLos, setCriticalLos] = useState(120);
  const [network, setNetwork] = useState<Required<Intervention>>({
    non_icu_gac_capacity_reduction_percent: 0,
    icu_capacity_reduction_percent: 0,
    ed_station_capacity_reduction_percent: 0,
    closed: false,
    additional_non_icu_gac_beds: 0,
    additional_icu_beds: 0,
    additional_ed_treatment_stations: 0,
  });
  const [local, setLocal] = useState<Record<string, Intervention>>({});

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${apiUrl}/api/hospitals`, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error(`Hospital list returned ${response.status}`);
        return await response.json() as { features?: Array<{ properties?: HospitalOption }> };
      })
      .then((data) => {
        const rows = (data.features ?? [])
          .map((feature) => feature.properties)
          .filter((item): item is HospitalOption => Boolean(item?.facility_id && item.hospital_name))
          .sort((a, b) => a.hospital_name.localeCompare(b.hospital_name));
        setHospitals(rows);
        setSelectedFacility(rows[0]?.facility_id ?? "");
      })
      .catch((requestError: unknown) => {
        if (requestError instanceof Error && requestError.name === "AbortError") return;
        setLoadError("The hospital list is unavailable. Capacity estimates can still run for the full network.");
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!result) return;
    const frame = requestAnimationFrame(() => resultsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
    return () => cancelAnimationFrame(frame);
  }, [result]);

  const selectedHospital = useMemo(
    () => result?.hospital_capacity.find((hospital) => hospital.facility_id === selectedFacility) ?? null,
    [result, selectedFacility],
  );
  const selectedOverride = local[selectedFacility] ?? blankIntervention;

  function updateLocal(key: keyof Intervention, value: number | boolean | undefined) {
    setLocal((current) => {
      const next = { ...(current[selectedFacility] ?? {}) };
      if (value === undefined) delete next[key];
      else Object.assign(next, { [key]: value });
      return { ...current, [selectedFacility]: next };
    });
  }

  async function calculate() {
    setRunning(true);
    setError(null);
    const hospitalInterventions = Object.fromEntries(
      Object.entries(local).filter(([, intervention]) => interventionHasValues(intervention)),
    );
    const request = {
      time_horizon_hours: 48,
      ed_treatment_duration_hours: edDuration,
      acute_inpatient_los_hours: acuteLos,
      critical_inpatient_los_hours: criticalLos,
      network_intervention: network,
      hospital_interventions: hospitalInterventions,
    };
    try {
      const response = await fetch(`${apiUrl}/api/simulations/hospital-capacity`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(request),
      });
      const data = await response.json() as CapacityResult | { detail?: string };
      if (!response.ok) {
        throw new Error("detail" in data ? data.detail ?? `Capacity model returned ${response.status}` : `Capacity model returned ${response.status}`);
      }
      setResult(data as CapacityResult);
      const transfer: CapacityScenarioTransfer = {
        label: `Capacity scenario · ${Object.values(hospitalInterventions).length} hospital-specific override(s)`,
        request,
      };
      setSuccessfulTransfer(transfer);
      onScenarioReady(transfer);
    } catch (requestError: unknown) {
      setError(requestError instanceof Error ? requestError.message : "Unable to calculate hospital capacity.");
      // Preserve the last successful result and its transferable request.
    } finally {
      setRunning(false);
    }
  }

  function setNetworkNumber(key: keyof Intervention, value: string) {
    const parsed = value === "" ? 0 : Number(value);
    if (!Number.isFinite(parsed)) return;
    setNetwork((current) => ({ ...current, [key]: parsed }));
  }

  function networkNumberField(label: string, key: keyof Intervention, max?: number) {
    return (
      <label className="capacity-number-field" key={key}>
        <span>{label}</span>
        <input
          type="number"
          min="0"
          max={max}
          step={max === undefined ? "1" : "5"}
          value={network[key] as number}
          onChange={(event) => setNetworkNumber(key, event.target.value)}
        />
      </label>
    );
  }

  function localNumberField(label: string, key: keyof Intervention, max?: number) {
    const value = selectedOverride[key];
    return (
      <label className="capacity-number-field" key={key}>
        <span>{label}<small>Blank inherits network value</small></span>
        <input
          type="number"
          min="0"
          max={max}
          step={max === undefined ? "1" : "5"}
          value={typeof value === "number" ? value : ""}
          onChange={(event) => updateLocal(key, event.target.value === "" ? undefined : Number(event.target.value))}
        />
      </label>
    );
  }

  return (
    <section className="panel-card hospital-capacity-card" aria-labelledby="hospital-capacity-heading">
      <div className="card-heading">
        <div><div className="section-kicker">CAPACITY ESTIMATE · HISTORICAL BASELINE</div><h2 id="hospital-capacity-heading">Hospital capacity</h2></div>
        <span className="step-number">04</span>
      </div>
      {result && <button className="jump-results-button" type="button" onClick={() => resultsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })}>Jump to latest results</button>}
      <p className="capacity-intro">Explore how user-defined resource reductions, closures, or additions change modeled hospital capacity. A selected hospital is only the target for a hypothetical intervention; selection does not apply earthquake damage.</p>

      <details className="capacity-technical-details">
        <summary>Timing assumptions for resource estimates</summary>
        <div className="capacity-parameter-grid">
          <label className="capacity-number-field"><span>ED treatment duration (hours)</span><input type="number" min="0.1" step="0.5" value={edDuration} onChange={(event) => setEdDuration(Number(event.target.value))} /></label>
          <label className="capacity-number-field"><span>Acute inpatient length of stay (hours)</span><input type="number" min="0.1" step="1" value={acuteLos} onChange={(event) => setAcuteLos(Number(event.target.value))} /></label>
          <label className="capacity-number-field"><span>Critical inpatient length of stay (hours)</span><input type="number" min="0.1" step="1" value={criticalLos} onChange={(event) => setCriticalLos(Number(event.target.value))} /></label>
        </div>
        <p className="capacity-form-hint">Illustrative defaults: 4-hour ED treatment, 72-hour acute stay, and 120-hour critical stay over a 48-hour horizon.</p>
      </details>

      <details className="capacity-interventions" open>
        <summary>Network-wide resource changes</summary>
        <p>Reductions lower modeled resources at each hospital. Additions are applied at every modeled hospital. These are hypothetical planning inputs, not observed damage or confirmed available resources.</p>
        <div className="capacity-parameter-grid">
          {networkNumberField("Non-ICU GAC reduction (%)", "non_icu_gac_capacity_reduction_percent", 100)}
          {networkNumberField("ICU reduction (%)", "icu_capacity_reduction_percent", 100)}
          {networkNumberField("ED station reduction (%)", "ed_station_capacity_reduction_percent", 100)}
          {networkNumberField("Add non-ICU beds per hospital", "additional_non_icu_gac_beds")}
          {networkNumberField("Add ICU beds per hospital", "additional_icu_beds")}
          {networkNumberField("Add ED stations per hospital", "additional_ed_treatment_stations")}
        </div>
        <label className="capacity-closure-toggle"><input type="checkbox" checked={network.closed} onChange={(event) => setNetwork((current) => ({ ...current, closed: event.target.checked }))} /> Model all hospitals as closed</label>
      </details>

      <details className="capacity-interventions">
        <summary>Change resources at one hospital</summary>
        <p>Choose a hospital to set hypothetical additions, reductions, or closure for that facility.</p>
        {loadError && <p className="capacity-warning">{loadError}</p>}
        <label className="scenario-select-label" htmlFor="capacity-hospital">Hospital</label>
        <select id="capacity-hospital" className="scenario-select" value={selectedFacility} onChange={(event) => setSelectedFacility(event.target.value)}>
          {hospitals.map((hospital) => <option key={hospital.facility_id} value={hospital.facility_id}>{hospital.hospital_name} · {hospital.city ?? hospital.facility_id}</option>)}
        </select>
        <div className="capacity-parameter-grid">
          {localNumberField("Non-ICU GAC reduction (%)", "non_icu_gac_capacity_reduction_percent", 100)}
          {localNumberField("ICU reduction (%)", "icu_capacity_reduction_percent", 100)}
          {localNumberField("ED station reduction (%)", "ed_station_capacity_reduction_percent", 100)}
          {localNumberField("Additional non-ICU beds", "additional_non_icu_gac_beds")}
          {localNumberField("Additional ICU beds", "additional_icu_beds")}
          {localNumberField("Additional ED stations", "additional_ed_treatment_stations")}
        </div>
        <label className="scenario-select-label" htmlFor="capacity-local-closure">Hospital closure override</label>
        <select
          id="capacity-local-closure"
          className="scenario-select"
          value={selectedOverride.closed === undefined ? "inherit" : selectedOverride.closed ? "closed" : "open"}
          onChange={(event) => updateLocal("closed", event.target.value === "inherit" ? undefined : event.target.value === "closed")}
        >
          <option value="inherit">Inherit network setting</option>
          <option value="open">Open (cannot override network closure)</option>
          <option value="closed">Closed</option>
        </select>
      </details>

      <button className="run-simulation-button" type="button" disabled={running} onClick={calculate}>
        {running ? "Estimating capacity…" : "Estimate hospital capacity"}
      </button>
      {error && <p className="capacity-warning" role="alert">{error}</p>}

      {result && (
        <div className="capacity-result" aria-live="polite" ref={resultsRef} tabIndex={-1}>
          <div className="capacity-result-heading"><strong>Network estimate</strong><span>{result.network_totals.hospital_count} hospitals · {result.schema_version}</span></div>
          <p className="capacity-form-hint">Results reflect the settings used for the last run. Re-run after changing inputs. Unknown source values remain unknown; totals below include known values only.</p>
          <div className="capacity-summary-grid">
            <div><span>Estimated available non-ICU beds at baseline</span><strong>{formatted(result.network_totals.non_icu_gac.baseline_available_sum_known)}</strong><small>{result.network_totals.non_icu_gac.baseline_availability_known_hospitals}/{result.network_totals.hospital_count} known</small></div>
            <div><span>Estimated available ICU beds at baseline</span><strong>{formatted(result.network_totals.icu.baseline_available_sum_known)}</strong><small>{result.network_totals.icu.baseline_availability_known_hospitals}/{result.network_totals.hospital_count} known</small></div>
            <div><span>Effective non-ICU GAC</span><strong>{formatted(result.network_totals.non_icu_gac.effective_capacity_sum_known)}</strong><small>Known values only</small></div>
            <div><span>Effective ICU capacity</span><strong>{formatted(result.network_totals.icu.effective_capacity_sum_known)}</strong><small>Known values only</small></div>
            <div><span>Potentially displaced</span><strong>{formatted(result.network_totals.non_icu_gac.potentially_displaced_sum_known + result.network_totals.icu.potentially_displaced_sum_known)}</strong><small>Baseline patients; not added to demand</small></div>
            <div><span>Hospitals eligible for modeled ED capacity</span><strong>{formatted(result.network_totals.emergency_department.eligible_hospital_count, 0)}</strong><small>Current model policy: Basic or Comprehensive</small></div>
          </div>
          {(result.network_totals.non_icu_gac.baseline_availability_known_hospitals < result.network_totals.hospital_count
            || result.network_totals.icu.baseline_availability_known_hospitals < result.network_totals.hospital_count
            || result.network_totals.emergency_department.treatment_station_unknown_hospitals > 0) && (
            <p className="capacity-warning">Some source capacity or utilization values are unknown. Network sums include known hospitals only.</p>
          )}

          <label className="scenario-select-label" htmlFor="capacity-results-hospital">Hospital details</label>
          <select id="capacity-results-hospital" className="scenario-select" value={selectedFacility} onChange={(event) => setSelectedFacility(event.target.value)}>
            {result.hospital_capacity.map((hospital) => <option key={hospital.facility_id} value={hospital.facility_id}>{hospital.hospital_name} · {hospital.facility_id}</option>)}
          </select>
          {selectedHospital && (
            <>
              <div className="capacity-detail-heading"><strong>{selectedHospital.hospital_name}</strong><span>{selectedHospital.facility_id}</span></div>
              <dl className="capacity-resource-list">
                {([["Non-ICU GAC", selectedHospital.resources.non_icu_gac], ["ICU", selectedHospital.resources.icu]] as const).map(([label, resource]) => (
                  <div key={label}>
                    <dt>{label}<small>{resource.resource_status} · {resource.baseline_historical_occupancy_ratio == null ? "Unknown historical occupancy" : `${formatted(resource.baseline_historical_occupancy_ratio * 100)}% historical occupancy`}</small></dt>
                    <dd className="capacity-concepts"><span>Estimated available at baseline <b>{formatted(resource.baseline_estimated_available_beds)}</b></span><span>Effective modeled bed capacity <b>{formatted(resource.effective_capacity_beds)}</b></span></dd>
                    {resource.baseline_historical_occupancy_ratio != null && <div className="occupancy-track" role="img" aria-label={`${label} historical occupancy ${formatted(resource.baseline_historical_occupancy_ratio * 100)} percent`}><i style={{ width: `${Math.min(resource.baseline_historical_occupancy_ratio * 100, 100)}%` }} /></div>}
                    <dd><small>Additional modeled capacity: {formatted(resource.estimated_additional_capacity_beds)} · Potentially displaced baseline patients: {formatted(resource.potentially_displaced_baseline_patients)}</small></dd>
                  </div>
                ))}
              </dl>
              <div className="capacity-detail-heading"><strong>Emergency department</strong><span>{selectedHospital.emergency_department.receiving_eligibility.replaceAll("_", " ")}</span></div>
              <p className="capacity-form-hint">{formatted(selectedHospital.emergency_department.source_treatment_stations, 0)} reported stations · {formatted(selectedHospital.emergency_department.estimated_baseline_demand_per_day)} historical visits/day · allocation eligibility: {selectedHospital.emergency_department.eligible_for_default_emergency_allocation ? "eligible" : "unverified"}</p>
              <div className="capacity-bucket-list">
                {selectedHospital.emergency_department.bucket_capacity.map((bucket) => (
                  <div key={bucket.bucket_id}><span>{bucket.start_hour}–{bucket.end_hour}h</span><strong>{formatted(bucket.estimated_additional_service_slots)} additional slots</strong><small>{formatted(bucket.baseline_demand_deficit)} baseline deficit</small></div>
                ))}
              </div>
              {(selectedHospital.data_quality_flags.length > 0 || selectedHospital.emergency_department.data_quality_flags.length > 0) && (
                <p className="capacity-warning">Data flags: {[...selectedHospital.data_quality_flags, ...selectedHospital.emergency_department.data_quality_flags].join(", ")}</p>
              )}
            </>
          )}
          <p className="capacity-form-hint">Length-of-stay settings help estimate concurrent inpatient bed requirements in Network Assessment. This model does not schedule individual admissions or discharges.</p>
          {successfulTransfer && <button className="run-simulation-button" type="button" onClick={() => onContinue(successfulTransfer)}>Evaluate network preparedness →</button>}
        </div>
      )}
      <div className="capacity-footnote">Theoretical ED service slots and historical baselines are scenario estimates, not validated or live operational capacity. MMI does not alter hospital capacity in this model.</div>
    </section>
  );
}
