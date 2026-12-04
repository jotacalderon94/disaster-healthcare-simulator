# Palisades reported-closure accessibility prototype

This prototype asks which western Los Angeles communities lose geographic access to a modeled emergency department when three restrictions reported by CAL FIRE are applied. Hospital service planners or county response teams can inspect affected residential blocks and detours before investigating a response. It fits Track 2, Problem 4: residents and ED destinations are connected through a directed road network.

**It is a counterfactual on a contemporary road graph, not a reconstruction of January 2025 journeys.** The observations establish reported restrictions, not actual travel times, hospital availability, patient arrivals, or the effectiveness of an intervention.

## Measured prototype results

Generated from the OSM snapshot `2026-12-03T05:31:58Z`, using the CAL FIRE report published **January 8, 2025, 23:10 PST**. The report timestamp does not establish closure start/end times.

| Measure | Result |
|---|---:|
| Populated 2020 Census blocks inside the study rectangle | 2,147 |
| Usual residents in those blocks | 240,616 |
| Analyzed blocks / residents after road snapping | 2,123 / 237,656 |
| Excluded blocks / residents, snap distance above 500 m | 24 / 2,960 |
| Modeled ED destinations | 20 |
| Residents with a finite additional delay of at least 15 minutes | **0** |
| Residents with a finite additional delay of at least 10 minutes | 324 |
| Residents with a finite additional delay of at least 5 minutes | 1,201 |
| Maximum finite additional travel time | 14.776 minutes |
| Residents in newly unreachable blocks | **2,226** |
| Estimated adults with asthma in newly unreachable blocks | approximately **175** |
| Residents whose nearest modeled ED changes, with routes in both cases | 2,800 |
| Residents in blocks without a baseline model path | 9,277 |

The zero at 15 minutes is a result, not a missing value. Newly unreachable origins do not receive an invented finite delay. Baseline-unreachable blocks are a coverage limitation: inspected examples snap to public service-road islands separated by restricted/private roads. They do **not** establish that 9,277 people actually lacked access to care. Likewise, the 2,226 newly unreachable residents are a modeled scenario result, not an observed isolation count. Local roads, permission tags, snapping, the study boundary, and omitted alternatives can change this result.

The dashboard's **Accessibility** tab lets users adjust the additional-delay threshold from 1–30 minutes, inspect block-level comparisons, and display twelve saved route examples. Changing the threshold reclassifies paired routes; it does not rerun routing. The default 15-minute threshold is an analytical setting, not a clinical standard. The map hides countywide population, medical-demand, earthquake, and general hospital overlays while the tab is active, fits to the study area, then restores the prior county map view and layer settings when the user leaves the tab. Other dashboard tabs and their results remain mounted.

## Restrictions and mapping audit

