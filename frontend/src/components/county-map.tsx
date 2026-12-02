"use client";

import L from "leaflet";
import type { Feature, FeatureCollection, Geometry } from "geojson";
import { useCallback, useEffect, useState } from "react";
import { GeoJSON as LeafletGeoJSON, MapContainer, TileLayer, useMap } from "react-leaflet";

import { apiUrl } from "@/lib/api";

type TractProperties = {
  GEOID: string;
  NAME: string;
  NAMELSAD: string;
  population_estimate: number;
  land_area_sq_km: number;
  population_density_per_sq_km: number | null;
};

type PopulationCollection = FeatureCollection<Geometry, TractProperties>;
type LoadState = "loading" | "ready" | "empty" | "error";

const densityBands = [
  { threshold: 1_000, label: "0–1,000", color: "#eff6e9" },
  { threshold: 3_000, label: "1,001–3,000", color: "#cce6bf" },
  { threshold: 6_000, label: "3,001–6,000", color: "#91c98f" },
  { threshold: 10_000, label: "6,001–10,000", color: "#4fa77f" },
  { threshold: Number.POSITIVE_INFINITY, label: ">10,000", color: "#17664f" },
];

function densityColor(density: number | null): string {
  if (density === null || !Number.isFinite(density)) return "#d8ddda";
  return densityBands.find((band) => density <= band.threshold)?.color ?? "#17664f";
}

function FitCountyBounds({ data }: { data: PopulationCollection }) {
  const map = useMap();
  useEffect(() => {
    const bounds = L.geoJSON(data).getBounds();
    if (bounds.isValid()) map.fitBounds(bounds, { padding: [16, 16], maxZoom: 10 });
  }, [data, map]);
  return null;
}

function formatNumber(value: number | null | undefined, maximumFractionDigits = 0): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "Not available";
  return new Intl.NumberFormat("en-US", { maximumFractionDigits }).format(value);
}

export default function CountyMap() {
  const [state, setState] = useState<LoadState>("loading");
  const [tracts, setTracts] = useState<PopulationCollection | null>(null);
  const [layerEnabled, setLayerEnabled] = useState(true);
  const [selected, setSelected] = useState<TractProperties | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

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

  return (
    <div className="county-map-frame">
      <MapContainer
        center={[34.0522, -118.2437]}
        zoom={9}
        minZoom={7}
        scrollWheelZoom
        className="county-map"
        aria-label="Interactive Los Angeles County population density map"
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        {tracts && layerEnabled && state === "ready" && (
          <>
            <LeafletGeoJSON data={tracts} style={styleFeature} onEachFeature={bindTractClick} />
            <FitCountyBounds data={tracts} />
          </>
        )}
      </MapContainer>

      <label className="population-layer-toggle">
        <input
          type="checkbox"
          checked={layerEnabled}
          disabled={state !== "ready"}
          onChange={(event) => setLayerEnabled(event.target.checked)}
        />
        <span className="toggle-indicator" />
        <span>Population density</span>
      </label>

      {state === "loading" && <div className="map-state map-state-loading" role="status">Loading ACS tract estimates…</div>}
      {state === "empty" && <div className="map-state" role="status">No population tract features were returned.</div>}
      {state === "error" && (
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

      {tracts && state === "ready" && layerEnabled && (
        <div className="population-legend" aria-label="Population density legend">
          <strong>Population density</strong>
          <span className="legend-unit">people per km² of land</span>
          {densityBands.map((band) => (
            <span className="legend-row" key={band.label}>
              <i style={{ backgroundColor: band.color }} />{band.label}
            </span>
          ))}
          <span className="legend-row"><i className="legend-no-data" />No land area</span>
        </div>
      )}

      {selected && (
        <section className="tract-detail" aria-label="Selected census tract details">
          <button type="button" className="tract-detail-close" onClick={() => setSelected(null)} aria-label="Close tract details">×</button>
          <span className="section-kicker">SELECTED CENSUS TRACT</span>
          <strong>{selected.NAMELSAD || `Census Tract ${selected.NAME}`}</strong>
          <dl>
            <div><dt>GEOID</dt><dd>{selected.GEOID}</dd></div>
            <div><dt>Population estimate</dt><dd>{formatNumber(selected.population_estimate)}</dd></div>
            <div><dt>Land area</dt><dd>{formatNumber(selected.land_area_sq_km, 2)} km²</dd></div>
            <div><dt>Density</dt><dd>{formatNumber(selected.population_density_per_sq_km)} people/km²</dd></div>
          </dl>
          <small>2020–2024 ACS 5-Year Estimate</small>
        </section>
      )}
    </div>
  );
}
