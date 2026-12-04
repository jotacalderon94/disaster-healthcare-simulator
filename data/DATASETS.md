# Data catalog

English reference for files under `data/raw/` (source snapshots) and `data/processed/` (derived products for the simulator API). Deeper pipeline notes live in `docs/` where linked.

## Layout

| Folder | Role |
|--------|------|
| `data/raw/` | Local copies of external releases. Treat as read-only inputs; often gitignored when large. |
| `data/processed/` | Normalized GeoJSON/JSON outputs consumed by the backend. |

---

## Raw inputs (`data/raw/`)

### `hosp25_util_data_final.xlsx` (expected path)

- **Source:** [HCAI Final 2025 Hospital Annual Utilization Database](https://hcai.ca.gov/data/healthcare-utilization/hospital-utilization/).
- **Contents:** Statewide hospital utilization and facility attributes (354 columns on the main sheet). The ingestion pipeline filters to open, operating Los Angeles County general acute care hospitals.
- **Regenerate hospitals:** `cd backend && python -m app.hospital_ingestion` (see [docs/hospital-data.md](../docs/hospital-data.md)).

### `tl_2024_06_tract.zip` (expected path)

- **Source:** 2024 Census TIGER/Line California census tracts.
- **Contents:** Tract geometries and land area for joining ACS population estimates.
- **Regenerate population:** `cd backend && python -m app.data_ingestion` (see [docs/population-data.md](../docs/population-data.md)).

### `usgs_earthquake_catalog.csv` and `shakemaps/` (expected paths)

- **Source:** USGS earthquake catalog and ShakeMap grid products for selected events.
- **Contents:** Catalog metadata and per-event XML/grid inputs for intensity exposure.
- **Regenerate scenarios:** `cd backend && python -m app.earthquake_ingestion` (see [docs/earthquake-data.md](../docs/earthquake-data.md)).

### `cdph/elms_aspen_oshpd_crosswalk.xlsx`

- **Source:** [California Licensed and Certified Healthcare Facility Crosswalk](https://publish.data.ca.gov/dataset/licensed-and-certified-healthcare-facility-crosswalk) (ELMS–ASPEN–OSHPD).
- **Contents:** Maps California facility identifiers (including HCAI/OSHPD facility numbers) to facility types, license status, and Medicare CCNs where certified.
- **Use:** Primary HCAI `facility_id` → CMS CCN matching for hospital staffing (certified GACH CCNs only).

### `osm/` (local raw network, expected under `data/raw/osm/`)

- **Source:** [OpenStreetMap](https://www.openstreetmap.org/) driving-road network retrieved through OSMnx/Overpass.
- **Expected files:** `la_county_drive_buffer_10000m.graphml` and OSMnx HTTP cache under `cache/`.
- **Use:** Offline generation of a directed tract-to-hospital free-flow travel-time matrix. The road graph and cache are raw, large, locally retained inputs and remain excluded by the existing `data/raw/` ignore rule.
- **Status:** No OSM graph has been downloaded yet. The small urban feasibility request was blocked by this environment's outbound socket permissions; see [road network and healthcare accessibility](../docs/road-network-accessibility.md).
- **License:** OSM data is available under ODbL 1.0. Preserve `© OpenStreetMap contributors` attribution and review ODbL terms before redistributing source or derived database artifacts.

### `palisades/` (local raw scenario inputs, expected under `data/raw/palisades/`)

- **Sources:** Complete Overpass road response (`roads.json`), 2020 Census California PL94-171 ZIP (`ca2020.pl.zip`), CDC PLACES Los Angeles County extract and release metadata (`places_la.csv`, `places_metadata.json`), and the CAL FIRE January 8, 2025 report snapshot (`calfire_20250108.html`).
- **Use:** Rebuild the Palisades reported-road-restriction counterfactual with `cd backend && python -m app.palisades_ingestion`. The pipeline also requires the tracked processed HCAI hospital GeoJSON.
- **Runtime:** These raw inputs are not needed to run the integrated demo. The API serves the tracked `data/processed/palisades_accessibility.json` artifact and does not download or rerun routing.
- **Status:** Raw inputs are ignored and are not included in this merge. Do not mistake the processed artifact's recorded input hashes for an included road cache.
- **Limitations:** Census usual-residence block counts are not fire-time population. The 2025 PLACES asthma estimate assumes tract prevalence applies uniformly within each block. The OSM network is contemporary and uses posted or assumed speeds, not observed 2025 traffic or emergency travel. See [docs/palisades-accessibility.md](../docs/palisades-accessibility.md).

### `cms/Hospital_General_Information_2.csv`

- **Source:** [CMS Care Compare / Hospital General Information](https://data.cms.gov/provider-data/dataset/xubh-q36u).
- **Contents:** Hospital names, addresses, CCNs, and hospital types for California facilities. Used for investigation and validation; CCN assignment uses the crosswalk, not name matching.

### `cms/Facility_Affiliation.csv`

- **Source:** CMS Doctors & Clinicians national bundle (facility affiliation extract).
- **Contents:** Clinician NPIs linked to facilities by CCN and facility type (hospital rows used for staffing).
- **Use:** Affiliated NPI lists per hospital CCN.

### `cms/DAC_NationalDownloadableFile.csv`

- **Source:** [CMS Doctors and Clinicians National Downloadable File](https://data.cms.gov/provider-data/dataset/mj5m-pzi6).
- **Contents:** NPI-level credentials, primary/secondary specialties, and related provider attributes nationwide.
- **Use:** Enrich affiliated NPIs with specialty and clinician category; not used to infer hospital membership from practice names.

### `50hospitaldata.xlsx` (project root or raw copy, if present)

- **Source:** HCAI/SIEERA-style hospital financial and utilization export (local workbook).
- **Contents:** Financial and utilization metrics with State OSHPD facility numbers; fiscal year-ends may differ from the 2025 utilization database.
- **Use:** Intersection with the LA hospital layer only; see processed overlap file below.

---

## Processed outputs (`data/processed/`)

### `la_county_hospitals_2025.geojson`

- **What it is:** Point features for **87** LA County general acute care hospitals (HCAI 2025 utilization filter).
- **Key fields:** `facility_id` (FAC_NO), name, address, coordinates, licensed bed counts, `emergency_treatment_stations_dec_31`, ED level, utilization metrics, and data-quality flags as properties. The current artifact reports ED treatment stations for 71 hospitals (2,188 total); 16 are missing.
- **API:** `GET /api/hospitals`, `GET /api/hospitals/summary`.
- **Capacity model:** `POST /api/simulations/hospital-capacity` reads this processed layer and returns versioned deterministic capacity estimates; see [docs/hospital-capacity-model.md](../docs/hospital-capacity-model.md).

### `la_county_hospitals_2025_metadata.json`

- **What it is:** Provenance, sheet statistics, hospital counts, ED classification summaries, field glossary pointers, and ingestion limitations for the hospital GeoJSON.

### `la_county_acs2024_population.geojson`

- **What it is:** Census tracts in Los Angeles County with **2024 ACS 5-year** total population estimates, land area, and density.
- **Key fields:** `GEOID`, `population_estimate`, `land_area_sq_km`, `population_density_per_sq_km`.

### `la_county_acs2024_population_metadata.json`

- **What it is:** ACS vintage, tract match quality, county vs tract population totals, and generation timestamps.

### `earthquake_scenarios.json`

- **What it is:** Registry of supported earthquake scenarios (event id, magnitude, ShakeMap metadata, paths to exposure artifacts).

### `earthquake_exposure/<event_id>.json`

- **What it is:** Per-event processed ShakeMap exposure (grid/MMI-related fields used by the simulation API).
- **Examples:** `ci3144585.json` (Northridge), `ci14383980.json` (Chino Hills), `ci39645386.json` (Ojai).

### `la_county_hospital_accessibility_v1.json` (planned; not generated)

- **What it is:** Versioned matrix with 2,498 tract origins by 87 HCAI hospital destinations, sorted by `GEOID` and `facility_id`, with estimated directed driving travel times in seconds and separate reachable, unreachable, and unknown statuses.
- **Generation:** `cd backend && python -m app.accessibility_ingestion --download` (requires successful OSMnx/Overpass access); subsequent regeneration uses the ignored local GraphML without network access.
- **Status:** Pipeline and synthetic graph tests exist, but no graph feasibility run or real-network artifact has succeeded in the current environment.
- **Limit:** Estimated free-flow driving conditions, not observed traffic, ambulance response times, or disaster-specific road conditions. See [docs/road-network-accessibility.md](../docs/road-network-accessibility.md).

### `palisades_accessibility.json`

- **What it is:** Version 1 precomputed block-level route comparisons for three selected CAL FIRE reported road restrictions, including modeled origins, ED destinations, closure geometry, twelve route examples, summary, coverage, assumptions, source links, OSM snapshot time, and raw-input hashes. The artifact is about 1.63 MB.
- **API:** `GET /api/simulations/accessibility/palisades-20250108`.
- **Runtime inputs:** This artifact alone is sufficient for the Palisades API and frontend. No road graph or raw-data download is required at application runtime.
- **Regenerate:** `cd backend && python -m app.palisades_ingestion` requires the ignored Palisades raw files above and the processed HCAI hospital layer. Do not run it to use the checked-in artifact.
- **ED policy:** The scenario includes Basic, Standby, and Comprehensive ED classifications. P0.2 capacity uses its existing Basic-and-Comprehensive eligibility rule; destination sets are not directly comparable.
- **Limit:** It is a modeled counterfactual applying January 2025 reported restrictions to a contemporary OSM network. It does not establish actual travel, hospital operation or acceptance, or observed loss of healthcare access. Newly unreachable, baseline-unreachable, snap-excluded, and additional-travel populations are distinct quantities.

### `la_county_hospitals_50hospitaldata_overlap.json`

- **What it is:** Rows from `50hospitaldata.xlsx` whose State OSHPD facility number matches the LA 2025 hospital layer, plus overlap statistics and source URLs in metadata.
- **Use:** Exploratory financial/utilization overlap; not the canonical 2025 utilization layer.

### `la_county_hospital_staffing.json`

- **What it is:** All **87** HCAI hospitals with CMS match status, CCN (when matched), and **affiliation-based** staffing summaries.
- **Counts:** Affiliated NPI totals, MD/DO/NP/PA/other/unclassified, and primary specialty histograms where DAC profiles exist; **null** specialty lists when unmatched or no CCN.
- **Not:** Real-time staffing, shift coverage, or bed staffing ratios.
- **Regenerate:** `cd backend && python -m app.cms_hospital_staffing_ingestion`.

### `la_county_hospital_staffing_metadata.json`

- **What it is:** Matching coverage (79 matched / 8 unmatched as of last run), comparison to the deprecated name/address heuristic, validation checks (per-hospital NPI uniqueness, regional unique physicians vs summed hospital counts), affiliation/DAC join stats, and output file sizes.

### `la_county_hospital_matching_investigation.json`

- **What it is:** Full audit of HCAI → CMS CCN matching for every hospital (`all_facilities`) and detail for **currently unresolved** facilities (crosswalk candidates, issue class, recommended resolution).
- **Note:** Name/address heuristic candidates are **investigation-only** and do not assign CCNs in the staffing pipeline.

### `la_county_hospital_staffing_clinicians_optional.json`

- **What it is:** Large optional export: per hospital, deduplicated clinician records (NPI + DAC fields) for matched CCNs.
- **Use:** Analysis and QA; not required for the default API or map UI.

### `la_county_hospitals_dac_clinicians_by_hospital.json` (legacy)

- **What it is:** Earlier experiment matching DAC rows to hospitals using **practice name/address heuristics**.
- **Status:** Deprecated; superseded by CCN + `Facility_Affiliation` pipeline. **Not wired to the frontend.**

---

## Regeneration quick reference

| Product | Command |
|---------|---------|
| Population | `cd backend && python -m app.data_ingestion` |
| Hospitals (HCAI 2025) | `cd backend && python -m app.hospital_ingestion` |
| Earthquake scenarios | `cd backend && python -m app.earthquake_ingestion` |
| CMS hospital staffing | `cd backend && python -m app.cms_hospital_staffing_ingestion` |
| Road accessibility matrix | `cd backend && python -m app.accessibility_ingestion --download` |
| Palisades accessibility scenario (only with local raw inputs) | `cd backend && python -m app.palisades_ingestion` |

For field-level definitions and formulas, see [docs/hospital-data.md](../docs/hospital-data.md), [docs/population-data.md](../docs/population-data.md), [docs/earthquake-data.md](../docs/earthquake-data.md), and [docs/exposure-model.md](../docs/exposure-model.md).
