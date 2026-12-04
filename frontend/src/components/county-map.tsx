"use client";

import L from "leaflet";
import type { Feature, FeatureCollection, Geometry } from "geojson";
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";
import { CircleMarker, GeoJSON as LeafletGeoJSON, MapContainer, Pane, TileLayer, useMap } from "react-leaflet";

import { apiUrl } from "@/lib/api";
import type { EarthquakeExposureResult, ImpactZoneProperties } from "@/lib/earthquake";
import type { GeographicDistribution, MedicalDemandResult, SeverityCategory } from "@/lib/medical-demand";
import { accessColor, type AccessOrigin, type AccessibilityResult } from "@/lib/accessibility";

type TractProperties = {
  GEOID: string;
  NAME: string;
  NAMELSAD: string;
  population_estimate: number;
  land_area_sq_km: number;
  population_density_per_sq_km: number | null;
};

type PopulationCollection = FeatureCollection<Geometry, TractProperties>;
type DemandTractProperties = TractProperties & {
  medical_demand_expected: number | null;
  medical_demand_by_severity: number[] | null;
};
type DemandCollection = FeatureCollection<Geometry, DemandTractProperties>;
type HospitalProperties = {
  facility_id: string;
  hospital_name: string | null;
  address: string | null;
  city: string | null;
  emergency_department_level_dec_31: string | null;
  emergency_receiving_eligible: boolean;
  emergency_receiving_classification: string;
  trauma_center_designation: string | null;
  emsa_trauma_designation_year_end: string | null;
  pediatric_trauma_designation_year_end: string | null;
  total_licensed_beds: number | null;
  general_acute_care_licensed_beds: number | null;
  medical_surgical_licensed_beds: number | null;
  intensive_care_licensed_beds: number | null;
  burn_care_licensed_beds: number | null;
  annual_emergency_department_visits: number | null;
  emergency_visits_by_severity: Record<string, number | null>;
  emergency_treatment_stations_dec_31: number | null;
  admissions_from_emergency_department: number | null;
  gac_historical_occupancy_proxy: number | null;
  icu_historical_occupancy_proxy: number | null;
  gac_estimated_average_daily_census: number | null;
  gac_estimated_average_unoccupied_licensed_beds_proxy: number | null;
  utilization_data_quality_flags: string[];
};
type HospitalCollection = FeatureCollection<Geometry, HospitalProperties>;
type LoadState = "loading" | "ready" | "empty" | "error";

const densityBands = [
  { threshold: 1_000, label: "0–1,000", color: "#eff6e9" },
  { threshold: 3_000, label: "1,001–3,000", color: "#cce6bf" },
  { threshold: 6_000, label: "3,001–6,000", color: "#91c98f" },
  { threshold: 10_000, label: "6,001–10,000", color: "#4fa77f" },
  { threshold: Number.POSITIVE_INFINITY, label: ">10,000", color: "#17664f" },
];
const demandBands = [
  { threshold: 0.1, label: "0–0.1", color: "#edf2f3" },
  { threshold: 1, label: "0.1–1", color: "#c5d9df" },
  { threshold: 5, label: "1–5", color: "#86b9c2" },
  { threshold: 20, label: "5–20", color: "#4c8e9b" },
  { threshold: Number.POSITIVE_INFINITY, label: ">20", color: "#285966" },
];

function densityColor(density: number | null): string {
  if (density === null || !Number.isFinite(density)) return "#d8ddda";
  return densityBands.find((band) => density <= band.threshold)?.color ?? "#17664f";
}

function demandColor(demand: number | null): string {
  if (demand === null || !Number.isFinite(demand) || demand <= 0) return "#d8ddda";
  return demandBands.find((band) => demand <= band.threshold)?.color ?? "#285966";
}

const DRAG_THRESHOLD_PX = 4;

