# Development Status and Shared Project Memory

**Last updated:** 2026-12-04
**Repository snapshot for this handoff:** branch `feature/preparedness-workflow`; P0.7 workflow integration and actionable assessment results are implemented and uncommitted. Existing P0.6 UI work is the approved baseline and is preserved. No datasets were changed.
**Purpose:** Current shared handoff for developers and AI coding assistants. This is a snapshot, not a transcript or final team-approved roadmap.

## Project overview

The project is an experimental Los Angeles County healthcare-network analysis tool for geographic accessibility, network resilience, and infrastructure vulnerability alongside disaster exposure, expected medical demand, and estimated hospital capacity. Its updated P0.3 direction uses a precomputed OpenStreetMap driving network; it does not predict individual patient behavior or allocate patients.

Intended users are emergency planners, healthcare network planners, researchers, and hackathon reviewers. The project is being developed collaboratively for a hackathon. The stated submission deadline is **Friday, December 4, 2026, at noon Mountain Time**.

**Core research question:** How accessible and resilient is the healthcare network, and how do geographic exposure and infrastructure disruptions affect access to care?

## Current architecture

- **Frontend:** Next.js App Router, React, TypeScript, Leaflet, and React Leaflet. The seven-tab dashboard displays ACS tract population density, HCAI hospital points, earthquake exposure, medical demand, capacity scenarios, integrated network assessment, and the Palisades road-access counterfactual. OpenStreetMap raster tiles are loaded by the browser.
- **Backend:** Python 3.12 and FastAPI. Route modules serve generated files and summaries; CORS origins are configured by `FRONTEND_ORIGINS`.
- **Offline ingestion and precomputation:** Census/ACS, HCAI, CMS, and USGS processing runs as Python command-line modules. The web request path reads processed JSON/GeoJSON; it does not run these ingestion pipelines.
- **Geospatial processing:** GeoPandas/Shapely process tract and hospital geometry. Earthquake grids are reconstructed as cells and overlaid with tract geometry in California Albers (EPSG:3310). P0.3A adds offline OSMnx/NetworkX road routing and a Shapely STRtree node snap index; output geographic source layers remain WGS84 (EPSG:4326).
- **Artifacts:** The repository tracks normalized JSON and GeoJSON under `data/processed/`. Raw source data under `data/raw/` is ignored by Git.
- **Separation:** `data/raw/` holds ignored source snapshots and the future P0.3A OSM graph/cache. `backend/app/accessibility_ingestion.py` is the independent, suspended countywide tract-to-hospital pipeline; `backend/app/palisades_ingestion.py` and `backend/app/road_accessibility.py` preserve the separate block-level Palisades routing implementation. The runtime API serves the checked-in Palisades artifact without routing or downloading data. `backend/app/exposure_model.py` is the shared area-weighted exposure engine; `backend/app/medical_demand.py` calculates tract demand; `backend/app/hospital_capacity.py` calculates scenario capacity. CMS staffing remains an independent investigation output, not a capacity-model input.

### Existing API endpoints

| Method and path | Current behavior |
| --- | --- |
| `GET /api/health` | API process health response. |
| `GET /api/population/tracts` | Processed tract GeoJSON (`application/geo+json`). |
| `GET /api/population/summary` | Persisted population metadata and summary. |
| `GET /api/hospitals` | Processed HCAI hospital GeoJSON. |
| `GET /api/hospitals/summary` | Persisted hospital metadata and summary. |
| `GET /api/disasters/earthquakes` | Earthquake scenario registry. |
| `POST /api/simulations/exposure` | Request `{ "disaster_type": "earthquake", "event_id": "ci3144585" }`; returns an allow-listed, precomputed exposure artifact. Wildfire returns 501; unknown event IDs return 404; missing/corrupt artifacts return 503. |
| `POST /api/simulations/medical-demand` | Validated historical-reference or custom stress-test request; returns deterministic tract, severity, and arrival-bucket expected patient counts. No hospital allocation is applied. |
| `POST /api/simulations/hospital-capacity` | Deterministic HCAI-based baseline, ED-throughput, disruption, closure, surge, and displacement estimates; no patient allocation is applied. |
| `POST /api/simulations/network-assessment` | P0.5: composes one P0.1 demand scenario with P0.2 baseline, disrupted, and mitigated resource estimates; no patient allocation or queue is applied. |
| `GET /api/simulations/accessibility/palisades-20250108` | Versioned, precomputed block-level route comparison for three selected reported restrictions; reads `data/processed/palisades_accessibility.json`. |

There is no CMS staffing, patient-allocation, countywide accessibility-matrix, or strategy-comparison endpoint. The Palisades endpoint serves a distinct precomputed scenario and does not expose the P0.3A county matrix. Request models and route implementations are in `backend/app/api/routes/`.

## Development status

Statuses describe implementation state. Validation differentiates automated tests from interactive/manual verification. Eleven backend test modules contain **103 test methods** (8 population, 8 hospital, 8 earthquake exposure, 3 CMS, 23 medical demand, 15 hospital capacity, 9 P0.3A accessibility, 16 Palisades/API, 13 P0.5 network assessment).

