export type DemandMode = "historical_reference" | "custom_stress_test";
export type GeographicDistribution = "earthquake_exposure_weighted" | "population_weighted";
export type SeverityCategory = "ed_only" | "acute_inpatient" | "critical_inpatient";

export type MedicalDemandTract = {
  GEOID: string;
  population_estimate: number;
  weighted_exposure_score: number | null;
  exposure_status: string;
  exposure_coverage_fraction: number | null;
  population_outside_shakemap_coverage: number | null;
  excluded_population_estimate: number | null;
  demand_total: number;
  demand_by_severity: number[];
  demand_by_arrival_bucket: number[];
  demand_by_severity_and_arrival: number[];
};

export type MedicalDemandResult = {
  schema_version: string;
  scenario_metadata: {
    scenario_id: string;
    mode: DemandMode;
    calibration_status: string;
    demand_basis: string;
  };
  mode: DemandMode;
  event: {
    event_id: string;
    name: string | null;
    event_timestamp: string | null;
    magnitude: number | null;
    magnitude_type: string | null;
    depth_km: number | null;
    epicenter: { longitude: number; latitude: number } | null;
  } | null;
  geographic_distribution: GeographicDistribution;
  total_estimated_medical_demand: number;
  total_estimated_medical_need: number | null;
  demand_totals_by_severity: Record<SeverityCategory, number>;
  demand_totals_by_arrival_bucket: Record<string, number>;
  demand_totals_by_severity_and_arrival: Record<SeverityCategory, Record<string, number>>;
  severity_category_order: SeverityCategory[];
  arrival_bucket_order: Array<{ bucket_id: string; start_hour: number; end_hour: number; proportion: number }>;
  demand_by_tract: MedicalDemandTract[];
  coverage: {
    status: string;
    total_population_estimate: number;
    population_with_valid_shakemap_exposure: number | null;
    population_outside_shakemap_coverage: number | null;
    population_outside_shakemap_coverage_percent?: number | null;
    excluded_population_estimate: number | null;
    county_area_covered_percent: number | null;
    uncovered_or_excluded_population_is_zero: boolean | null;
    allocation_scope?: string;
  };
  parameters_used: Record<string, unknown>;
  historical_reference: Record<string, unknown> | null;
  assumptions_and_warnings: string[];
  conservation: Record<string, number>;
};
