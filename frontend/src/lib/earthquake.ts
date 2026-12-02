import type { FeatureCollection, Geometry } from "geojson";

export type EarthquakeScenario = {
  event_id: string;
  name: string;
  event_timestamp: string;
  magnitude: number;
  magnitude_type: string;
  depth_km: number;
  epicenter: { longitude: number; latitude: number };
  shakemap_version: string;
  grid_resolution_degrees: number;
  coverage_percent: number;
  data_quality_warnings: string[];
};

export type IntensityClass = {
  id: string;
  label: string;
  lower_bound: number | null;
  upper_bound: number | null;
  color: string;
};

export type ImpactZoneProperties = IntensityClass & {
  area_sq_km?: number;
};

export type EarthquakeExposureResult = {
  schema_version: number;
  hazard_type: "earthquake";
  event: {
    event_id: string;
    name: string;
    catalog_place: string;
    event_timestamp: string;
    magnitude: number;
    magnitude_type: string;
    depth_km: number;
    epicenter: { longitude: number; latitude: number };
    shakemap: {
      version: string;
      contributor: string;
      uncertainty: { available: boolean; field?: string; units?: string };
    };
  };
  model_configuration: {
    intensity_classes: IntensityClass[];
    population_distribution_assumption: string;
    population_interpretation: string;
    hospital_interpretation: string;
    tract_geometry_basis: string;
  };
  population_exposure: {
    total_population_estimate: number;
    population_by_intensity: Array<IntensityClass & { estimated_population: number; area_sq_km: number }>;
    population_outside_shakemap_coverage: number;
    excluded_population_estimate: number;
    population_conservation: { input_population: number; allocated_population: number; difference: number; conserved: boolean };
    tract_count: number;
    tract_results: Array<{
      geoid: string;
      population_estimate: number;
      population_by_intensity: number[];
      population_outside_shakemap_coverage: number;
      coverage_fraction: number | null;
      excluded_population_estimate: number;
      exclusion_reason: string | null;
    }>;
  };
  hospital_exposure: {
    hospital_count: number;
    by_intensity: Array<{
      id: string;
      label: string;
      hospital_count: number;
      ed_level_reported_count: number;
      total_licensed_beds: number;
      general_acute_care_licensed_beds: number;
      intensive_care_licensed_beds: number;
      known_total_licensed_bed_count: number;
      known_general_acute_care_bed_count: number;
      known_intensive_care_bed_count: number;
    }>;
    outside_valid_shakemap_coverage_count: number;
    facilities: Array<{
      facility_id: string;
      hospital_name: string | null;
      longitude: number;
      latitude: number;
      estimated_mmi: number | null;
      estimated_mmi_stddev: number | null;
      intensity_class: string | null;
      intensity_label: string | null;
      within_valid_shakemap_coverage: boolean;
      emergency_department_level_dec_31: string | null;
      emergency_receiving_eligible: boolean;
      total_licensed_beds: number | null;
      general_acute_care_licensed_beds: number | null;
      intensive_care_licensed_beds: number | null;
    }>;
  };
  impact_zones: FeatureCollection<Geometry, ImpactZoneProperties>;
  coverage: {
    county_area_sq_km: number;
    covered_area_sq_km: number;
    uncovered_area_sq_km: number;
    covered_area_percent: number;
    covered_tract_count: number;
    partially_covered_tract_count: number;
    uncovered_tract_count: number;
    hospital_count_within_coverage: number;
  };
  data_quality_warnings: string[];
  source_attribution: string[];
  processing_seconds: number;
};