| Phase or component | Status | Relevant implementation files | Validation status | Dependencies | Remaining work |
| --- | --- | --- | --- | --- | --- |
| Phase 1 — application foundation | COMPLETE | `backend/app/main.py`, `backend/app/api/`, `frontend/src/app/`, `frontend/src/components/dashboard.tsx` | Routes and application setup inspected. Existing automated tests cover backend data/model code, not full frontend-to-backend behavior. No live/manual UI validation repeated here. | Python and Node environments; local API/frontend configuration. | Confirm clean startup on team machines and perform end-to-end demo checks. |
| Phase 2A — Census population | COMPLETE | `backend/app/data_ingestion.py`, `data/processed/la_county_acs2024_population.geojson`, `frontend/src/components/county-map.tsx`, `frontend/src/components/population-summary.tsx` | Artifact has 2,498 tract features; docs record 9,808,667 population, three zero-land-area tracts, and join/conservation checks. Eight ingestion test methods exist. API/UI interaction not rerun. | ACS API and key to regenerate; TIGER ZIP; GeoJSON artifact to run app. | Reconcile Census tract estimates and improve visual clarity if prioritized. |
| Phase 2B — HCAI hospital layer | COMPLETE | `backend/app/hospital_ingestion.py`, `data/processed/la_county_hospitals_2025.geojson`, `frontend/src/components/hospital-summary.tsx`, map component | Artifact has 87 hospitals. Docs record duplicate consolidation and data-quality checks. Eight hospital-ingestion test methods exist. API/UI interaction not rerun. | Local HCAI workbook to regenerate; processed GeoJSON and metadata to run app. | Address missing fields and clearly distinguish utilization proxies from capacity. |
| Phase 3 — historical earthquake exposure | COMPLETE | `backend/app/earthquake_ingestion.py`, `backend/app/exposure_model.py`, `backend/app/api/routes/{disasters,simulations}.py`, `frontend/src/components/earthquake-simulation.tsx`, `data/processed/earthquake_*` | Three recorded scenarios and population conservation checks; eight exposure test methods exist. Docs report residuals below 2×10⁻⁹ people before serialization. Those checks are recorded in artifacts/docs and were not rerun here; interactive browser verification not repeated. | USGS catalog and ShakeMap source files plus population/hospital processed layers to regenerate; scenario/result artifacts at runtime. | Add model phases only after team agreement on contracts and assumptions. |
| CMS staffing ingestion and matching investigation | COMPLETE for ingestion; PARTIAL for usefulness to simulation | `backend/app/cms_hospital_staffing_ingestion.py`, four CMS artifacts under `data/processed/`, `backend/tests/test_cms_hospital_staffing_ingestion.py` | Committed output covers 87 HCAI records; metadata records 79 CCN matches, 8 unmatched, 31,140 DAC profiles, and uniqueness/deduplication checks. Three automated test methods exist. No staffing artifact is served or consumed by a model. | HCAI processed layer, CDPH crosswalk, CMS Hospital General Information, Facility Affiliation, DAC files. | Resolve or document unmatched cases; review size/retention; assess whether aggregate fields can inform future scenarios without treating affiliations as on-shift staff. |
| P0.1 — deterministic medical demand engine | COMPLETE | `backend/app/medical_demand.py`, `backend/app/api/routes/simulations.py`, `frontend/src/components/medical-demand.tsx`, `frontend/src/lib/medical-demand.ts`, `frontend/src/components/county-map.tsx` | 23 focused tests; the full 50-test backend suite and both API modes passed during P0.1 implementation. For the 2026-12-03 map interaction follow-up, frontend lint/typecheck/build pass; backend pytest could not be rerun because the local backend venv lacks pytest. Demand rendering was manually observed; popup/hospital overlap was checked by pane and event configuration, but no browser automation is configured. No clinical/historical calibration validation. | ACS population GeoJSON; optional precomputed earthquake exposure; explicit caller reference in historical mode. | Team review of contract and illustrative parameters; no verified historic countywide demand source is bundled. |
| Phase 4 — existing medical-demand model and assumptions | IMPLEMENTED; assumptions remain unvalidated | `backend/app/medical_demand.py`; `docs/medical-demand-model.md`. | P0.1 model is deterministic and tested; assumptions are explicitly labeled synthetic/unvalidated. | ACS/exposure outputs and caller-supplied reference metadata. | Maintain existing feature; no behavioral movement or allocation work is planned under the updated P0.3 direction. |
| P0.2 / Phase 5 — hospital capacity and disruption | IMPLEMENTED AND VALIDATED FOR MVP — deterministic model; future accessibility/vulnerability analysis may compare geography with capacity scenarios | `backend/app/hospital_capacity.py`, `backend/app/api/routes/simulations.py`, `frontend/src/components/hospital-capacity.tsx`, `docs/hospital-capacity-model.md` | 15 focused tests and full 65-test backend suite pass. Frontend lint, typecheck, build, API smoke checks, and developer-reported manual browser QA pass. Manual QA was performed by the developer on 2026-12-03 and was not independently executed by Codex. Modeling assumptions and limitations remain; team review is pending. | HCAI 2025 hospital artifacts; P0.1 arrival bucket conventions. CMS remains descriptive/investigation-only. | Review illustrative assumptions and known-value coverage with the team; keep existing capacity scenarios independent of the new accessibility preprocessing. |
| P0.5 — integrated healthcare network assessment | IMPLEMENTATION AND MANUAL NUMERICAL VERIFICATION COMPLETE; scientific assumptions remain experimental | `backend/app/network_assessment.py`, `backend/app/api/routes/simulations.py`, `backend/tests/test_network_assessment.py`, `frontend/src/components/network-assessment.tsx`, `docs/network-assessment-model.md` | 12 focused tests; full 102-test backend suite, pip check, frontend lint/typecheck/build, and `git diff --check` pass. The original scenario and manual Tests A and B were successfully verified in the browser. Full browser regression and clinical validation were not performed. | Existing P0.1 demand and P0.2 hospital artifacts/contracts. | Review illustrative ED fractions, LOS, severity/timing distributions and per-hospital additive intervention semantics; full browser regression and clinical validation remain separate work. |
| P0.6 — user experience, accessibility, and data storytelling | FRONTEND IMPLEMENTED; browser verification pending | `frontend/src/app/globals.css`, dashboard and seven feature components; `docs/dev-status.md` | Backend suite 102 passed; `pip check`, frontend lint/typecheck/build, and `git diff --check` pass. Direct API reproduction of the requested 1,000-patient scenario returned 400 first-bucket ED requirements, 950.5 / 321.5 / 427.1 slots and 0 / 78.5 / 0 shortfall. Browser verification was not run because the local Playwright package and servers are unavailable. | Existing API responses and processed artifacts only. | Manual browser review across all seven functions, keyboard behavior, smaller viewports, missing-data display, and map interactions remains outstanding. Shared Demand/Capacity configuration import is deferred; controls remain independently owned by Demand, Capacity, and Assessment. |
| P0.6.1 — layout and visual simplification | FRONTEND CHANGES IMPLEMENTED; validation not run in this task | `frontend/src/app/globals.css`, dashboard, map, Demand, Capacity, Assessment components; `docs/dev-status.md` | No lint, typecheck, build, tests, or browser checks were run for P0.6.1. | Existing UI components and API response fields only. | Manual browser review is needed for adaptive layouts, map reflow after show/hide, normal page scrolling, result navigation, and narrow comparison tables. |
| P0.6.2 — final UI consistency and CSS consolidation | IMPLEMENTED; automated validation passed; browser review pending | `frontend/src/app/globals.css`, `frontend/src/components/dashboard.tsx`, `frontend/src/components/county-map.tsx`, `docs/dev-status.md` | Frontend lint, typecheck, and production build pass; backend suite: 102 passed; `pip check` and `git diff --check` pass. Direct API replay preserved the 1,000-patient assessment results: 400 ED requirements; baseline/disrupted/mitigated slots 950.5 / 321.5 / 427.1; shortfall 0 / 78.5 / 0. Browser tools and Playwright/Selenium packages are unavailable. | Existing components, map layers, API response data, and CSS only. | Perform the manual QA checklist for all seven functions, desktop/mobile layouts, map visibility/reflow, state retention, keyboard focus, results, and responsive tables. |
| P0.3A — countywide road network ingestion and accessibility matrix | SUSPENDED — algorithm implemented; real OSM feasibility remains blocked | `backend/app/accessibility_ingestion.py`, `backend/tests/test_accessibility_ingestion.py`, `docs/road-network-accessibility.md` | Nine focused tests pass as part of the 90-test suite. No real county graph or matrix exists. | Renewed scope approval and successful OSM access; current buffer/snap assumptions remain unvalidated on a real graph. | No active countywide ingestion work; preserve independently from Palisades routing. Resume only with renewed approval. |
| Palisades reported-closure accessibility | INTEGRATED — precomputed scenario served in seventh dashboard tab | `backend/app/palisades_ingestion.py`, `backend/app/road_accessibility.py`, `backend/app/api/routes/accessibility.py`, `data/processed/palisades_accessibility.json`, `frontend/src/components/accessibility-simulation.tsx` | Sixteen focused tests pass. API returned HTTP 200 and served the included 1.63 MB artifact (2,123 analyzed blocks, 3 closures, 20 modeled EDs, 12 route examples). Frontend lint, typecheck, and production build pass. Browser checks not run because Playwright/browser are unavailable. | Tracked artifact; runtime needs no raw sources. Regeneration needs ignored Overpass/Census/PLACES/CAL FIRE inputs and processed HCAI layer. | Preserve historical-counterfactual and coverage disclosures; audit map interactions on a machine with browser tooling. Keep Palisades ED policy separate from P0.2. |
| P0.3B — accessibility and network vulnerability analysis | PLANNED | No implementation. | Not implemented or validated. | P0.3A real matrix; agreed accessibility thresholds and disruption scenarios. | Nearest/reachable hospital metrics, closure sensitivity, redundancy, bottlenecks, and infrastructure vulnerabilities; no individual behavior or patient allocation. |
| Phase 7 — network resilience comparisons | PLANNED | No implementation. | Not implemented or validated. | P0.3B metrics and agreed scenarios. | Compare network disruption scenarios and geographic access impacts; quantify uncertainty and incomplete coverage. |
| Additional wildfire support | PLANNED | No wildfire ingestion or exposure implementation. Exposure request currently explicitly returns 501 for wildfire. | Not implemented or validated. | Validated CAL FIRE perimeter data; shared spatial exposure engine; separate wildfire demand assumptions. | Obtain/validate historical perimeters and add as separate hazard pipeline. |
| Phase 8 — final demonstration and submission | PLANNED | `README.md`, dashboard, project docs. | Not complete. | Working MVP, decisions, stable artifacts and demo environment. | Integrate and check workflow; improve clarity; document limitations; prepare GitHub repository, submission memo, two-minute Loom, and live demo/technical Q&A. |

## Completed work

### Phase 1 — application foundation

The repository contains a Next.js/React/TypeScript dashboard and a FastAPI application with health, population, hospitals, disaster, and exposure route groups. Frontend and backend remain separate local processes. A basic health endpoint, CORS configuration, and local run instructions are present. This establishes the app foundation; it is not an end-to-end validated production deployment.

### Phase 2A — Census population ingestion and visualization

The pipeline requests 2024 ACS 5-Year B01003 population estimates for Los Angeles County tracts, joins them to the local 2024 California TIGER/Line tract archive, derives land area and density, and writes GeoJSON plus metadata. The processed layer has **2,498 tracts** and a documented total estimate of **9,808,667**. The map colors tracts by estimated people per square kilometer of land. Population is not a real-time count. Eight automated test methods are present in `test_data_ingestion.py`; documentation records successful join and quality checks, but tests were not run for this handoff.

### Phase 2B — HCAI hospitals

The HCAI Final 2025 Hospital Annual Utilization Database pipeline filters LA County open, operating general acute care hospitals and consolidates multi-period reporting. The processed layer has **87 unique facilities**. The source had 503 report records after dropping its blank footer, 110 LA County records, 90 GACH, 88 open/operating, and 87 after duplicate-period consolidation. It preserves blank/suppressed values as null and documents missingness. Hospital points and selected 2025 fields are shown on the map. ED visits, bed-days, occupancy proxies, and licensed bed counts are not real-time operational availability. Eight automated test methods are present in `test_hospital_ingestion.py`; no test run was performed for this handoff.

### Phase 3 — historical earthquake exposure

Three historical events are precomputed: Northridge (`ci3144585`), Chino Hills (`ci14383980`), and Ojai (`ci39645386`). The pipeline validates catalog and ShakeMap metadata, rebuilds midpoint-bounded grid cells from XML node samples, overlays cells and tracts in EPSG:3310, estimates population by MMI class under a uniform-within-tract assumption, interpolates hospital-location intensity, and serves stored results. It does **not** estimate injuries, damage, closures, capacity loss, or patient flow.

