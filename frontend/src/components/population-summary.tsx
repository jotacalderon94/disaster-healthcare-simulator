"use client";

import { useEffect, useState } from "react";

import { apiUrl } from "@/lib/api";

type PopulationSummaryData = {
  tract_population_total: number;
  county_population_estimate: number;
  number_of_census_tracts: number;
  total_land_area_sq_km: number;
  overall_population_density_per_sq_km: number;
  data_source: string;
  data_vintage: string;
  county_total_matches_tract_sum: boolean;
};

type SummaryState = "loading" | "ready" | "error";

function number(value: number, fractionDigits = 0) {
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: fractionDigits }).format(value);
}

export default function PopulationSummary() {
  const [summary, setSummary] = useState<PopulationSummaryData | null>(null);
  const [state, setState] = useState<SummaryState>("loading");

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${apiUrl}/api/population/summary`, { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error("Population summary unavailable");
        return response.json() as Promise<PopulationSummaryData>;
      })
      .then((data) => {
        setSummary(data);
        setState("ready");
      })
      .catch((error: unknown) => {
        if (error instanceof Error && error.name === "AbortError") return;
        setState("error");
      });
    return () => controller.abort();
  }, []);

  return (
    <section className="panel-card county-summary-card" aria-labelledby="county-summary-heading">
      <div className="card-heading">
        <div><div className="section-kicker">COUNTY PROFILE · ACS ESTIMATE</div><h2 id="county-summary-heading">Population overview</h2></div>
        <span className="summary-mark" aria-hidden="true">↗</span>
      </div>
      {state === "loading" && <p className="summary-status" role="status">Loading county estimates…</p>}
      {state === "error" && <p className="summary-status summary-error" role="alert">Population summary is unavailable. Check that the processed dataset exists and the API is running.</p>}
      {state === "ready" && summary && (
        <>
          <div className="summary-population">
            <span>Estimated county population</span>
            <strong>{number(summary.tract_population_total)}</strong>
            <small>{summary.data_vintage} · not a real-time count</small>
          </div>
          <div className="summary-metrics">
            <div><span>Census tracts</span><strong>{number(summary.number_of_census_tracts)}</strong></div>
            <div><span>Land area</span><strong>{number(summary.total_land_area_sq_km, 1)} <small>km²</small></strong></div>
            <div><span>Overall density</span><strong>{number(summary.overall_population_density_per_sq_km)} <small>/ km²</small></strong></div>
          </div>
          {!summary.county_total_matches_tract_sum && (
            <p className="summary-quality-note">Tract sum differs from the county-level ACS estimate; see dataset quality metadata.</p>
          )}
        </>
      )}
    </section>
  );
}
