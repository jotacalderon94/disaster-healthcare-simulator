# Development Status and Shared Project Memory

**Last updated:** 2026-12-03
**Repository snapshot at task start:** branch `main`, commit `a5dc874` (`origin/main`), clean working tree before P0.1 changes.
**Purpose:** Current shared handoff for developers and AI coding assistants. This is a snapshot, not a transcript or final team-approved roadmap.

## Project overview

The project is an experimental Los Angeles County healthcare-network simulator for exploring how disaster exposure could create medical demand and how available hospitals might absorb or coordinate that demand. The application visualizes population, hospitals, and historical earthquake exposure, and now supports configured expected medical-demand scenarios. It does not infer medically validated injury counts from exposure or model hospital capacity loss, patient allocation, or outcomes.

Intended users are emergency planners, healthcare network planners, researchers, and hackathon reviewers. The project is being developed collaboratively for a hackathon. The stated submission deadline is **Friday, December 4, 2026, at noon Mountain Time**.

**Core research question:** Can a healthcare network absorb disaster-generated medical demand, and can coordinated patient allocation improve the outcome?

## Current architecture

- **Frontend:** Next.js App Router, React, TypeScript, Leaflet, and React Leaflet. The dashboard displays ACS tract population density, HCAI hospital points, and selected earthquake exposure results. OpenStreetMap raster tiles are loaded by the browser.
- **Backend:** Python 3.12 and FastAPI. Route modules serve generated files and summaries; CORS origins are configured by `FRONTEND_ORIGINS`.
- **Offline ingestion and precomputation:** Census/ACS, HCAI, CMS, and USGS processing runs as Python command-line modules. The web request path reads processed JSON/GeoJSON; it does not run these ingestion pipelines.
- **Geospatial processing:** GeoPandas/Shapely process tract and hospital geometry. Earthquake grids are reconstructed as cells and overlaid with tract geometry in California Albers (EPSG:3310). Output GeoJSON uses WGS84 (EPSG:4326).
- **Artifacts:** The repository tracks normalized JSON and GeoJSON under `data/processed/`. Raw source data under `data/raw/` is ignored by Git.
- **Separation:** `data/raw/` holds source snapshots; `backend/app/*_ingestion.py` handles normalization and precomputation; `backend/app/exposure_model.py` is the shared area-weighted exposure engine; `backend/app/medical_demand.py` consumes existing population/exposure outputs to calculate scenario demand; `backend/app/simulation.py` remains a placeholder for later system-level simulation; FastAPI serves results; frontend components present them. CMS staffing remains an independent investigation output, not a demand-model input.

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
| `POST /api/simulations/medical-demand` | Validated historical-reference or custom stress-test request; returns deterministic tract, severity, and arrival-bucket expected patient counts. No hospital capacity or allocation is applied. |

There is no CMS staffing endpoint and no hospital-capacity, patient-allocation, or strategy-comparison endpoint. Request models and route implementations are in `backend/app/api/routes/`.

## Development status

Statuses describe implementation state. “Validation” differentiates automated tests from interactive/manual verification. Five backend test modules contain **50 test methods** (8 population, 8 hospital, 8 earthquake exposure, 3 CMS, 23 medical demand); the full backend suite passed for P0.1.

