# Road Network and Healthcare Accessibility (P0.3A)

## Direction and status

P0.3 now focuses on healthcare accessibility, network redundancy, and infrastructure vulnerability analysis using geographic network data. It does not implement behavioral patient movement, hospital assignment, or patient allocation. This document describes the offline tract-to-hospital driving-time preprocessing pipeline in `backend/app/accessibility_ingestion.py`.

The routing and artifact-building code is implemented and covered by synthetic-graph unit tests. The small live OSM feasibility test could not be completed in this environment: the sandbox denied the Overpass socket (`WinError 10013`); the one elevated retry did not return before it was interrupted. Consequently, no full county graph, real-network validation results, or accessibility matrix artifact has been generated. The ingestion remains incomplete until the small real-network feasibility step succeeds.

The existing Windows-native backend environment is Python 3.12.10 with GeoPandas 1.2.0, Shapely 2.2.0, Pyogrio 0.13.0, and PyProj 3.8.0. OSMnx 2.2.0 and NetworkX 3.7 were added without upgrading the existing stack; `pip check` reports no broken requirements. SciPy and Rtree are not used: Shapely 2 supplies the STRtree-backed GeoPandas spatial index, and NetworkX performs shortest paths.

## Inputs and identifiers

- Origins are the existing 2,498 ACS tract polygons in `data/processed/la_county_acs2024_population.geojson`, keyed by `GEOID`, retaining `population_estimate`. Their estimates sum to **9,808,667**. The file is EPSG:4326 and contains 2,497 Polygons and one MultiPolygon; no geometry or identifier nulls were found during inspection.
- Destinations are the existing 87 HCAI hospital Points in `data/processed/la_county_hospitals_2025.geojson`, keyed by `facility_id`. The file is EPSG:4326; hospital name, year-end ED classification, ED eligibility, trauma designation, and selected bed fields are retained. ED classification is reported for 68 hospitals and null for 19.
- County bounds are derived by dissolving all tract geometries. Buffering and representative-point calculations use California Albers EPSG:3310; coordinates are transformed to the graph's CRS for snapping.
- Each tract uses Shapely `representative_point()` in EPSG:3310. It lies inside its tract polygon, including multipart geometries, but is not a residential address and does not represent all residents. A tract's population is retained even when its origin cannot be snapped.

## Network source, download, and storage

The planned source is OpenStreetMap's directed `drive` street network via OSMnx/Overpass. OSMnx builds a directed `MultiDiGraph`; `retain_all=True` keeps disconnected components and the drive network preserves one-way direction. The current documented buffer default is **10,000 m** around the dissolved tract geometry. This is a configurable engineering assumption intended to reduce edge effects for county-contained origins and destinations; it is not an empirically optimized distance. `truncate_by_edge=True` also retains edge-connected boundary nodes.

OSMnx HTTP caching is enabled at `data/raw/osm/cache/`. The raw, local graph is saved as `data/raw/osm/la_county_drive_buffer_10000m.graphml`; `data/raw/` is already excluded from Git. A local GraphML can be used to rerun projection, speed imputation, snapping, routing, and artifact generation without network access. `--download` explicitly refreshes the graph. No live data is downloaded at application/API runtime.