Recorded results use 2,498 tracts and a total population estimate of 9,808,667. ShakeMap county coverage is **100.0%** for Northridge, **93.1%** for Chino Hills, and **100.0%** for Ojai; Chino Hills leaves **5,971** estimated residents outside valid coverage and has nine partially covered tracts. All 87 hospital points are covered in each scenario. The docs and generated artifacts record a population-conservation check with residual below 2×10⁻⁹ people before serialization. These are model and artifact validation results recorded by the existing pipeline documentation, not a fresh run in this task. Eight automated test methods are present in `test_earthquake_exposure.py`.

### CMS hospital staffing integration (ingestion and matching investigation)

The recent merge added a reproducible offline CMS pipeline and four generated artifacts, plus CMS-specific tests. The primary summary is an investigation output only; it is not wired to the frontend, API, or simulation.

**Sources and periods.** The pipeline uses the HCAI 2025 hospital layer; the California ELMS–ASPEN–OSHPD licensed/certified facility crosswalk; CMS Hospital General Information (Care Compare); CMS Doctors & Clinicians `Facility_Affiliation.csv`; and the national DAC clinician download. The current code records CMS releases as November 12, 2026, with last-modified dates October 26 (Hospital General Information) and October 30 (DAC and Facility Affiliation). These are source-file release/modification dates, not a common staffing observation period. They do not establish when or whether clinicians were working at the hospital during an incident.

**Identifiers and matching.** HCAI `facility_id` is normalized to a nine-character ID, then joined to the CDPH crosswalk. The pipeline accepts a unique Medicare-certified General Acute Care Hospital (GACH) CCN and joins that CCN to hospital rows in Facility Affiliation. CCN/name/address candidates from CMS Hospital General Information are retained for investigation/validation; name/address heuristics do not assign the primary CCN. The resulting coverage is **79 of 87 matched (90.8%)**, no ambiguous matches, and **8 unmatched**. The unresolved list is in `la_county_hospital_matching_investigation.json`; current issue classes are licensed-only/no Medicare CCN. The earlier name/address approach recorded 64 matched, 4 ambiguous, and 19 unmatched, so crosswalk matching resolved 15 from the previously unresolved set.

**Available fields and meaning.** The primary file contains HCAI identity/location and selected HCAI utilization (`total_licensed_beds`, year-end ED level), CMS match status/CCN and evidence, affiliated NPI count, number with DAC profiles, clinician-category counts (MD/DO, NP, PA, other, unclassified), and physician primary-specialty summaries. The optional per-clinician export contains NPI, provider name, gender, credential, medical school, graduation year, primary/secondary specialty, and telehealth fields. These are affiliation/profile attributes, not shift rosters, FTE, hours, headcount physically present, or bed-staffing ratios. Affiliation is many-to-many; the same clinician may be affiliated with multiple hospitals. Counts are unique by NPI within each hospital, not unique people across hospital totals.

**Deduplication and missingness.** Facility Affiliation records are deduplicated by NPI per CCN/hospital; DAC rows are reduced to one most-complete profile per NPI per hospital. Metadata records 40 duplicate affiliation rows removed and 78,710 duplicate DAC rows collapsed. There were **31,151** affiliated NPI assignments across matched hospitals; **31,140** had DAC profiles and **11** did not. Seven matched CCNs had no NPI affiliation rows; they remain matched hospitals but have zero observed affiliation rows. Eight unmatched hospitals have no CCN-linked affiliation counts and specialty lists are null rather than evidence of zero staff. Optional clinician detail exists for 72 hospitals with profiles. Some profile attributes are blank; consumers must retain null/missing status rather than infer no capability.

### P0.2 — hospital capacity model (implemented 2026-12-03)

**Status.** Implemented the dedicated capacity module, validated API contract, dashboard controls and results, focused tests, metadata fix/regeneration, and documentation. Initial task state was `main` at `5a22cf2`; the prior P0.2 audit documentation was preserved and updated. No dependencies were added, and no commit or push was made.

**Verified HCAI source and field contract.** Source is `hosp25_util_data_final.xlsx`, Final 2025 Hospital Annual Utilization Database, extracted 2026-10-01; 2025 calendar year or reported operating period. The pipeline filters open, operating LA County GACHs and consolidates verified non-overlapping periods; the one duplicate facility uses summed period totals and latest-period snapshots. `TOT_LIC_BEDS`, `GAC_SUBTOT_LIC_BEDS`, `MED_SURG_LIC_BEDS`, `IC_LIC_BEDS`, `BURN_LIC_BEDS` become respectively `total_licensed_beds`, `general_acute_care_licensed_beds`, `medical_surgical_licensed_beds`, `intensive_care_licensed_beds`, `burn_care_licensed_beds` (year-end beds). These are licensed, not staffed or open beds. HCAI's reporting instructions define GAC subtotal line 15 as the sum of GAC designation lines 1–9, including ICU on line 4; the 2025 workbook says the form had no changes. The model therefore splits non-ICU GAC from ICU and does not add overlapping categories.

Period totals in bed-days are `TOT_LIC_BED_DAYS` → `total_licensed_bed_days`, `GAC_SUBTOT_LIC_BED_DAYS` → `general_acute_care_licensed_bed_days`, and `IC_LIC_BED_DAYS` → `intensive_care_licensed_bed_days`. Census-day numerators are `GAC_SUBTOT_CEN_DAYS` → `general_acute_care_census_days` and `IC_CEN_DAYS` → `intensive_care_census_days`. There are no medical/surgical or burn bed-day/census-day series. HCAI also reports `ER_TRAFFIC_TOT` → `annual_emergency_department_visits`, the five `EMS_VISITS_{NON_URGENT,URGENT,MODERATE,SEVERE,CRITICAL}_TOT` categories in `emergency_visits_by_severity`, `EMER_MED_TREAT_STATIONS_ON_1231` → `emergency_treatment_stations_dec_31` (year-end station snapshot), and `ADMITTED_FROM_EMER_DEPT_TOT` → `admissions_from_emergency_department`. Visits, EMS categories, and admissions are period totals; EMS severity counts are not a partition of all ED visits. `LIC_ED_LEV_BEGIN`/`LIC_ED_LEV_END` become January 1/year-end ED levels; year-end classifications are Basic 64, Standby 2, Comprehensive 2, blank 19. Blank means ED receiving is unverified, not absent.

**Verified aggregate values from the current 87-feature GeoJSON.** Reported sums (partial when values are null): total licensed beds 23,196 (86 hospitals); GAC beds 20,745 (85); medical/surgical beds 13,453 (87); ICU beds 2,037 (87); burn beds 40 (87). Total licensed bed-days 8,480,708 (86); GAC bed-days 7,574,508 (85); ICU bed-days 745,485 (87); GAC census days 4,564,481 (84); ICU census days 477,718 (82). ED visits 3,622,923 (67); ED admissions 500,284 (68). These are source-period totals, not current capacity or demand forecasts. Medical/surgical, ICU, and burn bed counts and ICU bed-days have no nulls; beds may legitimately be reported as zero.

The implemented occupancy proxies are `gac_historical_occupancy_proxy = general_acute_care_census_days / general_acute_care_licensed_bed_days` and `icu_historical_occupancy_proxy = intensive_care_census_days / intensive_care_licensed_bed_days`; zero bed-day denominator returns null. Period average daily census is census days / `reported_operating_days`; the existing GAC “unoccupied beds” proxy is (GAC bed-days − GAC census days) / operating days. Existing metadata reports unweighted mean occupancy 58.21% GAC (84 valid) and 67.51% ICU (80 valid), mean GAC average daily census 148.87, and mean GAC unoccupied-bed proxy 98.17. The audit-derived mean ICU daily census is 15.96. Corresponding weighted ratios of summed census days / summed bed-days are 60.26% GAC and 64.08% ICU. Neither is real-time or staffed occupancy. Two GAC and nine ICU ratios exceed 100%; two ICU bed-day denominators are zero; two GAC unoccupied-bed proxies are negative. Missing values: total beds 1, GAC beds 2, total bed-days 1, GAC bed-days 2, GAC census 3, ICU census 5, ED visits 20, ED stations 16, ED admissions 19; medical/surgical, ICU, burn bed counts and ICU bed-days have no nulls. Null is unknown, not zero. There are no negative source utilization inputs in the current flags.

**ED treatment stations reconciliation.** `EMER_MED_TREAT_STATIONS_ON_1231` is present for 71/87 hospitals, totaling 2,188 reported stations; 3 are explicit zero and 16 are null. It is copied from the latest reporting-period snapshot. Fixed `IMPORTANT_MISSING_FIELDS` to use `emergency_treatment_stations_dec_31` and regenerated metadata through the existing pipeline. Metadata now reports 16 missing and 2,188 stations. The GeoJSON SHA-256 remained unchanged.