The [CAL FIRE report](https://www.fire.ca.gov/incidents/2025/1/7/palisades-fire/updates/fb42ddab-8486-4dc5-be48-c6f1144a1647) contains more restrictions than this prototype applies. Unresolved restrictions, including freeway/ramp instructions, are not approximated by closing whole freeways.

| Selected report restriction | Applied mapping | Directed segments |
|---|---|---:|
| PCH between Entrada Drive and Malibu Canyon Road | Both directions on the named corridor and divided carriageways | 907 |
| Southbound Topanga Canyon at Mulholland Drive | Only the southbound departure edge at the shared intersection | 1 |
| Southbound Stunt Road at Mulholland | Only the southbound departure edge at the shared intersection | 1 |

Topanga Canyon Road in the report is reconciled to OSM's Topanga Canyon Boulevard naming. At Stunt Road, the source names Mulholland **Drive**, while the mapped intersecting road is Mulholland **Highway**. This is a disclosed mapping interpretation requiring operational confirmation.

The PCH corridor is traced between shared named-road intersections. Same-name carriageways within a **75 m road-matching tolerance**, clipped between the endpoints, are included to avoid leaving the opposite carriageway open. That tolerance is not a fire-exposure buffer. Complex interchanges and different geometries require a fresh mapping audit before expanding the prototype. Exact OSM way IDs, directed edge IDs, geometry, direction, and mapping notes are stored in the result. The two gate matches are:

- Topanga: OSM way `402534636`, directed edge `402534636:2:21569656>2572147426`.
- Stunt: OSM way `73329060`, directed edge `73329060:67:122877389>1818067803`.

## Data, joins, and calculations

**Roads.** [OpenStreetMap contributors, ODbL 1.0](https://www.openstreetmap.org/copyright), downloaded through the Overpass endpoint `https://maps.vk.com/osm/tools/overpass/api/interpreter`. The saved complete response contains the snapshot timestamp. Supported public driving ways become 593,168 nodes and 1,182,912 directed segments. One-way tags, reversed one-way tags, implicit motorway/roundabout direction, and parallel segments are preserved. Explicit private/no motor-vehicle access is excluded. Turn restrictions are not modeled.

Road query bounds are west `-118.96`, south `33.94`, east `-118.30`, north `34.29`. The study rectangle is west `-118.69`, south `34.00`, east `-118.48`, north `34.18`; block membership uses the Census internal point, not clipped block polygons. The larger road area provides room for detours but cannot guarantee every cross-boundary alternative is included.

The exact Overpass query used was:

```text
[out:json][timeout:80];
way["highway"]["area"!="yes"]["access"!~"^(no|private)$"]["motor_vehicle"!="no"]["highway"!~"^(footway|path|steps|cycleway|pedestrian|bridleway|corridor|construction|proposed|raceway|track)$"](33.94,-118.96,34.29,-118.30);
(._;>;);out body;
```

**Population.** [2020 Census California PL94-171 ZIP](https://www2.census.gov/programs-surveys/decennial/2020/data/01-Redistricting_File--PL_94-171/California/ca2020.pl.zip). Read LA County block records from `cageo2020.pl` (`SUMLEV=750`, state `06`, county `037`); use `POP100` and internal coordinates. Join adult population, the P3 total in `ca000022020.pl`, by `LOGRECNO`, not row order. The parser preserves leading-zero GEOIDs and rejects missing/impossible adult counts. [Official record layouts](https://www2.census.gov/programs-surveys/decennial/2020/technical-documentation/complete-tech-docs/summary-file/2020Census_PL94_171Redistricting_StatesTechDoc_English.pdf) describe these fields. Residents are people who usually lived there in 2020, not people present during the fire.

**Asthma.** [CDC PLACES `yjkw-uj5s`](https://data.cdc.gov/d/yjkw-uj5s), with [release metadata](https://data.cdc.gov/api/views/yjkw-uj5s.json). This is the **2025 release**, primarily using 2023 BRFSS, with 2023 tract geography. Join the tract GEOID prefix of each 2020 block to `tractfips`; all analyzed study blocks currently have a matched rate. Equal tract identifiers do not prove unchanged boundaries across vintages. Estimate block adults with current asthma as `2020 adults × casthma_crudeprev / 100`, assuming uniform tract prevalence. Preserve missing rates as null. No confidence intervals are propagated; point estimates are rounded for display. These are not observed patients, smoke exposures, diagnoses, or predicted ED visits.

**Hospitals.** Reuse `data/processed/la_county_hospitals_2025.geojson` from the [HCAI 2025 hospital utilization data](https://hcai.ca.gov/data/healthcare-utilization/hospital-utilization/). Include hospitals inside the road extent with Basic, Standby, or Comprehensive ED classification on **January 1, 2025**, and a road snap at most 500 m. Three hospitals in the extent have unreported January 1 ED classification and are excluded as unknown. There are twenty destinations. January 8 operating status, acceptance, capacity, and insurance participation are unverified. **This preserves the Palisades prototype's Basic/Standby/Comprehensive destination policy. P0.2 hospital capacity uses its separate conservative Basic/Comprehensive eligibility policy; these destination sets and resulting measures are not directly comparable.** See [hospital-data.md](hospital-data.md) and [hospital-capacity-model.md](hospital-capacity-model.md) for the existing policies.

**Routing.** Snap hospitals and block internal points to the nearest supported public local-road node in California Albers (`EPSG:3310`), excluding motorway/trunk-only nodes. Off-road connectors are not timed. Segment duration is haversine distance divided by OSM `maxspeed` where usable, otherwise a road-class default in `road_accessibility.py` and the result artifact: motorway 65 mph, trunk 55, primary 35, secondary 30, tertiary/residential/unclassified 25, service/living street 10, road 20; link classes have separate 20–30 mph defaults. These are speed assumptions, not observed traffic. Direction-specific/conditional speed rules, congestion, signals, turn restrictions, queues, evacuation, and ambulance travel are omitted.

Run reverse multi-source Dijkstra from the same hospital set on the same directed graph before and after excluding 909 directed segments. Additional travel time is `closure minutes − baseline minutes` when both routes exist. A route cannot become faster after removing edges. The result retains hospital changes, baseline-unreachable and newly unreachable statuses separately. Route examples are selected from the six most populous newly disconnected blocks and six largest finite detours; they are inspection examples, not a representative sample.

## Reproduce and serve

The tracked processed artifact is sufficient to serve the integrated dashboard; API requests never download sources or rerun routing. Raw inputs below are needed only to regenerate the artifact. Save them under ignored `data/raw/palisades/`:

| Local filename | Source |
|---|---|
| `roads.json` | Complete Overpass response to the query above |
| `ca2020.pl.zip` | Census ZIP linked above |
| `places_la.csv` | `https://data.cdc.gov/resource/yjkw-uj5s.csv?countyfips=06037&$limit=4000&$select=tractfips,totalpopulation,totalpop18plus,casthma_crudeprev,casthma_crude95ci` |
| `places_metadata.json` | PLACES metadata linked above |
| `calfire_20250108.html` | CAL FIRE report linked above |

The existing processed HCAI GeoJSON is also required (SHA-256 `29c6f4a583069ef1b88a0ee9589704b452035fb4d76aa5a2ca7d7373df41a236`). Use the backend environment with `backend/requirements.txt` dependencies installed:

```sh
cd backend
python -m app.palisades_ingestion
python -m unittest tests.test_road_accessibility tests.test_palisades_ingestion tests.test_accessibility_api -v
python -m uvicorn app.main:app --reload
```

The command writes `data/processed/palisades_accessibility.json` atomically, including raw-input SHA-256 hashes, coverage, route examples, source links and assumptions. Repeating a contemporary Overpass query later can change results; retain the saved response for an exact reproduction. SHA-256 for the road response used here: `f74729e01d2f303e56d820edd29f1e75d39637d065276000e0ba7151aefc0e5a`. Raw sources are ignored by Git; do not assume a fresh clone includes them.

Endpoint: `GET /api/simulations/accessibility/palisades-20250108`. Missing, invalid JSON, or unsupported-version artifacts return HTTP 503. In the frontend, run `npm ci`, `npx next typegen`, `npm run dev`; open the **Accessibility** dashboard tab. The existing Population, Hospitals, Earthquake, Demand, and Capacity tabs and their state remain available. Accessibility overlays are removed when leaving the tab, and the map restores its prior county center, zoom, and layer visibility.

## Verification on December 2, 2026 (local time)

- All 16 new routing, Census/PLACES parsing, summary, and API tests pass. The complete backend suite runs 40 tests: 37 pass; 3 existing tests error because the ignored HCAI workbook and ShakeMap XML sources are absent.
- The actual generated result is served successfully through FastAPI's test client. Summary reconciliation, unique block IDs, population conservation, nondecreasing travel times, example IDs and closure segment counts were checked. Existing health, population, hospital and earthquake-list GET endpoints still return 200.
- A separate review audited the real road matches: only the endpoint-adjacent PCH carriageway segments remain open; southbound gate reversals remain available. A discovered earthquake view-switch inconsistency was corrected by clearing its retained overlay when its panel unmounts.
- Frontend lint, route-type generation/type checking, and the production build pass. After permissions changed, the initial build retry retained the prior port error; preserving and removing the previous `.next/cache` resolved it. No dependency or build configuration changes were needed.
- The production server and actual FastAPI server were exercised with Chromium through `tests/playwright_accessibility.py`. Checks cover the threshold changing 15→5 minutes and 0→1,201 residents, selecting paired/detached routes, source disclosure, an Ojai earthquake run, switching views without stale earthquake overlays, mobile horizontal overflow, and recovery after a simulated HTTP 503. Desktop (1440 px) and mobile (390 px) screenshots were inspected; no uncaught page errors occurred. Map tiles loaded from the real OSM service.
- Backend checks used the available Python 3.11 geospatial environment. Installation of the repository's exact pinned backend environment was unavailable here and is not claimed verified.

To repeat browser checks, start both servers as described above and run from the repository root with Python and Playwright installed:

```sh
python tests/playwright_accessibility.py
```

The script prints the temporary directory containing desktop/mobile screenshots. `DEMO_URL` overrides the default frontend URL, `http://127.0.0.1:3000`.

## What this does and does not establish

The result identifies blocks and roads worth checking before a hospital or county team compares support options. It does **not** yet show that an added support site reduces delays, admissions, morbidity, or cost. An ED route also cannot establish access to a different service at a temporary support site. Such comparisons must define the service and recompute access to the proposed candidates.

Before operational use, verify the historical road graph and closures, routing/snap errors, ED availability and external destinations; compare predictions with measured journeys or response records. No January 21 fire boundary is used as January 8 exposure. Smoke, fire spread, arbitrary disaster generation, hospital demand, staffing and supply forecasts, and support-site optimization are outside this first prototype.