function LegendBox({ className, ariaLabel, title, draggable = false, children }: { className: string; ariaLabel: string; title: string; draggable?: boolean; children: ReactNode }) {
  const ref = useRef<HTMLDivElement | null>(null);
  const drag = useRef<{ pointerId: number; startX: number; startY: number; originX: number; originY: number; active: boolean } | null>(null);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const [collapsed, setCollapsed] = useState(false);

  const onPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!draggable) return;
    drag.current = { pointerId: event.pointerId, startX: event.clientX, startY: event.clientY, originX: offset.x, originY: offset.y, active: false };
  };
  const onPointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const state = drag.current;
    const element = ref.current;
    const frame = element?.closest(".county-map-frame")?.getBoundingClientRect();
    if (!state || state.pointerId !== event.pointerId || !element || !frame) return;
    const dx = event.clientX - state.startX;
    const dy = event.clientY - state.startY;
    // Capture the pointer only once it actually moves, so a plain click on the header still toggles collapse.
    if (!state.active) {
      if (Math.hypot(dx, dy) < DRAG_THRESHOLD_PX) return;
      state.active = true;
      element.setPointerCapture(event.pointerId);
    }
    let x = state.originX + dx;
    let y = state.originY + dy;
    // Keep the legend fully inside the map frame: base rect is the current rect minus the current offset.
    const rect = element.getBoundingClientRect();
    const baseLeft = rect.left - offset.x;
    const baseTop = rect.top - offset.y;
    x = Math.min(Math.max(x, frame.left - baseLeft), frame.right - baseLeft - rect.width);
    y = Math.min(Math.max(y, frame.top - baseTop), frame.bottom - baseTop - rect.height);
    setOffset({ x, y });
  };
  const endDrag = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (drag.current?.pointerId === event.pointerId) drag.current = null;
  };

  return (
    <div
      ref={ref}
      className={`${className}${draggable ? " draggable-legend" : ""}${collapsed ? " legend-collapsed" : ""}`}
      aria-label={ariaLabel}
      style={draggable ? { transform: `translate(${offset.x}px, ${offset.y}px)` } : undefined}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
    >
      <button type="button" className="legend-header" aria-expanded={!collapsed} onClick={() => setCollapsed((value) => !value)} title={draggable ? "Click to collapse · drag to move" : "Click to collapse"}>
        <strong>{title}</strong>
        <span className={`layer-control-chevron${collapsed ? "" : " layer-control-chevron-open"}`} aria-hidden="true">▾</span>
      </button>
      {!collapsed && children}
    </div>
  );
}

const MAINLAND_MIN_LATITUDE = 33.6;

function ResetViewButton({ hospitals }: { hospitals: HospitalCollection | null }) {
  const map = useMap();
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  useEffect(() => {
    if (buttonRef.current) L.DomEvent.disableClickPropagation(buttonRef.current);
  }, []);
  const resetView = useCallback(() => {
    // Island hospitals (Santa Catalina, ~33.3°N) are excluded so the reset view zooms in on the mainland cluster.
    const mainland = hospitals
      ? { ...hospitals, features: hospitals.features.filter((feature) => feature.geometry.type !== "Point" || feature.geometry.coordinates[1] >= MAINLAND_MIN_LATITUDE) }
      : null;
    const bounds = mainland ? L.geoJSON(mainland).getBounds() : null;
    if (bounds && bounds.isValid()) {
      map.fitBounds(bounds, { padding: [20, 20], maxZoom: 11 });
    } else {
      map.setView([34.0522, -118.2437], 9);
    }
  }, [hospitals, map]);
  return (
    <button ref={buttonRef} type="button" className="map-reset-button" onClick={resetView} aria-label="Reset map view to show all hospitals" title="Reset view to all hospitals">
      <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="12" cy="12" r="3" /><path d="M12 2v4M12 18v4M2 12h4M18 12h4" />
      </svg>
    </button>
  );
}