**Three representative source records.** PIH Health Downey (`106190243`) reports GAC 199 beds, ICU 8, GAC occupancy 49.69%, ICU occupancy 159.14%, 29 ED stations, 58,153 ED visits and 5,226 ED admissions; its ICU ratio is flagged. Los Angeles Community Hospital at Bellflower (`106190066`) has 32 total licensed beds, null GAC beds/utilization and ED visits, 0 medical/surgical/ICU/burn beds and 0 ED stations, with no reported year-end ED level; this mix must not be imputed into a general availability score. Kindred Hospital Paramount (`106190599`) has 183 GAC beds, 153 medical/surgical, 7 ICU, GAC/ICU occupancy proxies 55.13%/76.87%, but null ED visits, stations, admissions, and year-end ED classification. A reported 0 station count is distinct from a missing value.

**Verified CMS staffing findings.** `la_county_hospital_staffing.json` covers all 87 HCAI facilities: 79/87 (90.8%) matched by unique GACH CCN from the ELMS–ASPEN–OSHPD crosswalk; 8 unmatched. Of the matched, 72 have at least one Facility Affiliation NPI and 7 have none. There are 31,151 deduplicated per-hospital NPI affiliation assignments; 31,140 join to DAC profile rows and 11 do not. Per-hospital category aggregates sum to 26,751 MD/DO, 1,921 NP, 1,184 PA, 1,284 other clinician, and 0 unclassified assignments; counts can include the same person at multiple hospitals. Categories are based on DAC credential/primary specialty. CMS file releases are dated 2026-11-12 (modified 2026-10-26/30), but this is not a common work-observation period. These are affiliation/profile counts, not active headcount, work hours, FTE, shift availability, staff-to-bed ratios, or staffed beds. Unmatched/zero-affiliation records are not evidence of no clinicians. Do not convert affiliations to staffed-bed capacity.

**Verified P0.1 demand contract.** `POST /api/simulations/medical-demand` returns schema version `1.0`, expected fractional counts, and one `demand_by_tract` row per ACS `GEOID`. Severity order is `ed_only`, `acute_inpatient`, `critical_inpatient`; they are mutually exclusive patient categories, but each patient can consume ED resources and inpatient patients also consume an inpatient resource. Default horizon is 48 hours with buckets `0_6_hours` (0–6h, 0.40), `6_12_hours` (6–12h, 0.25), `12_24_hours` (12–24h, 0.20), `24_48_hours` (24–48h, 0.15); callers can provide contiguous alternate buckets and a matching horizon. Each tract includes `GEOID`, `population_estimate`, exposure status/coverage fields, `demand_total`, arrays `demand_by_severity`, `demand_by_arrival_bucket`, and severity-major `demand_by_severity_and_arrival`; explicit order arrays define interpretation. Top-level response includes `total_estimated_medical_demand`, totals by severity/time/joint category, coverage, parameters, warnings, and conservation. Demand is not hospital-assigned.

**Implemented deterministic MVP.** Non-ICU GAC beds are derived as GAC minus ICU; baseline occupied beds are licensed snapshot beds × valid historical occupancy ratio. Non-ICU occupancy is derived by subtracting estimated ICU occupancy from estimated GAC occupancy. Missing inputs, zero denominators, ratios above 100%, and non-ICU occupied estimates outside derived licensed capacity produce unknown availability with quality flags. Explicit zero beds with zero bed-days and census-days remain known zero. The annual snapshot × historical ratio remains an estimated baseline, not live capacity.

ED receiving eligibility defaults to Basic and Comprehensive; Standby and unreported levels are unverified and excluded. Configurable throughput uses stations, open hours, and 4-hour treatment duration; historical baseline visits/day use `annual_emergency_department_visits / reported_operating_days`. Acute/critical LOS defaults are 72/120 hours, with the P0.1 default 48-hour horizon and arrival buckets. All defaults are illustrative. Network interventions are inherited; explicitly supplied per-hospital fields replace network values; closures combine by OR; reductions precede surge; closure sets effective capacity to zero and ignores surge. Displacement is reported separately from new demand. The model does not use CMS staffing or MMI-derived damage.

**P0.3 capacity handoff.** `POST /api/simulations/hospital-capacity` remains an existing independent scenario contract. P0.3A does not change it or combine it with demand. P0.3B may compare accessibility with capacity/disruption scenarios after the real OSM matrix is available and analysis definitions are agreed. No behavioral patient movement or allocation is planned in this direction update.

**Manual browser QA (developer-reported, 2026-12-03).** The developer manually confirmed the following dashboard scenario results; Codex did not independently execute these browser checks:

- Baseline: 87 hospitals, 66 ED-eligible hospitals, 6,605.6 estimated available non-ICU beds, 765.2 estimated available ICU beds, and zero estimated displacement.
- Network-wide 20% disruption: effective non-ICU capacity 14,966.4, effective ICU capacity 1,629.6, and estimated displacement 173.5.
- Individual closure: expected results confirmed for Adventist Health Glendale (`106190323`).
- Surge at Adventist Health Glendale: adding 20 non-ICU beds, 5 ICU beds, and 10 ED stations produced expected increases, including 101.4 additional daily ED service slots.
- Closure with surge: network-level results confirmed closure precedence, with 18,335 effective non-ICU beds, 1,995 effective ICU beds, 65 ED-eligible hospitals, and 208.8 potentially displaced baseline patients.

P0.2 is implemented and validated for MVP purposes. Its defaults and policies remain configurable assumptions, not clinically validated parameters; teams should review known-value coverage, theoretical ED throughput, displacement, and intervention behavior before interpreting capacity scenarios in future network-vulnerability analysis.

### Post-P0.2 UI merge review (2026-12-03)

