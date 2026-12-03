import type { FeatureCollection, LineString, MultiLineString, Point } from "geojson";

export type AccessOrigin = {
  geoid: string;
  population: number;
  adult_population: number;
  status: "reachable" | "baseline_unreachable" | "newly_unreachable";
  baseline_minutes: number | null;
  closure_minutes: number | null;
  delay_minutes: number | null;
  baseline_hospital_id: string | null;
  closure_hospital_id: string | null;
  hospital_changed: boolean;
  estimated_adults_with_asthma: number | null;
  snap_distance_m: number;
};

export type AccessibilityResult = {
  schema_version: 1;
  scenario: { name: string; report_timestamp: string; study_label: string };
  study_bounds: [number, number, number, number];
  network: { snapshot_at_utc: string; closed_directed_segment_count: number; max_snap_meters: number };
  coverage: {
    analyzed_population: number; analyzed_block_count: number;
    excluded_population: number; excluded_block_count: number; modeled_hospital_count: number;
  };
  summary: {
    newly_unreachable_population: number;
    newly_unreachable_estimated_adults_with_asthma: number | null;
    baseline_unreachable_population: number;
    changed_hospital_population: number;
    max_finite_delay_minutes: number | null;
  };
  origins: FeatureCollection<Point, AccessOrigin>;
  closures: FeatureCollection<MultiLineString, {
    id: string; label: string; direction: string; mapping_note: string;
    directed_segment_count: number; osm_way_ids: number[];
  }>;
  hospitals: FeatureCollection<Point, { facility_id: string; hospital_name: string; ed_level_jan_1: string }>;
  route_examples: Array<{ geoid: string; baseline: LineString | null; closure: LineString | null }>;
  sources: Array<{ id: string; classification: string; title: string; url: string }>;
  assumptions: string[];
};

export function accessColor(origin: AccessOrigin, threshold: number): string {
  if (origin.status === "baseline_unreachable") return "#86918a";
  if (origin.status === "newly_unreachable") return "#872a60";
  return (origin.delay_minutes ?? 0) >= threshold ? "#b65c19" : "#498979";
}

export function accessNumber(value: number | null, digits = 0): string {
  return value === null ? "Unavailable" : new Intl.NumberFormat("en-US", { maximumFractionDigits: digits }).format(value);
}