function MapViewCoordinator({ tracts, accessibilityActive, accessResult, simulationResult }: {
  tracts: PopulationCollection | null;
  accessibilityActive: boolean;
  accessResult: AccessibilityResult | null;
  simulationResult: EarthquakeExposureResult | null;
}) {
  const map = useMap();
  const countyView = useRef<{ center: L.LatLng; zoom: number } | null>(null);
  const wasInAccess = useRef(false);
  const countyWasFit = useRef(false);
  const lastAccessResult = useRef<AccessibilityResult | null>(null);
  const lastScenarioResult = useRef<EarthquakeExposureResult | null>(null);

  useEffect(() => {
    const rememberCountyView = () => {
      if (!wasInAccess.current) countyView.current = { center: map.getCenter(), zoom: map.getZoom() };
    };
    map.on("moveend zoomend", rememberCountyView);

    if (accessibilityActive) {
      if (!wasInAccess.current) {
        countyView.current = { center: map.getCenter(), zoom: map.getZoom() };
        wasInAccess.current = true;
      }
      if (accessResult && lastAccessResult.current !== accessResult) {
        const [west, south, east, north] = accessResult.study_bounds;
        map.fitBounds([[south, west], [north, east]], { padding: [20, 20], animate: false });
        lastAccessResult.current = accessResult;
      }
    } else if (wasInAccess.current) {
      wasInAccess.current = false;
      lastAccessResult.current = null;
      if (countyView.current) map.setView(countyView.current.center, countyView.current.zoom, { animate: false });
    }

    if (!accessibilityActive && tracts && !countyWasFit.current) {
      const bounds = L.geoJSON(tracts).getBounds();
      if (bounds.isValid()) {
        map.fitBounds(bounds, { padding: [16, 16], maxZoom: 10, animate: false });
        countyWasFit.current = true;
      }
    }

    if (!accessibilityActive && simulationResult && lastScenarioResult.current !== simulationResult) {
      const bounds = L.geoJSON(simulationResult.impact_zones).getBounds();
      bounds.extend([simulationResult.event.epicenter.latitude, simulationResult.event.epicenter.longitude]);
      if (bounds.isValid()) map.fitBounds(bounds, { padding: [18, 18], maxZoom: 10, animate: false });
      lastScenarioResult.current = simulationResult;
    }

    return () => { map.off("moveend zoomend", rememberCountyView); };
  }, [accessibilityActive, accessResult, map, simulationResult, tracts]);
  return null;
}

function MapLayoutCoordinator({ mapVisible, layoutKey }: { mapVisible: boolean; layoutKey: string }) {
  const map = useMap();
  useEffect(() => {
    if (!mapVisible) return;
    const frame = requestAnimationFrame(() => map.invalidateSize({ pan: false }));
    return () => cancelAnimationFrame(frame);
  }, [layoutKey, map, mapVisible]);
  return null;
}

function formatNumber(value: number | null | undefined, maximumFractionDigits = 0): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "Not available";
  return new Intl.NumberFormat("en-US", { maximumFractionDigits }).format(value);
}

function formatExpectedPatients(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "Not available";
  if (value === 0) return "0";
  const options = Math.abs(value) < 1
    ? { maximumSignificantDigits: 4 }
    : { maximumFractionDigits: 2 };
  return new Intl.NumberFormat("en-US", options).format(value);
}

function densityCategory(value: number | null): string {
  if (value == null || !Number.isFinite(value)) return "Density unavailable";
  const band = densityBands.find((item) => value <= item.threshold);
  if (!band) return "Very high density";
  const index = densityBands.indexOf(band);
  return ["Lower density", "Moderate density", "High density", "Very high density", "Highest density band"][index];
}

function createMedicalDemandPopup(
  properties: DemandTractProperties,
  severityOrder: SeverityCategory[],
  distribution: GeographicDistribution,
): HTMLElement {
  const container = document.createElement("div");
  container.className = "medical-demand-popup";

  const heading = document.createElement("strong");
  heading.textContent = `Census tract ${properties.GEOID}`;
  container.append(heading);

  const values: Array<[string, number | string | null | undefined, boolean?]> = [
    ["Tract population", properties.population_estimate],
    ["Total estimated patients", properties.medical_demand_expected, true],
    ["ED-only patients", demandForSeverity(properties, severityOrder, "ed_only"), true],
    ["Acute inpatient patients", demandForSeverity(properties, severityOrder, "acute_inpatient"), true],
    ["Critical inpatient patients", demandForSeverity(properties, severityOrder, "critical_inpatient"), true],
    ["Geographic distribution", distribution === "population_weighted" ? "Population weighted" : "Earthquake exposure weighted"],
  ];
  const details = document.createElement("dl");
  for (const [label, value, isExpectedCount] of values) {
    const term = document.createElement("dt");
    term.textContent = label;
    const description = document.createElement("dd");
    description.textContent = typeof value === "number"
      ? isExpectedCount ? formatExpectedPatients(value) : formatNumber(value)
      : value ?? "Not available";
    details.append(term, description);
  }
  container.append(details);
  return container;
}

function demandForSeverity(
  properties: DemandTractProperties,
  severityOrder: SeverityCategory[],
  severity: SeverityCategory,
): number | null {
  const index = severityOrder.indexOf(severity);
  return index >= 0 ? properties.medical_demand_by_severity?.[index] ?? null : null;
}