**Repository state reviewed.** `main` is clean at `6bb4a2a` (merge PR #2, `origin/main`); its first parent is the completed P0.2 commit `feec59e`. The UI branch contains six commits, all dated 2026-12-03:

| Commit | Purpose |
| --- | --- |
| `3f293e8` | Replace stacked dashboard side cards with tabs for Population, Hospitals, Earthquake, Demand, and Capacity. |
| `1e38d3e` | Set a fixed desktop workspace/map height and let the side panel scroll independently. |
| `543611c` | Combine map layer controls in a dropdown and add a reset-view control. |
| `ce4c44e` | Stack map legends, make them collapsible, and allow the MMI legend to be dragged. |
| `35dff95` | Keep side-panel tabs fixed while the selected panel content scrolls. |
| `f50159b` | Tighten earthquake panel and side-card spacing. |

The merge changes only `frontend/src/app/globals.css`, `frontend/src/components/county-map.tsx`, and `frontend/src/components/dashboard.tsx`. No frontend components were added or removed. `dashboard.tsx` now owns the active side-tab selection; all five existing panel components stay mounted and inactive panels are hidden, preserving their local input/result state across tab switches. The dashboard still owns earthquake exposure and medical-demand result state and passes those results to the map. Capacity remains a panel with its own component state. On desktop the map and sidebar share a 720px workspace; tabs remain fixed while the selected panel scrolls. At widths up to 900px the layout becomes one column and the sidebar content is no longer height constrained.

The map keeps population tracts, HCAI hospital points, earthquake impact polygons/epicenter, and medical-demand tract polygons in their existing Leaflet panes. Their existing fetches and rendering remain in place. Layer toggles moved into one dropdown; reset view and collapsible legend controls were added, and the earthquake MMI legend can be repositioned. The dashboard's existing earthquake, demand, and capacity controls/results remain accessible in their respective tabs. Population, earthquake exposure, medical demand, and hospital/capacity functionality is preserved in the inspected implementation; UI behavior was validated by build/static checks, not interactive browser testing in this review.

The December 3 UI merge established the existing five tabs and shared map controls. The Palisades integration adds Accessibility as a sixth tab while retaining the five panels and their mounted state. Its overlays replace countywide overlays only while active; it fits the study bounds and restores the previous county map view and layer visibility on exit. The P0.3A matrix builder and Palisades routing engine remain separate implementations.

- P0.3A remains offline and separate from the Palisades API; countywide ingestion is suspended.
- If a future map view is approved, pass selected accessibility results to `CountyMap`, choose a Leaflet pane deliberately, and connect its layer toggle/legend to the merged UI controls without changing existing layers.

**Potential integration and UX risks.** The existing five tabs each keep their panel mounted, so their data-fetching effects can run while panels are hidden. On narrow layouts the page retains natural page flow, while desktop panel height is bounded and scrolls independently. The review did not include browser/accessibility interaction checks for keyboard behavior, map reset/legend dragging at all viewport sizes, or repeated tab-switch persistence. These are unverified UX cases, not demonstrated functional regressions. No data or service-contract regression was found in the reviewed UI diff.

**Validation run against `6bb4a2a`.** Backend command `backend/.venv/Scripts/python.exe -m unittest discover -s tests -v`: **65 tests passed**. From `frontend/`, `npm run lint`, `npm run typecheck`, and `npm run build`: all passed; production build statically generated `/` and `/_not-found`. These checks do not substitute for interactive browser QA.

**Recorded counts and interpretation.** Metadata counts 16,214 distinct physician NPIs across the region and 26,751 hospital-level physician affiliations. This difference is expected from cross-hospital affiliations. Counts and specialty summaries are snapshot affiliation indicators and may be investigated as potential historical covariates only after review; they are not estimates of disaster-time staff or operational capacity. HCAI historical utilization and licensed beds may inform future baseline hypotheses only with explicit assumptions and additional validation.

### P0.1 — medical demand model

Added `backend/app/medical_demand.py`, a validated request/response contract, `POST /api/simulations/medical-demand`, a dashboard panel, and a toggleable tract demand layer. It reuses existing ACS `GEOID` and `population_estimate` fields and earthquake `population_exposure.tract_results` (`population_by_intensity`, `population_outside_shakemap_coverage`, and `coverage_fraction`) without duplicating geospatial intersections.

Custom stress tests accept additional patients already seeking care, with population-weighted allocation (no event required) or experimental exposure-weighted allocation. Historical-reference mode requires caller-provided reference value and metadata. No project-verified countywide demand reference was found; unverified inputs are marked assumption-based. Optional target/reference weighted exposure scaling is flagged as an unvalidated assumption. Missing ShakeMap population remains unknown and is reported; the engine does not assign it zero risk or estimate demand there. Positive demand with zero observed weighted risk returns a validation error rather than falling back to uniform distribution.

Default severity and 48-hour arrival profiles are configurable and explicitly labeled synthetic/illustrative. Care-seeking reduction is applied only when the reference counts people needing care; custom inputs and references already counting care-seeking patients do not receive a second reduction. All output counts remain fractional expectations. Demand does not use hospital capacity or allocate patients.

Twenty-three focused backend tests cover both geographic strategies, demand conservation, severity/time combinations, zero demand and risk, invalid values/proportions, incomplete coverage, absent datasets, historical scaling, care-seeking semantics, and deterministic repeatability. The full backend suite passed all 50 tests. Frontend lint, typecheck, and production build passed. Live API smoke requests for custom and historical-reference modes returned 200 with 2,498 tract rows and conserved demand. The historical Chino Hills smoke case reported incomplete exposure coverage and an assumption-based reference. No manual browser QA or clinical validation was performed.

## Remaining development roadmap (provisional)

The following phases express the requested planning scope. They are **proposed**, not team-approved priorities, formulas, module contracts, or medical assumptions.

### Phase 4 — remaining human behavior and medical demand research

P0.1 now provides deterministic geographic demand allocation, configurable mutually exclusive severity categories, arrival buckets, and an optional care-seeking fraction when the reference counts people needing care. The default proportions and earthquake intensity weights remain illustrative, unvalidated assumptions.

- Validate the current categories, time horizon, arrival profile, and care-seeking behavior with domain evidence and team review.
- Consider uncertainty and sensitivity analysis and severity-specific arrival distributions.
- Keep future refinements backward-compatible or explicitly version the API contract.

### Phase 5 — hospital capacity and disruption

P0.2's deterministic capacity MVP is implemented and validated for MVP purposes. It estimates baseline inpatient availability from HCAI licensed-bed snapshots and historical utilization, keeps non-ICU GAC and ICU resources disjoint, estimates ED throughput and demand, and supports configurable reductions, closures, and surge. CMS affiliations remain descriptive and are not converted into staffed beds or throughput. The developer reported successful manual browser QA on 2026-12-03; scenario results are recorded in the P0.2 section above and were not independently executed by Codex. See [`hospital-capacity-model.md`](hospital-capacity-model.md) for formulas and limitations. The new P0.3A stage is independent preprocessing, not allocation.

### P0.3A — road network ingestion and accessibility matrix (suspended)

`backend/app/accessibility_ingestion.py` contains the offline countywide pipeline and has nine focused tests, all passing within the 90-test backend suite. OSMnx 2.2.0 and NetworkX 3.7 remain pinned; the existing geospatial stack was not upgraded.

The small urban Overpass request failed in the sandbox with `WinError 10013` (outbound socket denied). No successful OSMnx response, raw graph, full county network, or real matrix artifact exists. Full county ingestion is suspended by the current integration decision. The planned 10 km buffer and 2 km snap distance remain unvalidated against real graph coverage. See [`road-network-accessibility.md`](road-network-accessibility.md).

### Palisades reported-closure accessibility (integrated)

The independent `backend/app/road_accessibility.py` implementation builds a directed public-road graph from a complete Overpass JSON response, applies three documented closure mappings, and compares reverse multi-source Dijkstra routes. It uses Census 2020 block usual-residence counts and internal points; PLACES asthma prevalence is applied as a tract-level estimate. The tracked schema-v1 artifact contains 2,123 analyzed origins, 20 destinations, three closure geometries, twelve route examples, and source, assumption, and coverage metadata. The runtime API reads this artifact; raw data and routing are not needed at runtime.

The preserved destination policy includes Basic, Standby, and Comprehensive ED classifications. P0.2 capacity keeps its separate Basic-and-Comprehensive policy, so results are not directly comparable. Among analyzed origins, 2,226 residents are newly unreachable in the modeled restriction scenario; 9,277 residents are baseline-unreachable because of model connectivity limitations. Another 2,960 residents in 24 blocks are excluded for snaps beyond 500 m. At the default 15-minute threshold, no paired-route residents meet the threshold; finite delays max at 14.776 minutes. Estimated adults with asthma are modeled population estimates, not diagnoses, smoke exposures, or ED demand. These modeled results do not establish real-world loss of care.

**Developer-performed manual browser QA (reported 2026-12-03; separate from automated validation):** The developer verified population and hospital visualization; the Northridge earthquake simulation and population conservation; the 5,000-patient medical-demand scenario; hospital-capacity baseline; Palisades map layers, road restrictions, and paired routes; changing the delay threshold from 15 to 5 minutes; and route selection. At the 5-minute threshold, the UI reported 1,201 residents with at least five minutes of additional modeled travel and 96 estimated adults with asthma in those delayed blocks. The developer also verified 2,226 newly unreachable residents, approximately 175 estimated adults with asthma in newly unreachable blocks, 9,277 baseline-unreachable residents, 2,800 residents whose nearest modeled ED changes, 237,656 analyzed residents, and 2,960 snap-excluded residents. Tab switching and map view changes were checked, with no apparent runtime errors. These are developer-reported UI checks, not independently repeated here; they do not validate real-world travel times or healthcare access outcomes. Playwright was not reported as run.

### P0.3B — accessibility and network vulnerability analysis (planned)

- Validate the real matrix, population and hospital coverage, disconnected/island routing, speeds, and snapping.
- Define accessibility measures and infrastructure/hospital closure scenarios, with unknown coverage kept separate from unreachable routes.
- Analyze nearest/reachable facility access, redundancy, bottlenecks, and scenario sensitivity without predicting individual patient choices or assigning patients.

### Phase 7 — network resilience comparisons

- Compare agreed road and hospital disruption scenarios using P0.3B access and redundancy measures.
- Perform sensitivity analysis and identify network bottlenecks while retaining unknown coverage separately.

### Additional disaster support

Obtain and validate CAL FIRE historical wildfire perimeters, use the shared spatial exposure engine, and keep wildfire-specific demand assumptions separate from earthquake assumptions.

### Phase 8 — final demonstration and submission

Integrate and validate the complete workflow, improve dashboard clarity, document assumptions/limitations, prepare the GitHub repository and submission memo, record a two-minute Loom, and prepare for a possible live demo and technical Q&A.

## Module contracts and integration

### Existing input/output shapes

| Component | Existing input | Existing output |
| --- | --- | --- |
| Population ingestion | Local TIGER/Line ZIP plus Census ACS API response (2024 ACS 5-Year B01003) | `FeatureCollection` of 2,498 tract polygons with `GEOID`, `NAME`, `NAMELSAD`, `population_estimate`, `land_area_sq_km`, `population_density_per_sq_km`; metadata JSON. |
| HCAI ingestion | Local HCAI workbook | Hospital point `FeatureCollection`; properties include facility ID/name/location, licensed beds, ED/trauma classifications, period utilization, quality flags; metadata JSON. |
| Shared exposure engine | Projected tract polygons, impact-cell polygons, integer class indices | Per-tract area-weighted population by class, outside coverage, excluded geometry details, and conservation values. |
| Earthquake precompute | Catalog, per-event ShakeMap grid and supporting files, processed population and hospital GeoJSON | Scenario registry plus per-event JSON containing event/configuration, aggregate and tract population exposure, hospital exposure, coverage, warnings, and county-clipped impact-zone GeoJSON. |
| Exposure API request | `{disaster_type: "earthquake" | "wildfire", event_id: string}` | Precomputed earthquake result for supported event; current wildfire behavior is 501. |
| Medical-demand API request | `MedicalDemandRequest`: mode, distribution, scenario/reference value, optional event(s), experimental weights, severity and arrival proportions; see `docs/medical-demand-model.md`. | Deterministic JSON totals and tract rows keyed by ACS `GEOID`, including severity, arrival and joint distributions, coverage, parameters, historical metadata, warnings and conservation totals. |
| CMS staffing investigation | HCAI hospitals, crosswalk, CMS hospital directory, Facility Affiliation, DAC | Per-hospital match/affiliation summary, metadata/audit, optional per-NPI detail. No runtime integration. |

### Existing P0.1 medical-demand contract and remaining contracts

The initial medical-demand request and response contract is implemented and documented in [`medical-demand-model.md`](medical-demand-model.md). Its synthetic parameters are provisional and may change only through an agreed contract update. Do not finalize or implement the remaining contracts below without team agreement:

- **Disaster exposure:** hazard-specific event/time/geometry, exposure measure, spatial unit, uncertainty and coverage/missing-data representation.
- **Hospital capacity:** facility identity, resource classes, baseline and time-varying availability, disruption/uncertainty, missingness, and distinction among licensed/staffed/operational beds.
- **Road network/accessibility:** source snapshot date, speed imputation policy, boundary buffer, snap-distance threshold, island coverage, route direction, missing-speed and disconnected-route representation; see [`road-network-accessibility.md`](road-network-accessibility.md).
- **Network vulnerability comparison:** road/hospital disruption semantics, accessibility thresholds, coverage/unknown handling, output metrics, and comparable denominators.

## Data inventory and reproducibility

[`data/DATASETS.md`](../data/DATASETS.md) is the authoritative inventory of datasets and artifacts. This section records only application/reproducibility implications.

### Files and dependencies

- **Required to run current app:** processed population GeoJSON and metadata; HCAI hospital GeoJSON and metadata; earthquake scenario registry and supported event artifacts for scenario selection/results. All are Git-tracked. The CMS artifacts are not required by any current endpoint or frontend feature.
- **Required to regenerate population:** ignored `data/raw/tl_2024_06_tract.zip`; external Census API access and a Census key (`CENSUS_API_KEY` in process environment or private `backend/.env`).
- **Required to regenerate HCAI:** ignored `data/raw/hosp25_util_data_final.xlsx`.
- **Required to regenerate earthquakes:** ignored `data/raw/usgs_earthquake_catalog.csv`, `data/raw/shakemaps/<event>/` inputs, and processed population/hospital layers.
- **Required to regenerate CMS:** ignored CDPH crosswalk and CMS Hospital General Information, Facility Affiliation, and DAC files under `data/raw/`, plus processed HCAI hospital layer.
- **External browser dependency:** OpenStreetMap tile requests require internet. The Census API is used only for manual population regeneration, not by runtime API/frontend calls.
- **Environment:** backend reads `CENSUS_API_KEY` and `FRONTEND_ORIGINS`; frontend reads `NEXT_PUBLIC_API_URL`. `frontend/.env.example` documents the latter. Private `.env` files and local environments are ignored.
- **Git policy observed:** all 14 current `data/processed/` files are tracked; no `data/raw/` files are Git-tracked. `.gitignore` excludes `data/raw/`, environments, secrets, Python caches, Node dependencies, and build outputs. Do not add private raw data or credentials.

### Processed artifact inventory and size review

File sizes were measured from the current checkout (decimal bytes and binary MiB shown approximately). The 14 tracked processed files total **99,255,797 bytes (94.66 MiB)**.

| Artifact | Size | Runtime role |
| --- | ---: | --- |
| `la_county_acs2024_population.geojson` | 8,467,341 B | Required for population map and earthquake precompute; served at runtime. |
| `la_county_acs2024_population_metadata.json` | 2,150 B | Required for population summary endpoint. |
| `la_county_hospitals_2025.geojson` | 157,001 B | Required for hospital map and earthquake precompute; served at runtime. |
| `la_county_hospitals_2025_metadata.json` | 8,035 B | Required for hospital summary endpoint. |
| `earthquake_scenarios.json` | 3,296 B | Required for earthquake list and exposure request validation. |
| `earthquake_exposure/ci14383980.json` | 677,980 B | Required to return Chino Hills result. |
| `earthquake_exposure/ci3144585.json` | 716,034 B | Required to return Northridge result. |
| `earthquake_exposure/ci39645386.json` | 650,730 B | Required to return Ojai result. |
| `la_county_hospital_staffing.json` | 938,400 B | Optional investigation summary; no current runtime consumer. |
| `la_county_hospital_staffing_metadata.json` | 25,786 B | Optional pipeline audit/coverage metadata. |
| `la_county_hospital_matching_investigation.json` | 167,618 B | Optional matching audit for all 87 hospitals. |
| `la_county_hospital_staffing_clinicians_optional.json` | 14,869,925 B | Optional detail for 31,140 clinicians across 72 hospitals; includes NPIs and profile attributes. |
| `la_county_hospitals_50hospitaldata_overlap.json` | 20,900,860 B | Optional exploratory overlap with the separate workbook; not used by runtime. |
| `la_county_hospitals_dac_clinicians_by_hospital.json` | 51,670,641 B | Legacy/deprecated practice-name heuristic export with 41,960 clinician records; not used by runtime. |

The CMS merge `5bf8e42` added **2,237,765 lines** in its nine changed files according to Git’s diff statistics. Of the checked-in JSON, the current optional clinician export is 423,507 physical lines and the deprecated legacy export is 1,518,280 lines. The legacy JSON is **51.7 MB decimal (49.28 MiB)**, just below GitHub's 50 MiB warning threshold and below its 100 MiB hard per-file limit. Repository growth and clone/history cost can become a concern if repeated snapshots are committed. The current staffing summary is much smaller and retains useful aggregate counts without individual details. See [GitHub's large-file limits](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github).

