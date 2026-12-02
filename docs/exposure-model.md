# Spatial exposure model

## What the model means

An earthquake **magnitude** is a source-level measurement that gives one reported size for an event; **MMI** describes estimated shaking at a location and varies across the map. The app uses the catalog's reported moment magnitude for event details and the supplied ShakeMap XML's continuous MMI grid for spatial exposure. See the [USGS magnitude and intensity explanation](https://www.usgs.gov/faqs/what-difference-between-earthquake-magnitude-and-earthquake-intensity-what-modified-mercalli).

The intensity bins are modeling/display classes based on rounded continuous MMI values, **not injury, damage, or hospital-capacity thresholds**:

| Class | Exact interval |
| --- | --- |
| Below 4.5 | MMI < 4.5 |
| 4.5 to below 5.5 | 4.5 ≤ MMI < 5.5 |
| 5.5 to below 6.5 | 5.5 ≤ MMI < 6.5 |
| 6.5 to below 7.5 | 6.5 ≤ MMI < 7.5 |
| 7.5 to below 8.5 | 7.5 ≤ MMI < 8.5 |
| 8.5 and above | MMI ≥ 8.5 |

Each finite grid value belongs to exactly one interval. Missing MMI samples are omitted from valid coverage and contribute to the outside-coverage result.

## Grid cells and geographic calculations

The XML stores point samples at regular longitude/latitude nodes, not filled polygons. To calculate area exposure, the earthquake-specific ingestion code reconstructs a rectangular cell around each valid node:

1. Validate `nlon`, `nlat`, grid bounds, `LON`, `LAT`, nominal steps, and row/column coordinate order against the raw XML.
2. Use the midpoint between each pair of actual adjacent nodes as their shared boundary. The first and last edges extend half the adjacent interval beyond the endpoint node. This preserves a non-overlapping partition despite four-decimal coordinate rounding and rounded nominal steps.
3. Assign the node's authoritative continuous `MMI` value to its cell, then classify the cell into the six mutually exclusive bins.
4. Transform cell polygons and Census tract polygons to **California Albers EPSG:3310** before intersection or area measurement. Source and output GeoJSON coordinates remain EPSG:4326.

The cell boundaries are a reconstruction for this model, not polygons supplied by USGS. The two supplied contour products are `MultiLineString` isolines and are not filled or used for area allocation. The ZIP shapefiles contain polygon/multipolygon GIS products, but the XML grid is the MMI source of truth.

The shared hazard-independent implementation is `backend/app/exposure_model.py`. It receives projected tract polygons, mutually exclusive classified impact cells, and their class indices. A Shapely `STRtree` indexes the cell polygons. For each tract, the engine queries candidate cells, intersects only those candidates, and sums intersection area by class. Its work scales with indexed lookups plus actual tract-cell intersections, rather than checking every grid cell against every tract.

## Population exposure and conservation

For tract *t* and intensity class *k*:

```text
exposed_population[t, k] = tract_population[t]
                          × intersection_area[t, k]
                          / full_tract_polygon_area[t]
```

Intersection areas and the denominator come from the same EPSG:3310 geometries. The supplied processed population file includes `ALAND`-based land area as a numeric field, but not a land-only polygon. Therefore this implementation uses **full TIGER tract polygon geometry area for both numerator and denominator**. It does not divide a full-geometry intersection by land area. Water is included consistently in the overlay; this means uniform population can be allocated over water in coastal tracts and may understate density/exposure on inhabited land. This limitation is preferable to mixing incompatible area measures and is called out in API assumptions.

Population is assumed uniformly distributed inside each tract geometry. For each tract, the engine allocates the covered area to classes and the remaining area to `population_outside_shakemap_coverage`. It keeps fractional estimates in stored results; the frontend rounds only for display. Invalid polygons are repaired with `make_valid` when the result remains a polygon; empty, non-polygon, or zero-area records are explicitly excluded with their population reported. Tiny floating-point area residuals within a documented relative tolerance are normalized and counted in `numerical_area_adjustment_count`.

The conservation check is:

```text
sum(population in all MMI classes)
+ population outside valid ShakeMap cells
+ population excluded for unusable geometry
= input tract population estimate
```

The processed LA County geometries sum to about 12,300.99 km², compared with about 10,516.01 km² of ACS/TIGER land area. The difference reflects water included by full tract polygons. The 9,808,667 total is a 2020–2024 ACS estimate, not real-time population, a count of people present during the earthquake, or an injury/casualty estimate.

## Hospital exposure

For each hospital, the service checks that its point falls within the reconstructed cell coverage. It bilinearly interpolates continuous MMI from the four neighboring valid XML nodes. At grid edges, it clamps to the nearest edge interval only within the reconstructed half-cell boundary; outside coverage returns `estimated_mmi: null`. The same interpolation is applied to `STDMMI` when the aligned uncertainty grid is present.

The result preserves facility ID/name, coordinates, estimated MMI and MMI standard error, coverage, year-end ED level and eligibility, and reported total/GAC/ICU licensed beds. It counts facilities and reported ED levels by MMI class, and sums each bed field separately. Total, GAC, and ICU bed categories overlap and are not additive. Exposure says only that a hospital location lies in a ShakeMap cell; it does not imply damage, closure, staffing, service interruption, or capacity reduction.

## Actual precomputed results

All three scenarios use the 9,808,667 total estimated population and retain 2,498 tract-level estimates in the result. Exposure figures below are model estimates; shown population values are rounded to whole people for readability.

| Scenario | County area covered | Population outside coverage | Partially covered tracts | Hospitals outside coverage | Build time* | Result/API size |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Northridge | 100.0% | 0 | 0 | 0 | 3.06 s | 716 KB |
| Chino Hills | 93.1% | 5,971 | 9 | 0 | 3.93 s | 678 KB |
| Ojai | 100.0% | 0 | 0 | 0 | 5.34 s | 651 KB |

*Per-event time includes XML/source validation, projection, spatial intersections, and impact-zone generation; artifact JSON writing follows the measured calculation. The full local pipeline took 12.68 s and is timed in `earthquake_scenarios.json`.

| Scenario | <4.5 | 4.5–<5.5 | 5.5–<6.5 | 6.5–<7.5 | 7.5–<8.5 | ≥8.5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Northridge population | 947 | 350,355 | 4,686,911 | 2,620,587 | 1,896,957 | 252,910 |
| Chino Hills population | 6,732,686 | 2,656,295 | 413,715 | 0 | 0 | 0 |
| Ojai population | 9,808,667 | 0 | 0 | 0 | 0 | 0 |
| Northridge hospitals | 0 | 6 | 40 | 24 | 16 | 1 |
| Chino Hills hospitals | 62 | 23 | 2 | 0 | 0 | 0 |
| Ojai hospitals | 87 | 0 | 0 | 0 | 0 | 0 |

For hospitals with a reported year-end ED level, the count by class is available as `ed_level_reported_count`; exposed bed totals for total/GAC/ICU licensed beds are in the same API rows. Each result passed the population conservation check, with numerical residuals below 2×10⁻⁹ people before serialization.

## API and frontend data flow

From the repository root in PowerShell, `cd backend`, activate `.\.venv\Scripts\Activate.ps1`, then run `python -m app.earthquake_ingestion` to regenerate all three event artifacts.

- `GET /api/disasters/earthquakes` reads the compact scenario registry.
- `POST /api/simulations/exposure` accepts `{ "disaster_type": "earthquake", "event_id": "ci3144585" }` and serves its precomputed JSON result. Unsupported IDs return 404, missing artifacts return 503, and wildfire currently returns 501.
- The response includes event/source metadata, assumptions, aggregate and tract-level population exposure, hospital summaries and facilities, county-clipped impact-zone GeoJSON, coverage, warnings, and source attribution.
- Next.js loads the scenario list, posts the selected ID when Run is pressed, and passes the result to the Leaflet map. The impact GeoJSON is drawn in the reserved `disasterImpacts` pane at z-index 450, with `interactive: false` so clicks reach census tracts. Population remains at 400 and hospitals at 500. The result panel displays aggregate population/hospital exposure and coverage warnings.

## Developer walkthrough

1. `parse_shakemap_grid()` reads namespaced XML, finds `MMI` or `STDMMI` by field name, reshapes row-major data using declared dimensions, checks grid coordinates and records missing samples.
2. `_source_discrepancies()` compares catalog origin, magnitude, depth, and epicenter with ShakeMap event metadata. `_read_supplementary_metadata()` checks contour/rupture identity and inspects the supplied supporting files.
3. `_coordinate_cell_geometries()` reconstructs midpoint-bounded cells around actual nodes; `classify_mmi()` maps each continuous value to one class.
4. `_build_one_scenario()` projects the cells and county tracts to EPSG:3310, calls `calculate_area_weighted_exposure()`, samples hospital MMI/uncertainty, and creates simplified county-clipped GeoJSON for the map. Simplification is display-only; calculations use unsimplified grid cells.
5. `build_earthquake_datasets()` writes a registry and one compact precomputed result per event. `disasters.py` and `simulations.py` serve those artifacts without parsing source grids per request.

## Limitations

- MMI zones are ShakeMap estimates and are discretized by the requested bins; they are not health-impact thresholds.
- Uniform within-tract population and full-geometry area weighting do not represent address-level population or water-free settlement patterns.
- ShakeMap coverage differs by scenario. Uncovered area is explicitly unknown, not low shaking.
- The hospital layer reflects 2025 reported licensed capacity and ED classification, not current capacity.
- This phase estimates residential population and geographic hospital exposure only. It does not model injuries, casualties, evacuation, damage, closures, capacity loss, allocation, or routing.