| Phase or component | Status | Relevant implementation files | Validation status | Dependencies | Remaining work |
| --- | --- | --- | --- | --- | --- |
| Phase 1 — application foundation | COMPLETE | `backend/app/main.py`, `backend/app/api/`, `frontend/src/app/`, `frontend/src/components/dashboard.tsx` | Routes and application setup inspected. Existing automated tests cover backend data/model code, not full frontend-to-backend behavior. No live/manual UI validation repeated here. | Python and Node environments; local API/frontend configuration. | Confirm clean startup on team machines and perform end-to-end demo checks. |
| Phase 2A — Census population | COMPLETE | `backend/app/data_ingestion.py`, `data/processed/la_county_acs2024_population.geojson`, `frontend/src/components/county-map.tsx`, `frontend/src/components/population-summary.tsx` | Artifact has 2,498 tract features; docs record 9,808,667 population, three zero-land-area tracts, and join/conservation checks. Eight ingestion test methods exist. API/UI interaction not rerun. | ACS API and key to regenerate; TIGER ZIP; GeoJSON artifact to run app. | Reconcile Census tract estimates and improve visual clarity if prioritized. |
| Phase 2B — HCAI hospital layer | COMPLETE | `backend/app/hospital_ingestion.py`, `data/processed/la_county_hospitals_2025.geojson`, `frontend/src/components/hospital-summary.tsx`, map component | Artifact has 87 hospitals. Docs record duplicate consolidation and data-quality checks. Eight hospital-ingestion test methods exist. API/UI interaction not rerun. | Local HCAI workbook to regenerate; processed GeoJSON and metadata to run app. | Address missing fields and clearly distinguish utilization proxies from capacity. |
| Phase 3 — historical earthquake exposure | COMPLETE | `backend/app/earthquake_ingestion.py`, `backend/app/exposure_model.py`, `backend/app/api/routes/{disasters,simulations}.py`, `frontend/src/components/earthquake-simulation.tsx`, `data/processed/earthquake_*` | Three recorded scenarios and population conservation checks; eight exposure test methods exist. Docs report residuals below 2×10⁻⁹ people before serialization. Those checks are recorded in artifacts/docs and were not rerun here; interactive browser verification not repeated. | USGS catalog and ShakeMap source files plus population/hospital processed layers to regenerate; scenario/result artifacts at runtime. | Add model phases only after team agreement on contracts and assumptions. |
| CMS staffing ingestion and matching investigation | COMPLETE for ingestion; PARTIAL for usefulness to simulation | `backend/app/cms_hospital_staffing_ingestion.py`, four CMS artifacts under `data/processed/`, `backend/tests/test_cms_hospital_staffing_ingestion.py` | Committed output covers 87 HCAI records; metadata records 79 CCN matches, 8 unmatched, 31,140 DAC profiles, and uniqueness/deduplication checks. Three automated test methods exist. No staffing artifact is served or consumed by a model. | HCAI processed layer, CDPH crosswalk, CMS Hospital General Information, Facility Affiliation, DAC files. | Resolve or document unmatched cases; review size/retention; assess whether aggregate fields can inform future scenarios without treating affiliations as on-shift staff. |
| P0.1 — deterministic medical demand engine | COMPLETE | `backend/app/medical_demand.py`, `backend/app/api/routes/simulations.py`, `frontend/src/components/medical-demand.tsx`, `frontend/src/lib/medical-demand.ts`, `frontend/src/components/county-map.tsx` | 23 focused tests; the full 50-test backend suite and both API modes passed during P0.1 implementation. For the 2026-12-03 map interaction follow-up, frontend lint/typecheck/build pass; backend pytest could not be rerun because the local backend venv lacks pytest. Demand rendering was manually observed; popup/hospital overlap was checked by pane and event configuration, but no browser automation is configured. No clinical/historical calibration validation. | ACS population GeoJSON; optional precomputed earthquake exposure; explicit caller reference in historical mode. | Team review of contract and illustrative parameters; no verified historic countywide demand source is bundled. |
| Phase 4 — remaining human behavior and medical demand research | IN PROGRESS | `backend/app/medical_demand.py`; `docs/medical-demand-model.md`; `backend/app/simulation.py` remains placeholder. | P0.1 model is deterministic and tested; assumptions are explicitly labeled synthetic/unvalidated. | Exposure outputs; evidence for clinical rates and behavior; future approved contract extensions. | Validate assumptions with domain evidence; consider uncertainty/sensitivity analysis and severity-specific arrival behavior. |
| Phase 5 — hospital capacity and disruption | PLANNED | HCAI fields in `backend/app/hospital_ingestion.py`; CMS data is not integrated. | No operational capacity model. Existing HCAI values are historical proxies, not current capacity. | Demand/resource definitions; baseline utilization; suitable capacity and disruption inputs. | Separate licensed, staffed, and operational beds; estimate baseline availability; consider GAC/ICU/ED/surge; configure reductions; explicitly handle missingness. |
| Phase 6 — patient allocation and transport | PLANNED | No implementation. | Not implemented or validated. | Demand and capacity contracts; eligibility rules; distance basis. | Nearest eligible baseline; capacity-aware coordinated allocation; unserved/overload measures; travel distance. Evaluate OSM routing only if time and data access permit. |
| Phase 7 — comparison and optimization | PLANNED | No implementation. | Not implemented or validated. | Phases 4–6 outputs and agreed comparison metrics. | Compare allocation strategies, unmet demand, utilization/overload, supported travel measures; sensitivity analysis and bottlenecks. |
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