The optional export contains per-clinician identifying/profile fields, and the legacy output contains even more source columns, including NPI, names, affiliation, and practice information. Although sourced from public CMS files, individual-level detail is not needed by any current application endpoint. Review retention, minimization, compact/columnar or aggregate formats, and reproducible generation with the team. **Do not delete, compact, restructure, or remove artifacts as part of this handoff.**

## Model assumptions and limitations

### Verified implementation or source facts

- ACS is the 2020–2024 five-year estimate vintage; hospital input is HCAI’s Final 2025 utilization release; earthquake inputs are selected historical USGS catalog/ShakeMap products.
- Current Earthquake results classify ShakeMap MMI into six display/model bins and report ShakeMap coverage explicitly.
- HCAI reports licensed beds and annual utilization fields; CMS provides CCN-linked clinician affiliations and DAC profile attributes. Neither source gives this project real-time hospital availability.
- Missing inputs are generally preserved as null or reported as outside coverage rather than filled with zero; consult pipeline-specific docs for exceptions and counts.

### Explicit modeling assumptions

- **Uniform residential population distribution within Census tracts** for area-weighted exposure.
- Historical disaster scenarios are applied to newer population and hospital datasets. Results are retrospective exposure overlays, not reconstructions of contemporaneous population or hospital conditions.
- ShakeMap grid point values are assigned to reconstructed midpoint-bounded cells; these cells are model geometry, not supplied filled intensity zones.
- MMI bins are not injury, damage, or capacity thresholds.
- Demand severity shares (80/17/3), arrival shares (40/25/20/15), and default exposure weights (0/1/2/5/15/40) are synthetic/illustrative assumptions, not clinically validated probabilities or empirical demand coefficients.
- Default MMI risk weights are mapped approximately onto the repository's existing 4.5-wide MMI bins. The intervals do not exactly match integer MMI V/VI/VII/VIII/IX categories.
- Earthquake-weighted demand allocation is conditional on observed valid ShakeMap coverage; demand in uncovered areas is unknown and is not estimated. Optional relative scenario scaling is unvalidated.
- The historical-reference endpoint has no built-in observed countywide demand total. Caller-supplied reference verification is not independently checked by the service.
- Patient severity classes are mutually exclusive counts. Acute and critical inpatient patients may also require ED resources; resource use must not be interpreted as additional unique patients.
- Default arrival shares are identical across severity classes; severity-specific timing is not modeled.

### Limitations that must remain visible

- ShakeMap coverage is incomplete for some scenarios; uncovered territory is unknown, not low shaking. Chino Hills coverage is 93.1%.
- Geographic population exposure does not equal injury, casualties, or medical demand.
- Hospital-location exposure does not equal physical damage, closure, service interruption, or capacity reduction.
- Licensed beds do not equal staffed or available beds. Historical utilization does not equal real-time occupancy.
- Clinician affiliation does not necessarily equal available staffing, unique labor capacity, shift coverage, or FTE.
- ACS estimates have sampling error; the current ingestion requests estimate values, not margins of error. Tract-wide density is not address-level distribution.
- Full tract polygons include water in earthquake area overlay; the documented population distribution assumption can allocate population over water in coastal tracts.

### Hypotheses and open questions

- Whether historical HCAI utilization can support a defensible baseline availability estimate is unresolved.
- Whether CMS affiliation summaries add useful capacity information, and how to represent uncertainty without implying live staffing, is unresolved.
- Demand rates, severity mix, time course, disaster-specific behavior, disruption fractions, and routing cost are not established by current code and must not be invented as facts.

## Known issues and technical debt

