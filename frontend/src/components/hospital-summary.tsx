"use client";

import { useEffect, useState } from "react";

import { apiUrl } from "@/lib/api";

type HospitalSummaryData = {
  reporting_year: number;
  source: string;
  summary: {
    hospital_count: number;
    emergency_department_classification_counts: Record<string, number>;
    emergency_receiving_eligibility_counts: Record<string, number>;
    total_reported_licensed_beds: number | null;
    general_acute_care_licensed_beds: number | null;
    intensive_care_licensed_beds: number | null;
    historical_utilization_indicators: {
      mean_gac_occupancy_proxy: number | null;
      mean_icu_occupancy_proxy: number | null;
      gac_occupancy_proxy_hospital_count: number;
      icu_occupancy_proxy_hospital_count: number;
    };
    missing_data_counts: Record<string, number>;
  };
};

type LoadState = "loading" | "ready" | "error";

function number(value: number | null | undefined, digits = 0) {
  if (value === null || value === undefined || !Number.isFinite(value)) return "Not available";
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: digits }).format(value);
}

function percentage(value: number | null) {
  return value === null ? "Not available" : `${number(value * 100, 1)}%`;
}

export default function HospitalSummary() {
  const [data, setData] = useState<HospitalSummaryData | null>(null);
  const [state, setState] = useState<LoadState>("loading");

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${apiUrl}/api/hospitals/summary`, { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error("Hospital summary unavailable");
        return response.json() as Promise<HospitalSummaryData>;
      })
      .then((summary) => { setData(summary); setState("ready"); })
      .catch((error: unknown) => {
        if (error instanceof Error && error.name === "AbortError") return;
        setState("error");
      });
    return () => controller.abort();
  }, []);

  return (
    <section className="panel-card hospital-summary-card" aria-labelledby="hospital-summary-heading">
      <div className="card-heading">
        <div><div className="section-kicker">HCAI NETWORK · 2025 REPORTING</div><h2 id="hospital-summary-heading">Hospital network</h2></div>
        <span className="summary-mark" aria-hidden="true">+</span>
      </div>
      {state === "loading" && <p className="summary-status" role="status">Loading hospital network summary...</p>}
      {state === "error" && <p className="summary-status summary-error" role="alert">Hospital summary is unavailable. Check that the processed dataset exists and the API is running.</p>}
      {state === "ready" && data && (
        <>
          <div className="summary-population">
            <span>Unique hospitals reporting operation</span>
            <strong>{number(data.summary.hospital_count)}</strong>
            <small>HCAI Final {data.reporting_year} Hospital Annual Utilization Database</small>
          </div>
          <div className="summary-metrics hospital-metrics">
            <div><span>Licensed beds</span><strong>{number(data.summary.total_reported_licensed_beds)}</strong></div>
            <div><span>General acute care</span><strong>{number(data.summary.general_acute_care_licensed_beds)}</strong></div>
            <div><span>Intensive care</span><strong>{number(data.summary.intensive_care_licensed_beds)}</strong></div>
          </div>
          <div className="hospital-summary-note">
            <strong>ED receiving status</strong>
            <span>{number(data.summary.emergency_receiving_eligibility_counts.eligible_year_end_ed_level_reported)} with a year-end ED level reported</span>
            <span>{number(data.summary.emergency_receiving_eligibility_counts.not_verified_no_year_end_ed_level_reported)} not verified from this field</span>
          </div>
          <div className="hospital-summary-note">
            <strong>Historical occupancy proxies</strong>
            <span>General acute care: {percentage(data.summary.historical_utilization_indicators.mean_gac_occupancy_proxy)} mean, {number(data.summary.historical_utilization_indicators.gac_occupancy_proxy_hospital_count)} hospitals</span>
            <span>Intensive care: {percentage(data.summary.historical_utilization_indicators.mean_icu_occupancy_proxy)} mean, {number(data.summary.historical_utilization_indicators.icu_occupancy_proxy_hospital_count)} hospitals</span>
            <small>Historical utilization proxies, not real-time occupancy or staffed capacity.</small>
          </div>
          <p className="hospital-source">Source: California HCAI. Licensed-bed categories overlap and must not be added together.</p>
        </>
      )}
    </section>
  );
}