- Estimate baseline resource availability using historical utilization.
- Investigate whether CMS affiliation information improves a model, without treating it as live staffing.
- Distinguish licensed beds from staffed and operational beds.
- Model configurable disaster-related capacity reductions.
- Consider general acute care, ICU, emergency department, and surge capacity.
- Handle missing and inconsistent source data explicitly.

### Phase 6 — patient allocation and transportation

- Define hospital eligibility by patient needs.
- Implement a nearest-eligible-hospital baseline and a capacity-aware coordinated strategy.
- Estimate travel distance; consider OSM road-network integration if feasible.
- Track unserved patients and hospital overload.

### Phase 7 — scenario comparison and optimization

- Compare baseline and coordinated allocation, unmet demand, utilization/overload, and supported travel distance/time.
- Perform sensitivity analysis and identify network bottlenecks.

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
- **Patient allocation:** patient/resource eligibility, objective and constraints, transport-cost measure, overload and unserved definitions, tie-breaking and reproducibility.
- **Scenario comparison:** common time horizon, baseline/coordinated strategy semantics, output metrics, uncertainty summaries, and comparable denominators.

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
- MMI impact-zone polygons follow grid-derived stepped intensity boundaries by design; the underlying source is a gridded sample surface.
- Historical hospital utilization is internally inconsistent for some facilities/fields and is not equivalent to live occupancy or operational capacity.
- Hospital data has missing fields, including broad ED treatment-station missingness; nulls must not be treated as zero. See `docs/hospital-data.md` for field-level counts.
- CMS matching leaves eight hospitals unmatched and omits affiliation rows for seven matched CCNs. Matching is not a complete staffing inventory.
- Large optional/legacy individual clinician artifacts increase clone size and include person-level details not used at runtime.
- `data/DATASETS.md` contains stale regeneration module names for HCAI (`app.hospital_data_ingestion`); current implementation and README use `app.hospital_ingestion`.
- The CMS pipeline calls its `staffing_summary` an affiliation-based summary; the name can be misread as available staffing. UI/API integration must preserve the explicit limitations.

Do not silently fix unrelated items during documentation maintenance. Track code fixes as separate scoped work.

## Priorities and MVP scope (proposed)

Proposed priority is to complete an earthquake healthcare simulation workflow:

1. Geographic exposure.
2. Estimated medical demand.
3. Estimated hospital capacity.
4. Patient allocation.
5. Comparison of baseline and coordinated strategies.

Wildfire support, detailed road routing, Monte Carlo simulation, and additional visualization improvements are extensions if time permits. These priorities are a proposal for team discussion, not final decisions.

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

## Development handoff

- **Most recently completed work:** P0.1 map interaction follow-up: clarified why earthquake impact cannot be toggled without an exposure result and added tract-level demand popups. This followed P0.1 engine/dashboard integration and CMS staffing merge `5bf8e42` (`main` was at `a5dc874` at task start).
- **Current active work:** No other active implementation branch/work was evident; P0.1 map interaction changes are in the current uncommitted working tree.
- **Next recommended tasks:** Review P0.1 illustrative distributions and the historical-reference contract with domain reviewers; then define hospital capacity inputs and patient-allocation objectives. Review CMS export retention and the stale HCAI command separately.
- **Outstanding blockers:** No verified historical countywide demand source; severity and timing assumptions lack clinical validation; operational capacity definition/baseline and allocation objectives remain undecided; eight CMS matches remain unresolved; the complete network workflow does not yet exist.
- **Unresolved decisions:** Validate severity/resource categories, demand uncertainty, hospital eligibility, capacity units and disruption model, travel metric, comparison metrics, and whether/how to retain CMS clinician-level exports.
- **P0.1 contract choices:** Historical mode requires explicit caller-provided reference metadata; custom patient counts mean additional patients already seeking care; severity and arrival proportions each sum to one; alternate horizons require matching arrival buckets. See `docs/medical-demand-model.md`.
- **Branch/commit:** `main` based on `a5dc874`, tracking `origin/main`; P0.1 changes are in the current uncommitted working tree. No commits or pushes were made.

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