- Intermittent gray map tiles during zooming have been reported; the map uses external OSM raster tiles. Exact cause has not been diagnosed.
- Layer opacity and visual clarity may need adjustment. The map currently uses fixed opacity values and toggles; no opacity controls are implemented.
- P0.6.2 now uses normal page scrolling, one shared tab-map-analysis order, and a responsive map height. Desktop/mobile browser review of map controls, legends, focus visibility, and narrow comparison tables remains outstanding.
- MMI impact-zone polygons follow grid-derived stepped intensity boundaries by design; the underlying source is a gridded sample surface.
- Historical hospital utilization is internally inconsistent for some facilities/fields and is not equivalent to live occupancy or operational capacity.
- Hospital fields include missing values; nulls must not be treated as zero. Current GeoJSON and regenerated metadata agree on 71/87 ED treatment-station values, 16 missing, and 2,188 reported stations. The key mismatch is fixed; source values remain historical snapshots.
- CMS matching leaves eight hospitals unmatched and omits affiliation rows for seven matched CCNs. Matching is not a complete staffing inventory.
- Large optional/legacy individual clinician artifacts increase clone size and include person-level details not used at runtime.
- `data/DATASETS.md` contains stale regeneration module names for HCAI (`app.hospital_data_ingestion`); current implementation and README use `app.hospital_ingestion`.
- The CMS pipeline calls its `staffing_summary` an affiliation-based summary; the name can be misread as available staffing. UI/API integration must preserve the explicit limitations.

Do not silently fix unrelated items during documentation maintenance. Track code fixes as separate scoped work.

## Priorities and MVP scope (proposed)

Current project direction is to assess healthcare-network access and resilience:

1. Geographic exposure.
2. Estimated medical demand.
3. Estimated hospital capacity.
4. Precomputed OSM driving accessibility between tracts and hospitals.
5. Scenario analysis of geographic access, redundancy, and infrastructure vulnerabilities.

Behavioral patient movement and patient allocation are outside the updated objective. P0.3A countywide ingestion is suspended pending renewed scope and access approval. The separate Palisades counterfactual is integrated using its checked-in artifact. Wildfire support, Monte Carlo analysis, and countywide accessibility frontend work remain later extensions.

## Decision log

| Date | Decision | Rationale | Tradeoffs | Relevant files/docs |
| --- | --- | --- | --- | --- |
| 2026-12-02 | Keep medical demand as a separate deterministic stage that consumes existing tract population/exposure; do not bind hospital assignment into P0.1. | Demand can reuse precomputed exposure while leaving capacity and allocation for later phases. | Demand is an expected count under explicit assumptions; it does not answer network absorption or coordinated allocation. | `backend/app/medical_demand.py`, `docs/medical-demand-model.md`. |
| 2026-12-02 | Do not fabricate a historical countywide demand total; require a caller-supplied reference with provenance and verification metadata. | No verified demand reference exists in the repository; hospital visits, admissions, and injuries are different outcomes. | Historical-reference mode is assumption-based unless the caller supplies a verified observation; the service does not independently verify that claim. | `backend/app/medical_demand.py`, `docs/medical-demand-model.md`. |
| 2026-12-02 | Use only a unique Medicare-certified GACH CCN from the CDPH crosswalk for primary CMS linkage; keep heuristic candidates investigation-only. | Deterministic facility identifier mapping is more auditable than name/address assignment; 79/87 current matches. | Eight hospitals remain unmatched; CMS affiliation coverage is not equivalent to operational staffing. | `backend/app/cms_hospital_staffing_ingestion.py`, CMS outputs, `data/DATASETS.md`. |
| 2026-12-02 | Preserve source nulls and distinguish licensed beds, historical utilization, and clinician affiliations from operational availability. | Inputs do not measure real-time open capacity or disaster-time staff. | Future capacity estimates require additional data and explicit modeling assumptions. | `docs/hospital-data.md`, `docs/exposure-model.md`, CMS pipeline. |
| 2026-12-02 | This handoff leaves existing artifacts and models unchanged. | Scope is documentation and repository inspection. | Large files remain pending team review. | `docs/dev-status.md`. |
| 2026-12-03 | Keep the earthquake-impact toggle disabled until an earthquake exposure result exists, and explain that prerequisite in the map control. | Toggling an absent impact layer has no effect; population-weighted demand does not produce earthquake exposure. | `frontend/src/components/county-map.tsx`. |
| 2026-12-03 | Make demand polygons interactive for tract popups while preserving the existing pane order, with demand below earthquake overlays and hospital markers. | The demand layer had been explicitly noninteractive; existing noninteractive earthquake fills allow clicks to reach the demand layer, and hospital markers remain above it. | `frontend/src/components/county-map.tsx`, `frontend/src/app/globals.css`. |
| 2026-12-03 | Shift P0.3 to offline OSM road accessibility and network vulnerability analysis; do not implement behavioral movement or patient allocation. | The project direction prioritizes geographic access, network redundancy, and infrastructure vulnerabilities using public road data. | Existing P0.1 demand, P0.2 capacity, CMS, exposure, and UI behavior remain intact; road-time coverage and speed estimates have explicit limitations. | `backend/app/accessibility_ingestion.py`, `docs/road-network-accessibility.md`. |
| 2026-12-03 | Integrate existing medical demand and hospital capacity as a separate P0.5 scenario comparison; keep Palisades accessibility independent. | One demand configuration can be compared temporally against baseline, disrupted, and mitigated resources without patient allocation. | Uniform within-bucket arrivals, fixed LOS, initial ED treatment fractions, and HCAI-based availability remain experimental assumptions; aggregate sufficiency does not establish access. | `backend/app/network_assessment.py`, `docs/network-assessment-model.md`. |
| 2026-12-04 | Transfer only explicit, last-successful scenarios into Assessment; block unsupported historical-reference Demand transfers and retain hospital-specific Capacity overrides. | Assessment must receive the configuration chosen by the user without silently substituting defaults or dropping reference metadata/local interventions. | Imports replace only the relevant Demand or Capacity settings, identify the imported scenario, preserve unrelated Assessment settings, and require a fresh run. | `frontend/src/components/{medical-demand,hospital-capacity,network-assessment}.tsx`, `docs/network-assessment-model.md`. |
| 2026-12-04 | Use one shared tab, optional map, then analysis order for all seven dashboard functions. | Stable navigation placement and map-before-analysis ordering reduce layout shifts while keeping geographic context available. | Capacity and Assessment start with the map hidden; other functions start with it visible. Leaflet size is invalidated after visibility or selected-function changes. | `frontend/src/components/dashboard.tsx`, `frontend/src/components/county-map.tsx`, `frontend/src/app/globals.css`. |
| 2026-12-04 | Consolidate the frontend stylesheet around reusable tokens and a shared typography scale while retaining the existing Arial font and green brand colors. | Replacing layered overrides makes shared control, content, map, and result hierarchy predictable across functions. | Detailed browser contrast and viewport review remains pending. | `frontend/src/app/globals.css`. |
| 2026-12-04 | Simplify the active navigation treatment to dark green text and an underline while preserving the established green brand palette. | This addresses selected-tab contrast without changing the broader product identity. | `frontend/src/app/globals.css`. |

## Development handoff

