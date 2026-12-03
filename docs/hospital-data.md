# HCAI hospital network data

## Source and reporting period

The source is the California Health Care Access and Information (HCAI) **Final 2025 Hospital Annual Utilization Database**, extracted October 1, 2026. The local workbook is `data/raw/hosp25_util_data_final.xlsx`; this original file is preserved and ignored by Git. The workbook's `Tips` tab documents the report population, partial-year reporters, nonrespondents, and suppression policy. `Page 1-6` contains the utilization reports and `NonResp 1-6` lists licensed hospitals that did not provide a complete utilization report. The main sheet has 354 columns, its actual field-name header on row 1, descriptive report rows 2–5, data beginning on row 6, and one trailing footer row without a facility ID. Data cells combine text categories, dates, numeric values, and blanks. The loader uses FAC_NO as text so leading zeros remain intact.

HCAI describes this dataset as annual hospital reporting for the prior calendar year; the final utilization data is desk-audited. See [HCAI Hospital Utilization](https://hcai.ca.gov/data/healthcare-utilization/hospital-utilization/) and the [HCAI utilization report portal](https://reports.siera.hcai.ca.gov/). The workbook is authoritative for this 2025 release. In this dataset, licensed beds and emergency treatment stations are year-end snapshots; bed-days, census days, visits, and admissions are period totals. ED levels are reported at the beginning and end of the year. The `EMS_VISITS_*` categories describe EMS visits by severity, not a partition of `ER_TRAFFIC_TOT`.

## Source fields and normalized properties

| Source field(s) | Output property | Treatment |
| --- | --- | --- |
| `FAC_NO` | `facility_id` | String facility identifier; unique in output. |
| `FAC_NAME`, `FAC_STR_ADDR`, `FAC_CITY` | `hospital_name`, `address`, `city` | Text from latest report segment. |
| `LONGITUDE`, `LATITUDE` | geometry coordinates and same-named properties | Validated WGS84 range; GeoJSON order is `[longitude, latitude]`. |
| `LIC_CAT`, `LICENSE_STATUS`, `FACILITY_LEVEL`, `FAC_OPERATED_THIS_YR` | `license_category`, `license_status`, `facility_level`, `operated_during_2025` | Filter requires Los Angeles, General Acute Care Hospital, Open, and Yes. |
| `LIC_ED_LEV_BEGIN`, `LIC_ED_LEV_END` | `emergency_department_level_jan_1`, `emergency_department_level_dec_31` | Retain the year-end level as the ED classification for the network view. |
| `TRAUMA_CTR`, `EMSA_TRAUMA_DESIGNATION`, `EMSA_TRAUMA_DESIGNATION_PEDIATRIC` | `trauma_center_designation`, `emsa_trauma_designation_year_end`, `pediatric_trauma_designation_year_end` | Keep source classifications separately; use EMSA year-end designation first in map detail. |
| `TOT_LIC_BEDS`, `GAC_SUBTOT_LIC_BEDS`, `MED_SURG_LIC_BEDS`, `IC_LIC_BEDS`, `BURN_LIC_BEDS` | `total_licensed_beds`, `general_acute_care_licensed_beds`, `medical_surgical_licensed_beds`, `intensive_care_licensed_beds`, `burn_care_licensed_beds` | Licensed bed snapshots, not staffed beds. Total and GAC overlap; ICU, medical/surgical, and burn are GAC designations and must not be added to the GAC subtotal. |
| `TOT_LIC_BED_DAYS`, `GAC_SUBTOT_LIC_BED_DAYS`, `IC_LIC_BED_DAYS` | corresponding `*_licensed_bed_days` properties | Annual/period bed-day denominators. |
| `GAC_SUBTOT_CEN_DAYS`, `IC_CEN_DAYS` | `general_acute_care_census_days`, `intensive_care_census_days` | Annual/period patient census-day numerators. |
| `ER_TRAFFIC_TOT` | `annual_emergency_department_visits` | Source-reported period total. |
| `EMS_VISITS_NON_URGENT_TOT`, `EMS_VISITS_URGENT_TOT`, `EMS_VISITS_MODERATE_TOT`, `EMS_VISITS_SEVERE_TOT`, `EMS_VISITS_CRITICAL_TOT` | `emergency_visits_by_severity` | Keep source categories in their own keys; do not infer missing values. |
| `EMER_MED_TREAT_STATIONS_ON_1231` | `emergency_treatment_stations_dec_31` | End-of-year snapshot; copied from the latest reporting period and not derived. |
| `ADMITTED_FROM_EMER_DEPT_TOT` | `admissions_from_emergency_department` | Period total. |

Blank source cells become JSON `null`. Explicit suppression markers are counted and converted to null. No unavailable value is filled with zero. The 2025 workbook's relevant bed, ED, and trauma fields contain no explicit suppression markers; missing counts below refer to blank fields.

## Filtering, duplicates, and nonrespondents

After dropping the one blank-ID footer row, `Page 1-6` contains 503 report records and 501 unique facility IDs. The sequential filters are:

| Stage | Report records |
| --- | ---: |
| Source reports | 503 |
| Los Angeles County | 110 |
| General Acute Care Hospital | 90 |
| Open license | 88 |
| Reported operating during 2025 | 88 |
| Output after duplicate consolidation | 87 unique hospitals |

There are two duplicate-ID groups in the workbook. `106150021` is a Kern County Psychiatric Health Facility, so it does not enter the filtered network. `106190449` is an LA County GACH reported in two consecutive, non-overlapping periods: Jan 1–Oct 31 (304 days) and Nov 1–Dec 31 (61 days). Its annual period totals are summed only when every segment has a value. Licensed beds, ED level, trauma, station counts, name, address, and coordinates are snapshots/descriptors and come from the latest period. Thus its 2025 GAC bed-days are 43,070 and census days are 16,167; its year-end name and bed counts come from the final segment. If periods overlap, required dates are invalid, or county/category/license/coordinates conflict, ingestion stops with a data-quality error instead of guessing. IDs are emitted as strings.

`NonResp 1-6` contains 8 nonrespondent facilities (plus a blank-ID footer). Two are open LA County General Acute Care hospitals: Monrovia Memorial Hospital (`106190541`) and Coast Plaza Hospital (`106190766`). Both have no `FAC_OPERATED_THIS_YR`, no ED traffic, and missing GAC and ICU census days; some licensed bed-day values are present. They are excluded from the map because the required 2025 operation filter cannot be established and utilization numerators are incomplete. Their capacity and missingness are represented in metadata counts rather than invented as utilization records. The other six nonrespondents are outside this county/category/status subset.

## Emergency receiving classification

Every filtered reporting hospital remains in the GeoJSON, including facilities with no year-end ED level reported. A nonblank `LIC_ED_LEV_END` is classified as `eligible_year_end_ed_level_reported`; blank is `not_verified_no_year_end_ed_level_reported`. Blank does not prove a hospital had no ED or emergency capability. Counts are 64 Basic, 2 Standby, 2 Comprehensive, and 19 with no year-end level; 68 have a reported year-end level and 19 are unverified. The map uses gray for unreported, and the toggle/legend labels this as “Not reported.” This is a transparent data classification, not a clinical or dispatch authorization.

## Historical indicators

For each reporting facility, `reported_operating_days` is the union length of its report periods. For the unique partial-year facility the two periods span all 365 days with no gap. HCAI's annual utilization instructions identify nine bed designations within General Acute Care (lines 1–9) and state that the GAC subtotal (line 15) is their sum. Intensive Care is designation line 4, so ICU beds and utilization are included in the GAC subtotal. The 2025 workbook's Tips tab says there were no changes to the report form. This supports treating ICU as a subset of GAC; P0.2 derives non-ICU GAC as GAC minus ICU and checks derived occupied-bed consistency before estimating availability. See the [HCAI utilization report instructions and form](https://reports.siera.hcai.ca.gov/).

```text
GAC occupancy proxy = GAC census days / GAC licensed bed days
ICU occupancy proxy = ICU census days / ICU licensed bed days
Estimated average daily census = census days / reported operating days
Estimated unoccupied GAC licensed-bed proxy =
    (GAC licensed bed days - GAC census days) / reported operating days
```

Missing inputs produce null. A zero bed-day denominator produces a null occupancy proxy and a quality flag. Negative values, census above bed-days, or a negative unoccupied-bed proxy are retained as flags; ratios are not clamped. The mean values in the summary are unweighted means among hospitals with valid indicators. For this workbook, GAC occupancy is computable for 84 hospitals and averages 58.2%; ICU occupancy is computable for 80 and averages 67.5%. The source contains two GAC and nine ICU cases where census days exceed licensed bed-days, two ICU zero denominators, and two negative GAC unoccupied-bed proxies. These indicators are historical report-derived proxies, not current occupancy, staffed beds, or operationally available beds. No surge or allocation assumptions are applied.

## Data quality snapshot

For the 87 output hospitals, missing values are: total licensed beds 1; GAC beds 2; medical/surgical, ICU, and burn beds 0 each; total bed-days 1; GAC bed-days 2; GAC census days 3; ICU bed-days 0; ICU census days 5; ED visits 20; ED treatment stations 16; ED admissions 19. The current GeoJSON reports 71 treatment-station values (including 3 explicit zeros) totaling 2,188. Missing stations are not zero. Metadata uses the exact GeoJSON property key `emergency_treatment_stations_dec_31` and is regenerated by the ingestion pipeline. All 87 coordinates pass WGS84 range validation. IDs are unique after consolidation. Annual capacity totals are sums of reported values only (with no imputation); capacity categories overlap and must not be added together.

## Regenerate and consume

From the repository root in PowerShell:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m app.hospital_ingestion
```

This reads the local workbook and writes:

- `data/processed/la_county_hospitals_2025.geojson`
- `data/processed/la_county_hospitals_2025_metadata.json`

The operation is offline and reproducible; FastAPI never opens Excel or makes an HCAI request. `GET /api/hospitals` serves the GeoJSON and `GET /api/hospitals/summary` serves metadata. Missing processed files return HTTP 503. The Next.js map independently fetches the hospital layer; the sidebar independently fetches its summary. Markers are colored by year-end ED classification, can be toggled independently of the population tracts, and open facility details on click.

### Developer walkthrough

1. `hospital_ingestion.py` reads the workbook tabs and validates expected headers.
2. It removes the footer, filters to open, operating Los Angeles GACH reports, parses nullable metrics, and resolves only verified non-overlapping partial-year duplicates.
3. It validates coordinates and calculates transparent historical ratios, flags suspicious records, then writes one GeoJSON Point per facility plus metadata. Missing counts use GeoJSON property names so field availability is auditable.
4. FastAPI serves these files unchanged from read-only routes.
5. `county-map.tsx` fetches the GeoJSON and paints an independent Leaflet point layer; `hospital-summary.tsx` presents persisted network counts. No simulation or patient allocation runs in this data path.