The resulting artifact records OSM attribution (`© OpenStreetMap contributors`), Open Database License (ODbL) 1.0, retrieval timestamp when known, graph extent/buffer, node/edge counts, graph CRS, and method metadata. Preserve attribution and review ODbL obligations before redistributing the graph or derived accessibility database; see the [OSM attribution guidance](https://osmfoundation.org/wiki/Licence/Attribution_Guidelines) and [ODbL legal FAQ](https://osmfoundation.org/wiki/Licence/Licence_and_Legal_FAQ). OSMnx method references: [installation](https://osmnx.readthedocs.io/en/stable/installation.html), [graph retrieval](https://osmnx.readthedocs.io/en/stable/user-reference.html#graph-from-polygon), and [speed/travel-time routing](https://osmnx.readthedocs.io/en/stable/user-reference.html#routing).

## Speeds and routing

`ox.routing.add_edge_speeds` retains parseable OSM `maxspeed` values, converts mph tags to km/h, imputes missing values using the mean tagged speed for the edge's `highway` class, and uses the mean of available class averages where a class has no tagged speeds. This is a reproducible OSMnx default, not a locally calibrated speed model. `ox.routing.add_edge_travel_times` computes edge seconds from length and speed. These times estimate **free-flow driving conditions**; they are not observed traffic, ambulance response times, congestion, emergency dispatch times, or disaster-specific road conditions.

Graph nodes are indexed in EPSG:3310 with Shapely's STRtree spatial index, available through the existing Shapely 2 dependency. Each tract and hospital point is snapped to its nearest node; snap distances are recorded. The configurable default maximum snap distance is **2,000 m**. Locations over that threshold or with invalid coordinates are marked invalid/unknown and are not routed. This cutoff is a provisional coverage policy to be reviewed against actual snap-distance distributions.

For each valid hospital, the pipeline runs one single-source Dijkstra search from that node on a reversed directed graph, using `travel_time` seconds. This returns original tract-to-hospital directed costs while respecting one-way edges. NetworkX's MultiDiGraph weight handling uses the minimum weight among parallel edges. Every input identifier is sorted lexically; matrix rows are `GEOID`s and columns are `facility_id`s.

The versioned JSON matrix is planned at `data/processed/la_county_hospital_accessibility_v1.json`. `travel_time_seconds[row][column]` is a finite nonnegative value for a reachable pair and `null` otherwise; the parallel `route_status` cell distinguishes `reachable`, `unreachable` (both endpoints snapped, no directed path), and `unknown` (invalid/unavailable endpoint coverage). Null is never replaced with zero or an arbitrary sentinel. Coverage metadata includes valid/invalid origin and destination counts, total and valid-origin population, population coverage, and reachable/unreachable/unknown pair counts.

## Boundary, islands, and interpretation limits

The buffer reduces, but does not eliminate, artificial boundary effects; a shortest route may leave the downloaded graph extent. `retain_all=True` keeps islands and disconnected components rather than dropping them. A disconnected valid pair is reported as unreachable. A point too far from any graph node is unknown, with its identifier, snap distance where available, and tract population retained.

The current processed tract polygons include full geometry (including water), not land-only polygons. A representative point can therefore be a poor proxy for settlement in some coastal tracts. The 2 km snap cutoff prevents very distant snaps, and islands without a nearby routable node remain unknown rather than being assigned zero time or a mainland route. It cannot detect every short cross-water snap; review individual snap locations and distances when a real network becomes available. Census population estimates remain tract totals, not address-level population locations.

The matrix is a static network snapshot. It does not account for closures, bridge failures, road damage, traffic, evacuation, ambulance restrictions, hospital eligibility, operating status, or capacity. Future network vulnerability analysis should model road/hospital disruptions as explicit scenarios and keep unknown coverage separate from network failure.

## Reproducible commands

From the repository root in PowerShell, first allow the single small OSMnx feasibility run to succeed. Then run the county ingestion once:

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.accessibility_ingestion --download
```

The command derives its buffered county geometry from processed tract data, enables OSMnx response caching, saves the raw GraphML outside Git, and writes the compact processed matrix. To rebuild from an existing local graph without network access:

```powershell
.\.venv\Scripts\python.exe -m app.accessibility_ingestion
```

The raw graph can be refreshed with `--download`; optional `--graph`, `--output`, `--buffer-meters`, and `--max-snap-distance-meters` arguments support reproducible local variants. No FastAPI route or existing simulation contract is changed by this preprocessing stage.

## Validation and current results

The focused tests are in `backend/tests/test_accessibility_ingestion.py`. They exercise one-way direction, reverse-graph calculations against forward shortest paths on the same graph, parallel edges, disconnected and unknown routes, OSMnx speed imputation and edge-time calculation, valid/excessive/invalid snaps, deterministic order, matrix shape, identifier uniqueness, population coverage, and the checked-in tract/hospital input schemas. Nine focused tests passed in 0.355 s; the full 74-test backend suite passed in 6.337 s. These are code-test runtimes, not graph download or preprocessing timings. Synthetic graph tests are algorithm tests only, not substitute road data or real-route validation.

The representative real-world feasibility measurements, full graph counts, valid/invalid origin and destination counts, reachable/unreachable/unknown pair totals, population coverage, timings, memory, and artifact size remain unavailable because Overpass access was not completed. The first ordinary execution failed on the environment's blocked socket before reaching Overpass. The elevated retry remained active without returning an OSMnx result and was manually interrupted; it produced no successful response or cached network payload. The reason the elevated attempt did not return is unresolved. Do not treat a route or coverage result as externally validated against driving observations. After restoring network access, first rerun one small urban network and verify a real tract-to-hospital route, then make the buffered county request and record all measures in this document and `docs/dev-status.md`.

## P0.3B follow-up

- Complete the real OSMnx feasibility and buffered county graph ingestion; confirm buffer and snap thresholds against observed graph coverage.
- Generate and review the full matrix, including Catalina/island tracts, graph components, missing speeds, invalid snaps, and incomplete coverage.
- Compare a sample to independent shortest-path calculations on the same saved graph and capture runtime, peak memory, and artifact size.
- Design later accessibility and resilience metrics (for example nearest eligible hospital travel time, reachable hospital count within stated thresholds, closure sensitivity, and network bottlenecks) without inferring patient choices or implementing patient allocation.
- Decide whether and how future backend consumers should load this artifact. This phase leaves existing API contracts and frontend unchanged.