- **Most recently completed work:** P0.7 connects the Population, Hospitals, Earthquake, Demand, Capacity, and Assessment steps and adds explicit scenario transfer plus aggregate/per-hospital resource estimates. P0.6 remains the approved visual baseline.
- **Current active work:** P0.7 changes are uncommitted on `feature/preparedness-workflow`. No datasets were added or changed. P0.3A countywide OSM ingestion remains suspended.
- **Next recommended tasks:** Complete the P0.7 manual browser checklist below. Review experimental demand, ED and LOS assumptions with the team; continue separate review of CMS export retention.
- **Outstanding blockers:** Interactive desktop/mobile, keyboard, contrast, map-reflow, and result-layout browser QA is pending because no browser automation tool or installed Playwright/Selenium package is available in this environment. Clinical validation remains out of scope. P0.3A has no real OSM graph or matrix; graph coverage, runtime, memory, and artifact size remain unknown. Existing P0.1 assumptions remain unvalidated, and eight CMS matches remain unresolved.
- **Unresolved decisions:** Whether or when to resume countywide OSM ingestion; eventual P0.3B accessibility thresholds and disruption scenarios; whether/how to retain CMS clinician-level exports.
- **P0.1 contract choices:** Historical mode requires explicit caller-provided reference metadata; custom patient counts mean additional patients already seeking care; severity and arrival proportions each sum to one; alternate horizons require matching arrival buckets. See `docs/medical-demand-model.md`.
- **Branch/commit:** `feature/preparedness-workflow`; pre-task worktree was clean. No commit or push was made.
- **P0.5 automated validation:** `python -m unittest discover -s tests -v` — 102 passed; `python -m pip check` — no broken requirements; frontend `npm run lint`, `npm run typecheck`, and `npm run build` passed; `git diff --check` passed. Manual feature scenarios were browser-verified; a full browser regression was not run.
- **P0.5 original Los Angeles County scenario:** 1,000 population-weighted additional patients (800 ED-only, 170 acute inpatient, 30 critical inpatient); 25% network reductions for non-ICU beds, ICU beds, and ED stations; mitigation adds 2 non-ICU beds, 1 ICU bed, and 1 ED station per hospital. Baseline/disrupted/mitigated estimated available beds: non-ICU 6,605.6 / 2,804.8 / 2,920.8 (70 known hospitals); ICU 765.2 / 347.1 / 406.0 (73 known). Peak additional requirements are 170 non-ICU and 30 ICU beds in all scenarios. First 0–6 hour ED requirements are 400; baseline/disrupted/mitigated known eligible slots are 950.5 / 321.5 / 370.5 (66 known-eligible hospitals, 21 excluded by receiving policy), with potential shortfalls 0 / 78.5 / 29.5. Mitigation reduces modeled ED shortfall by approximately 62.5%.
- **P0.5 manual Test A — PASS:** All capacity reductions and mitigation additions set to zero. Baseline, disrupted, and mitigated resource results were identical.
- **P0.5 manual Test B — PASS:** Original disruption retained; mitigation increased to 2 additional ED stations per hospital. First-bucket mitigated slots rose to 427.1, modeled shortfall fell to zero, and pressure fell to 0.94. Non-ICU and ICU results remained unchanged.
- **P0.5 manual-test issue:** A transient HTTP 422 occurred during browser testing. The user cleared the browser cache and successfully reran the assessment. The root cause was not established.
- **P0.5 interpretation:** These are experimental aggregate resource comparisons, not clinical predictions, observed outcomes, geographically allocated patient flows, or optimized interventions. Partial coverage and all previously documented scientific limitations remain.
- **P0.6 validation:** `python -m unittest discover -s tests -v` — 102 passed; `python -m pip check` — no broken requirements; frontend `npm run lint`, `npm run typecheck`, and `npm run build` passed; direct API reproduction of the requested scenario returned 0–6 h ED requirements 400, baseline/disrupted/mitigated slots 950.5 / 321.5 / 427.1, and shortfalls 0 / 78.5 / 0; `git diff --check` passed. Browser checks were not run because local app servers and Python Playwright are unavailable.
- **P0.6 files and UX notes:** Updated `frontend/src/app/globals.css` and dashboard, Earthquake, Demand, Capacity, Assessment, map, and Palisades components. Assessment reports resource-specific pressure ratios and shortfalls. P0.7 now implements explicit scenario transfer without a global state refactor.
- **P0.6.1 files and UX notes:** Updated the workspace layout and tab treatment in `frontend/src/app/globals.css` and `dashboard.tsx`; retained the Leaflet instance and invalidate its size when a layout changes. Demand and Capacity now scroll to successful results. Assessment presents the highest rankable positive pressure constraint with interval-specific shortfall before and after mitigation, absolute and percentage change where valid, a scenario pressure chart, one resource comparison table, and expandable interval/method details. Advanced assumptions are collapsed. The active tab uses dark green text and an underline; the overall brand palette is unchanged. Validation was not run for P0.6.1.
- **P0.6.2 implementation and decisions:** Replaced the accumulated `globals.css` rules with organized tokens and component sections for the shared header, tabs, map, forms, feature summaries, and results. Kept Arial, `#347b61` / `#245a47` brand greens, the selected-tab underline, semantic scenario colors, and Tailwind import utilities. All seven functions now share the same horizontal tab bar and DOM order: map visibility control, map, then analysis. The map is initially visible for Population, Hospitals, Earthquake, Demand, and Accessibility; it is initially hidden for Capacity and Assessment. Panels remain mounted, and Leaflet invalidates its dimensions after a function change or map show. Normal document scrolling replaces nested sidebar scrolling. No backend, API, data, calculations, or simulation behavior changed.
- **P0.6.2 files changed:** `frontend/src/app/globals.css`, `frontend/src/components/dashboard.tsx`, `frontend/src/components/county-map.tsx`, `docs/dev-status.md`. Dashboard and map changes were carried forward from P0.6.1; CSS consolidation and this handoff update were made for P0.6.2.
- **P0.6.2 validation:** `npm run lint`, `npm run typecheck`, and `npm run build` pass. `python -m unittest discover -s tests -v` ran 102 tests and passed. `python -m pip check` reported no broken requirements. `git diff --check` passed (Git printed line-ending normalization warnings only). A direct TestClient request using the documented assessment settings returned 400 first-interval requirements, baseline/disrupted/mitigated slots 950.5466 / 321.4812 / 427.1247, and shortfall 0 / 78.5188 / 0. Zero-disruption behavior is covered by the backend assessment regression suite. Browser checks were not run: no browser tool is configured and the backend environment has neither Playwright nor Selenium.
- **P0.6.2 manual browser checklist:** At desktop and mobile sizes, check all seven functions and consistent tab placement; verify the default map visibility rules, show/hide order, map pan/zoom/layer controls/legends/popups after switching functions, and retained panel results; check document scrolling and jump-to-results; check active-tab contrast, typography and focus visibility; expand/collapse advanced assumptions and methodology; review Capacity summaries, Assessment pressure chart/table and narrow-table scrolling, Demand charts, and Accessibility route comparison; run the documented assessment scenario and a zero-disruption scenario; confirm no clipped controls or page-level horizontal overflow.

- **P0.7 implementation and decisions:** The dashboard describes the Population/Hospitals -> Earthquake -> Demand -> Capacity -> Assessment path and keeps Accessibility separate; direct Assessment access remains available. Demand and Capacity transfer the exact last successful request. Demand transfer includes custom patient count, geography, event/weights, severity, arrival proportions, and horizon; historical-reference runs are marked unsupported and cannot be partially imported. Capacity reductions/closures become disruption and additions become mitigation; hospital-specific interventions and LOS/treatment assumptions are preserved. Imports preserve unrelated Assessment settings, identify the imported scenario, mark old results stale, and require rerunning. No global CSS or layout redesign was made.
- **P0.7 actionable requirements:** Assessment reports ED slots, non-ICU beds, and ICU beds before mitigation and after selected mitigation. Bed aggregate lower bounds use ceiling of the peak known-subset shortfall. ED station lower bounds use `ceil(slot shortfall * treatment duration / available interval hours)` and are explicitly theoretical. The backend searches minimum integer per-hospital additions by rerunning existing capacity/assessment calculations, retaining baseline ED deficits, receiving eligibility, closures, reductions, and local overrides. Unknown values remain null and known-subset scope is shown; per-hospital additions are not presented as countywide totals. Results do not identify locations or establish staffing, routing, geographic feasibility, or clinical outcomes.
- **P0.7 validation:** Full backend suite: 103 passed; focused zero-capacity assertions verify a 40-slot ED gap has a 27-station theoretical lower bound but requires 44 stations per hospital in the synthetic capacity fixture, demonstrating that the lower bound does not necessarily resolve the model gap. `python -m pip check` found no broken requirements. Frontend `npm run lint`, `npm run typecheck`, and `npm run build` passed. Direct API demonstration preserved 400 first-bucket ED requirements; baseline/disrupted/mitigated slots 950.5466 / 321.4812 / 370.5312 and shortfalls 0 / 78.5188 / 29.4688; mitigation reduces the modeled shortfall by 62.5%. The 2,500-patient scenario produced arrivals 1,250 / 625 / 500 / 125 and 1,250 first-bucket ED treatment requirements, rather than Assessment defaults. `git diff --check` passed; Git reports only an LF-to-CRLF normalization warning for the medical-demand model documentation.
- **P0.7 manual browser checklist:** Not performed in this environment. Verify all seven tabs, workflow description, and map preservation; run custom Demand and use its CTA, then confirm patient/severity/arrival/geography/event settings import; run Capacity with network and facility-specific reductions, closures, and additions and verify disruption/mitigation transfer; confirm unrelated Assessment controls persist, scenario labels and stale-result notice appear, and the next run updates results; confirm historical-reference transfer is blocked with an explanation; inspect the 1,000-patient resource summary, lower-bound versus model-verified ED stations, inpatient requirements, partial/unknown coverage, no-shortfall caveat, keyboard focus, narrow layouts, and page overflow.

- **2026-12-04 map height tweak (on `main`):** Increased `.map-card` heights in `frontend/src/app/globals.css` (desktop `clamp(32rem, 80vh, 56rem)`, ≤ tablet `clamp(30rem, 72vh, 48rem)`, mobile `clamp(28rem, 70vh, 40rem)`) because the map was too short. CSS only; no tests or browser checks run.

## Shared memory maintenance protocol

### Before starting a task

1. Synchronize with the team as appropriate and identify active work that could conflict.
2. Read this status and the relevant detailed docs.
3. Inspect the implementation and its dependencies; check Git status and current branch before editing.
4. Identify data and module boundaries before changing interfaces.

### After completing a task

1. Record what changed and update the relevant component status.
2. Record tests actually executed and their results; do not imply a test ran when only its file or prior documentation was inspected.
3. Document new assumptions, formulas, data sources, and limitations.
4. Update remaining work, blockers, and unresolved decisions; remove or revise stale information.
5. Keep the handoff concise and current. Do not append conversation transcripts or repetitive implementation reports.