function hospitalColor(level: string | null): string {
  if (level === "Comprehensive") return "#793b75";
  if (level === "Standby") return "#d38a32";
  if (level === "Basic") return "#28765a";
  return "#64748b";
}

export default function CountyMap({
  simulationResult,
  medicalDemandResult,
  accessibilityActive,
  accessResult,
  threshold,
  selectedGeoid,
  onSelectOrigin,
  mapVisible,
  layoutKey,
}: {
  simulationResult: EarthquakeExposureResult | null;
  medicalDemandResult: MedicalDemandResult | null;
  accessibilityActive: boolean;
  accessResult: AccessibilityResult | null;
  threshold: number;
  selectedGeoid: string | null;
  onSelectOrigin: (geoid: string) => void;
  mapVisible: boolean;
  layoutKey: string;
}) {
  const [state, setState] = useState<LoadState>("loading");
  const [tracts, setTracts] = useState<PopulationCollection | null>(null);
  const [layerMenuOpen, setLayerMenuOpen] = useState(true);
  const [layerEnabled, setLayerEnabled] = useState(true);
  const [selected, setSelected] = useState<TractProperties | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [hospitalState, setHospitalState] = useState<LoadState>("loading");
  const [hospitals, setHospitals] = useState<HospitalCollection | null>(null);
  const [hospitalLayerEnabled, setHospitalLayerEnabled] = useState(true);
  const [selectedHospital, setSelectedHospital] = useState<HospitalProperties | null>(null);
  const [impactLayerEnabled, setImpactLayerEnabled] = useState(true);
  const [medicalDemandLayerEnabled, setMedicalDemandLayerEnabled] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${apiUrl}/api/population/tracts`, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error(`Population endpoint returned ${response.status}`);
        return (await response.json()) as PopulationCollection;
      })
      .then((collection) => {
        if (!collection || collection.type !== "FeatureCollection" || !Array.isArray(collection.features)) {
          throw new Error("Population response is not a GeoJSON FeatureCollection");
        }
        setTracts(collection);
        setState(collection.features.length ? "ready" : "empty");
      })
      .catch((error: unknown) => {
        if (error instanceof Error && error.name === "AbortError") return;
        setState("error");
      });
    return () => controller.abort();
  }, [reloadKey]);

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${apiUrl}/api/hospitals`, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error(`Hospital endpoint returned ${response.status}`);
        return (await response.json()) as HospitalCollection;
      })
      .then((collection) => {
        if (!collection || collection.type !== "FeatureCollection" || !Array.isArray(collection.features)) {
          throw new Error("Hospital response is not a GeoJSON FeatureCollection");
        }
        setHospitals(collection);
        setHospitalState(collection.features.length ? "ready" : "empty");
      })
      .catch((error: unknown) => {
        if (error instanceof Error && error.name === "AbortError") return;
        setHospitalState("error");
      });
    return () => controller.abort();
  }, []);

  const styleFeature = useCallback((feature?: Feature<Geometry, TractProperties>) => ({
    color: "#ffffff",
    weight: 0.45,
    opacity: 0.85,
    fillColor: densityColor(feature?.properties?.population_density_per_sq_km ?? null),
    fillOpacity: 0.74,
  }), []);

  const bindTractClick = useCallback((feature: Feature<Geometry, TractProperties>, layer: L.Layer) => {
    layer.on("click", () => setSelected(feature.properties));
  }, []);

  const demandFeatures = useMemo<DemandCollection | null>(() => {
    if (!tracts || !medicalDemandResult) return null;
    const byGeoid = new Map(medicalDemandResult.demand_by_tract.map((tract) => [tract.GEOID, tract]));
    return {
      type: "FeatureCollection",
      features: tracts.features.map((feature) => ({
        ...feature,
        properties: {
          ...feature.properties,
          medical_demand_expected: byGeoid.get(feature.properties.GEOID)?.demand_total ?? null,
          medical_demand_by_severity: byGeoid.get(feature.properties.GEOID)?.demand_by_severity ?? null,
        },
      })),
    };
  }, [medicalDemandResult, tracts]);

  const styleDemandFeature = useCallback((feature?: Feature<Geometry, DemandTractProperties>) => ({
    color: "#ffffff",
    weight: 0.5,
    opacity: 0.9,
    fillColor: demandColor(feature?.properties?.medical_demand_expected ?? null),
    fillOpacity: 0.78,
  }), []);

  const bindDemandPopup = useCallback((feature: Feature<Geometry, DemandTractProperties>, layer: L.Layer) => {
    layer.bindPopup(createMedicalDemandPopup(
      feature.properties,
      medicalDemandResult?.severity_category_order ?? [],
      medicalDemandResult?.geographic_distribution ?? "population_weighted",
    ), { maxWidth: 280, className: "medical-demand-popup-shell" });
  }, [medicalDemandResult]);

  const hospitalPointToLayer = useCallback((_feature: Feature<Geometry, HospitalProperties>, latlng: L.LatLng) => {
    return L.circleMarker(latlng, {
      pane: "hospitalMarkers",
      radius: 6,
      color: "#ffffff",
      weight: 1.5,
      fillColor: hospitalColor(_feature.properties.emergency_department_level_dec_31),
      fillOpacity: 0.96,
    });
  }, []);

  const bindHospitalClick = useCallback((feature: Feature<Geometry, HospitalProperties>, layer: L.Layer) => {
    layer.on("click", () => setSelectedHospital(feature.properties));
  }, []);

  const styleImpactFeature = useCallback((feature?: Feature<Geometry, ImpactZoneProperties>) => ({
    color: feature?.properties.color ?? "#65758b",
    weight: 0.5,
    opacity: 0.7,
    fillColor: feature?.properties.color ?? "#65758b",
    fillOpacity: 0.35,
    interactive: false,
  }), []);

  const accessPointToLayer = useCallback((feature: Feature<Geometry, AccessOrigin>, latlng: L.LatLng) => L.circleMarker(latlng, {
    pane: "accessOrigins", radius: feature.properties.status === "newly_unreachable" ? 5 : 3,
    color: "#fff", weight: 0.5, fillColor: accessColor(feature.properties, threshold), fillOpacity: 0.85,
  }), [threshold]);
  const bindOriginClick = useCallback((feature: Feature<Geometry, AccessOrigin>, layer: L.Layer) => {
    layer.on("click", () => onSelectOrigin(feature.properties.geoid));
  }, [onSelectOrigin]);
  const selectedExample = accessResult?.route_examples.find((example) => example.geoid === (selectedGeoid ?? accessResult.route_examples.find((item) => item.closure)?.geoid ?? accessResult.route_examples[0]?.geoid));
  const selectedOrigin = accessResult?.origins.features.find((feature) => feature.properties.geoid === (selectedGeoid ?? selectedExample?.geoid));

  return (
    <div className="county-map-frame">
      <MapContainer
        center={[34.0522, -118.2437]}
        zoom={9}
        minZoom={7}
        scrollWheelZoom
        className="county-map"
        aria-label={accessibilityActive ? "Modeled emergency access, reported closures and route comparison" : "Interactive Los Angeles County population density map"}
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <Pane name="populationPolygons" style={{ zIndex: 400 }}>
          {!accessibilityActive && tracts && layerEnabled && state === "ready" && (
            <LeafletGeoJSON data={tracts} pane="populationPolygons" style={styleFeature} onEachFeature={bindTractClick} />
          )}
        </Pane>
        <Pane name="medicalDemand" style={{ zIndex: 430 }}>
          {!accessibilityActive && demandFeatures && medicalDemandLayerEnabled && (
            <LeafletGeoJSON data={demandFeatures} pane="medicalDemand" style={styleDemandFeature} onEachFeature={bindDemandPopup} />
          )}
        </Pane>
        {/* Reserved between population and hospital panes for future disaster impact layers. */}
        <Pane name="disasterImpacts" style={{ zIndex: 450 }}>
          {!accessibilityActive && simulationResult && impactLayerEnabled && (
            <>
              <LeafletGeoJSON
                data={simulationResult.impact_zones}
                pane="disasterImpacts"
                interactive={false}
                style={styleImpactFeature}
              />
              <CircleMarker
                center={[simulationResult.event.epicenter.latitude, simulationResult.event.epicenter.longitude]}
                radius={8}
                pane="disasterImpacts"
                pathOptions={{ color: "#fff", weight: 2, fillColor: "#242b35", fillOpacity: 1 }}
                interactive={false}
              />
            </>
          )}
        </Pane>
        <Pane name="accessOrigins" style={{ zIndex: 460 }}>
          {accessResult && <>
            <LeafletGeoJSON key={`origins-${threshold}`} data={accessResult.origins} pane="accessOrigins" pointToLayer={accessPointToLayer} onEachFeature={bindOriginClick} />
          </>}
        </Pane>
        <Pane name="accessRoutes" style={{ zIndex: 470 }}>
          {accessResult && <>
            <LeafletGeoJSON data={accessResult.closures} pane="accessRoutes" style={{ color: "#b83235", weight: 4, opacity: 0.85 }} interactive={false} />
            {selectedExample?.baseline && <LeafletGeoJSON key={`${selectedExample.geoid}-before`} data={selectedExample.baseline} pane="accessRoutes" style={{ color: "#2257ac", weight: 5, dashArray: "8 6", opacity: 0.9 }} interactive={false} />}
            {selectedExample?.closure && <LeafletGeoJSON key={`${selectedExample.geoid}-after`} data={selectedExample.closure} pane="accessRoutes" style={{ color: "#d47615", weight: 4, opacity: 0.9 }} interactive={false} />}
            {selectedOrigin && <CircleMarker center={[selectedOrigin.geometry.coordinates[1], selectedOrigin.geometry.coordinates[0]]} radius={8} pane="accessRoutes" pathOptions={{ color: "#18221f", weight: 2, fillColor: "#fff", fillOpacity: 1 }} interactive={false} />}
          </>}
        </Pane>
        <Pane name="hospitalMarkers" style={{ zIndex: 500 }}>
          {!accessibilityActive && hospitals && hospitalLayerEnabled && hospitalState === "ready" && (
            <LeafletGeoJSON data={hospitals} pane="hospitalMarkers" pointToLayer={hospitalPointToLayer} onEachFeature={bindHospitalClick} />
          )}
          {accessResult?.hospitals.features.map((feature) => <CircleMarker key={feature.properties.facility_id} center={[feature.geometry.coordinates[1], feature.geometry.coordinates[0]]} pane="hospitalMarkers" radius={6} pathOptions={{ color: "#fff", weight: 2, fillColor: "#245a47", fillOpacity: 1 }} interactive={false} />)}
        </Pane>
        <MapViewCoordinator tracts={tracts} accessibilityActive={accessibilityActive} accessResult={accessResult} simulationResult={simulationResult} />
        <MapLayoutCoordinator mapVisible={mapVisible} layoutKey={layoutKey} />
        {!accessibilityActive && <ResetViewButton hospitals={hospitals} />}
      </MapContainer>

      {!accessibilityActive && <div className="layer-control">
        <button
          type="button"
          className="layer-control-header"
          aria-expanded={layerMenuOpen}
          aria-controls="map-layer-list"
          onClick={() => setLayerMenuOpen((open) => !open)}
        >
          <span>Layers</span>
          <span className={`layer-control-chevron${layerMenuOpen ? " layer-control-chevron-open" : ""}`} aria-hidden="true">▾</span>
        </button>
        {layerMenuOpen && (
          <div className="layer-control-list" id="map-layer-list">
            <label className="layer-row" style={{ "--layer-color": "var(--green)" } as CSSProperties}>
              <input type="checkbox" checked={layerEnabled} disabled={state !== "ready"} onChange={(event) => setLayerEnabled(event.target.checked)} />
              <span className="toggle-indicator" />
              <span>Population density</span>
            </label>
            <label className="layer-row" style={{ "--layer-color": "#793b75" } as CSSProperties}>
              <input type="checkbox" checked={hospitalLayerEnabled} disabled={hospitalState !== "ready"} onChange={(event) => setHospitalLayerEnabled(event.target.checked)} />
              <span className="toggle-indicator" />
              <span>Hospitals</span>
            </label>
            <label className="layer-row" style={{ "--layer-color": "#c57546" } as CSSProperties}>
              <input
                type="checkbox"
                checked={Boolean(simulationResult) && impactLayerEnabled}
                disabled={!simulationResult}
                aria-describedby={!simulationResult ? "earthquake-toggle-reason" : undefined}
                onChange={(event) => setImpactLayerEnabled(event.target.checked)}
              />
              <span className="toggle-indicator" />
              <span className="impact-layer-copy">
                <span>Earthquake impact</span>
                {!simulationResult && <small id="earthquake-toggle-reason">Run earthquake exposure first</small>}
              </span>
            </label>
            <label className="layer-row" style={{ "--layer-color": "#4c8e9b" } as CSSProperties}>
              <input type="checkbox" checked={medicalDemandLayerEnabled} disabled={!demandFeatures} onChange={(event) => setMedicalDemandLayerEnabled(event.target.checked)} />
              <span className="toggle-indicator" />
              <span>Medical demand</span>
            </label>
          </div>
        )}
      </div>}

      {accessibilityActive && accessResult && <div className="access-map-legend" aria-label="Modeled access legend">
        <strong>Additional ED travel time · model</strong>
        {[["#498979", `<${threshold} min`], ["#b65c19", `≥${threshold} min`], ["#872a60", "Newly unreachable"], ["#86918a", "Baseline-unreachable · coverage limit"], ["#b83235", "Reported closures · mapped"], ["#245a47", "Modeled ED destinations"]].map(([color, label]) => <span className="legend-row" key={label}><i style={{ backgroundColor: color }} />{label}</span>)}
        <small>Click a block for its comparison.</small>
      </div>}

      {accessibilityActive && !accessResult && <div className="map-state map-state-loading" role="status">Loading Palisades accessibility scenario…</div>}
      {!accessibilityActive && state === "loading" && <div className="map-state map-state-loading" role="status">Loading ACS tract estimates…</div>}
      {!accessibilityActive && state === "empty" && <div className="map-state" role="status">No population tract features were returned.</div>}
      {!accessibilityActive && state === "error" && (
        <div className="map-state map-state-error" role="alert">
          <strong>Population layer unavailable</strong>
          <span>Processed GeoJSON could not be loaded from the API.</span>
          <button
            type="button"
            onClick={() => {
              setState("loading");
              setSelected(null);
              setReloadKey((key) => key + 1);
            }}
          >Retry</button>
        </div>
      )}

      {!accessibilityActive && hospitalState === "loading" && <div className="hospital-map-state" role="status">Loading HCAI hospital points...</div>}
      {!accessibilityActive && hospitalState === "empty" && <div className="hospital-map-state" role="status">No hospital points were returned.</div>}
      {!accessibilityActive && hospitalState === "error" && <div className="hospital-map-state hospital-error" role="alert">Hospital layer unavailable. Check the processed HCAI file and API.</div>}

      {!accessibilityActive && hospitals && hospitalState === "ready" && hospitalLayerEnabled && (
        <LegendBox className="hospital-legend" ariaLabel="Hospital marker legend" title="Hospital ED level · 2025">
          {["Basic", "Standby", "Comprehensive", "Not reported"].map((level) => (
            <span className="legend-row" key={level}><i className="hospital-marker-legend" style={{ backgroundColor: hospitalColor(level === "Not reported" ? null : level) }} />{level}</span>
          ))}
          <small>HCAI licensed level at year end</small>
        </LegendBox>
      )}

      <div className="legend-stack">
        {!accessibilityActive && simulationResult && impactLayerEnabled && (
          <LegendBox className="impact-legend" ariaLabel="Earthquake MMI intensity legend" title={`${simulationResult.event.name} · MMI`} draggable>
            {simulationResult.model_configuration.intensity_classes.map((intensity) => (
              <span className="legend-row" key={intensity.id}><i style={{ backgroundColor: intensity.color }} />{intensity.label}</span>
            ))}
            <small>MMI exposure zones · no damage inference</small>
          </LegendBox>
        )}
        {!accessibilityActive && demandFeatures && medicalDemandLayerEnabled && (
          <LegendBox className="medical-demand-legend" ariaLabel="Expected medical demand per tract legend" title="Expected patients per tract">
            <small>Fractional scenario estimate</small>
            {demandBands.map((band) => <span className="legend-row" key={band.label}><i style={{ backgroundColor: band.color }} />{band.label}</span>)}
            <small>Gray means zero or no estimate.</small>
          </LegendBox>
        )}
        {!accessibilityActive && tracts && state === "ready" && layerEnabled && (
          <LegendBox className="population-legend" ariaLabel="Population density legend" title="Population density">
            <span className="legend-unit">people per km² of land</span>
            {densityBands.map((band) => (
              <span className="legend-row" key={band.label}>
                <i style={{ backgroundColor: band.color }} />{band.label}
              </span>
            ))}
            <span className="legend-row"><i className="legend-no-data" />No land area</span>
          </LegendBox>
        )}
      </div>

      {!accessibilityActive && selectedHospital && (
        <section className="hospital-detail" aria-label="Selected hospital details">
          <button type="button" className="tract-detail-close" onClick={() => setSelectedHospital(null)} aria-label="Close hospital details">×</button>
          <span className="section-kicker">HCAI FACILITY {selectedHospital.facility_id}</span>
          <strong>{selectedHospital.hospital_name ?? "Unnamed facility"}</strong>
          <small>{selectedHospital.address ?? "Address unavailable"}{selectedHospital.city ? `, ${selectedHospital.city}` : ""}</small>
          <dl>
            <div><dt>Licensed beds</dt><dd>{formatNumber(selectedHospital.total_licensed_beds)}</dd></div>
            <div><dt>ED treatment stations · reported</dt><dd>{formatNumber(selectedHospital.emergency_treatment_stations_dec_31)}</dd></div>
            <div><dt>Emergency department classification</dt><dd>{selectedHospital.emergency_department_level_dec_31 ?? "Not reported"}</dd></div>
            <div><dt>Trauma designation</dt><dd>{selectedHospital.emsa_trauma_designation_year_end ?? selectedHospital.trauma_center_designation ?? "Not reported"}</dd></div>
            <div><dt>General acute care / med-surg</dt><dd>{formatNumber(selectedHospital.general_acute_care_licensed_beds)} / {formatNumber(selectedHospital.medical_surgical_licensed_beds)}</dd></div>
            <div><dt>Intensive care / burn</dt><dd>{formatNumber(selectedHospital.intensive_care_licensed_beds)} / {formatNumber(selectedHospital.burn_care_licensed_beds)}</dd></div>
            <div><dt>Annual ED traffic</dt><dd>{formatNumber(selectedHospital.annual_emergency_department_visits)}</dd></div>
            <div><dt>ED treatment stations · Dec 31</dt><dd>{formatNumber(selectedHospital.emergency_treatment_stations_dec_31)}</dd></div>
            <div><dt>ED admissions</dt><dd>{formatNumber(selectedHospital.admissions_from_emergency_department)}</dd></div>
            <div><dt>Historical general acute care occupancy</dt><dd>{selectedHospital.gac_historical_occupancy_proxy == null ? "Not available" : `${formatNumber(selectedHospital.gac_historical_occupancy_proxy * 100, 1)}%`}</dd></div>
            <div><dt>Historical ICU occupancy</dt><dd>{selectedHospital.icu_historical_occupancy_proxy == null ? "Not available" : `${formatNumber(selectedHospital.icu_historical_occupancy_proxy * 100, 1)}%`}</dd></div>
            <div><dt>GAC avg daily census proxy</dt><dd>{formatNumber(selectedHospital.gac_estimated_average_daily_census, 1)}</dd></div>
            <div><dt>GAC unoccupied bed proxy</dt><dd>{formatNumber(selectedHospital.gac_estimated_average_unoccupied_licensed_beds_proxy, 1)}</dd></div>
          </dl>
          <small>Licensed beds are a reported snapshot. Occupancy and estimated availability are historical utilization proxies, not current staffed capacity. A missing ED or trauma classification means unreported or unverified, not confirmed absence of service.</small>
        </section>
      )}

      {!accessibilityActive && selected && (
        <section className="tract-detail" aria-label="Selected census tract details">
          <button type="button" className="tract-detail-close" onClick={() => setSelected(null)} aria-label="Close tract details">×</button>
          <span className="section-kicker">SELECTED CENSUS TRACT</span>
          <strong>{selected.NAMELSAD || `Census Tract ${selected.NAME}`}</strong>
          <dl>
            <div><dt>GEOID</dt><dd>{selected.GEOID}</dd></div>
            <div><dt>Estimated residents</dt><dd>{formatNumber(selected.population_estimate)}</dd></div>
            <div><dt>Land area</dt><dd>{formatNumber(selected.land_area_sq_km, 2)} km²</dd></div>
            <div><dt>Population density</dt><dd>{formatNumber(selected.population_density_per_sq_km)} people/km²</dd></div>
            <div><dt>Density category</dt><dd>{densityCategory(selected.population_density_per_sq_km)}</dd></div>
          </dl>
          <small>Census tracts are small statistical areas used to summarize population. 2020–2024 ACS 5-Year estimate; tract ID and GEOID identify the area. Density colors use the map legend bands.</small>
        </section>
      )}
    </div>
  );
}
