# Hospital Capacity Model (P0.2)

## Scope and status

`backend/app/hospital_capacity.py` calculates deterministic hospital-level and network-level capacity estimates from the processed HCAI 2025 hospital layer. The API is `POST /api/simulations/hospital-capacity`. It does not allocate patients, route transport, optimize strategies, or infer earthquake damage. Under the updated P0.3 direction, this remains a separate scenario output that future network-vulnerability analysis may compare with geographic accessibility results.

All estimates are scenario inputs for a planning demonstration. HCAI values are historical reports and licensed snapshots, not current staffed or operational availability.

## Sources and observed fields

The model reads `data/processed/la_county_hospitals_2025.geojson`, generated from HCAI's Final 2025 Hospital Annual Utilization Database (`data/raw/hosp25_util_data_final.xlsx`). The source has a 2025 calendar-year or facility-specific operating period; bed counts and ED treatment stations are year-end snapshots. The source fields are retained in each hospital response as `source_values`.

HCAI's annual utilization instructions define nine bed designations in GAC (lines 1–9), with Intensive Care at line 4, and define the GAC subtotal at line 15 as their sum. The 2025 workbook's Tips tab states there were no changes to the reporting form. Thus ICU is a subset of GAC in this source; the model splits GAC into mutually exclusive non-ICU and ICU resources. See the [HCAI utilization reporting materials](https://reports.siera.hcai.ca.gov/).

Primary fields are:

| GeoJSON source property | Model use |
|---|---|
| `general_acute_care_licensed_beds` | GAC licensed snapshot; includes ICU designations |
| `intensive_care_licensed_beds` | ICU licensed snapshot; subset of GAC |
| `gac_historical_occupancy_proxy` | 2025 GAC census-days / GAC licensed bed-days |
| `icu_historical_occupancy_proxy` | 2025 ICU census-days / ICU licensed bed-days |
| `general_acute_care_census_days`, `intensive_care_census_days` | Source period census-day numerators, retained for audit |
| `general_acute_care_licensed_bed_days`, `intensive_care_licensed_bed_days` | Source period bed-day denominators, retained for audit |
| `emergency_treatment_stations_dec_31` | Reported year-end ED treatment stations |
| `annual_emergency_department_visits`, `reported_operating_days` | Inputs to historical daily ED visit estimate |
| `emergency_department_level_dec_31` | Conservative ED receiving eligibility rule |

Current artifact coverage: 87 facilities; 71 report ED stations (2,188 total, including 3 explicit zeros), 16 are null. The metadata field-key bug was corrected and metadata regenerated; the GeoJSON was unchanged. See [hospital-data.md](hospital-data.md) for ingestion definitions and data-quality details.

CMS affiliation summaries are not read by the capacity calculation. No clinician affiliation is converted to active staff, FTE, staffed beds, or operational throughput.

## Inpatient formulas

The model starts from HCAI's historical occupancy ratios only when the ratio and its underlying bed-days/census-days are valid, nonnegative, and the bed-day denominator is positive. Ratios above 100% are retained in `source_values` but are invalid for baseline availability.

For each hospital:

```text
non_icu_gac_licensed_beds = GAC_licensed_beds - ICU_licensed_beds
baseline_GAC_occupied = GAC_licensed_beds * GAC_historical_occupancy_proxy
baseline_ICU_occupied = ICU_licensed_beds * ICU_historical_occupancy_proxy
baseline_non_icu_occupied = baseline_GAC_occupied - baseline_ICU_occupied
baseline_non_icu_occupancy = baseline_non_icu_occupied / non_icu_gac_licensed_beds
baseline_available = licensed_resource_beds - baseline_occupied
```

The model checks that ICU beds do not exceed GAC, and that derived non-ICU occupied beds are between zero and derived non-ICU licensed beds. If required inputs are missing, invalid, or inconsistent, baseline occupied/available estimates for the affected resource are `null` with flags; the model does not clamp or fill them. A reported zero-bed resource is a known zero only when its bed-days and census-days also explicitly equal zero. An effective licensed capacity may still be known when baseline occupancy is unknown; response fields separate `capacity_status` from `resource_status`.

HCAI includes other GAC designations (medical/surgical, perinatal, pediatric, burn, etc.) in the subtotal. The P0.2 operational pools are only non-ICU GAC and ICU; medical/surgical and burn are not added as extra pools. ICU plus non-ICU capacity conserves the GAC subtotal when both are reported.

## ED throughput and historical baseline

MVP default emergency receiving eligibility is **Basic** or **Comprehensive** year-end ED classification. **Standby** and unreported classifications are unverified and excluded from default emergency allocation. This is a conservative modeling policy, not a clinical dispatch or licensing determination. Other reported values are also treated as unverified.

For known station counts:

```text
estimated baseline visits/day = annual ED visits / reported operating days
theoretical daily service slots = effective stations * ED open hours/day / treatment duration
available hours in bucket = bucket duration * ED open hours/day / 24
theoretical bucket slots = effective stations * available hours in bucket / treatment duration
baseline bucket demand = estimated baseline visits/day * available hours in bucket / ED open hours/day
baseline demand deficit = max(0, baseline bucket demand - theoretical bucket slots)
additional ED service slots = max(0, theoretical bucket slots - baseline bucket demand)
```

ED open hours/day default to 24 and are configurable in the API; the model assumes operating hours and historical baseline demand are uniformly distributed over the day. The default treatment duration is 4 hours. Station count × available time / treatment duration is a **theoretical service-slot estimate**, not a validated or staffed throughput limit. Missing stations or baseline visits remain unknown. A known zero station count produces zero theoretical slots, not missing capacity. Unverified or closed hospitals have zero additional ED capacity for default allocation, although known source station counts and theoretical slots remain visible.

## Time buckets and length of stay

The default horizon and buckets match P0.1:

| Bucket ID | Interval | P0.1 arrival proportion |
|---|---:|---:|
| `0_6_hours` | 0–6 hours | 0.40 |
| `6_12_hours` | 6–12 hours | 0.25 |
| `12_24_hours` | 12–24 hours | 0.20 |
| `24_48_hours` | 24–48 hours | 0.15 |

The API accepts compatible contiguous buckets and a matching horizon. Experimental defaults are **48-hour horizon**, **72-hour acute inpatient length of stay**, and **120-hour critical inpatient length of stay**. ED treatment duration defaults to **4 hours**. These parameters are illustrative, not clinically validated. The response records the bucket order and LOS assumptions but does not reset beds in each bucket or invent patient arrival/discharge schedules. The current P0.3 direction does not use them to simulate individual admission times.

## Disruptions, closure, surge, and displacement

Request `network_intervention` fields apply to every hospital by default. Fields supplied in `hospital_interventions[facility_id]` replace the corresponding network value for that hospital; omitted local fields inherit the network value. A network or local closure closes the facility (logical OR); a local `closed: false` cannot reopen a network-closed facility. Defaults are zero reduction, zero closure, and zero surge.

Capacity reductions are percentages applied to the source/derived resource capacity. Additive non-ICU beds, ICU beds, or ED stations are applied after reduction. A closed hospital has zero effective capacity; surge is ignored for that facility. Capacity interventions do not alter estimated baseline occupancy. Potentially displaced baseline patients are reported separately as the positive excess of baseline occupied beds over effective post-intervention capacity; they are never automatically added to P0.1 demand.

No MMI-based damage probability or earthquake capacity-loss function is used. All disruptions are caller-configured.

## API contract

Request parameters include `time_horizon_hours`, `arrival_distribution`, `ed_treatment_duration_hours`, `acute_inpatient_los_hours`, `critical_inpatient_los_hours`, `ed_available_hours_per_day`, `network_intervention`, and `hospital_interventions`. Extra fields are rejected. Unknown HCAI facility IDs and invalid intervention values return 422. Missing processed hospital data returns 503.

Example:

```json
{
  "ed_treatment_duration_hours": 4,
  "acute_inpatient_los_hours": 72,
  "critical_inpatient_los_hours": 120,
  "network_intervention": {
    "non_icu_gac_capacity_reduction_percent": 10,
    "icu_capacity_reduction_percent": 0,
    "ed_station_capacity_reduction_percent": 15,
    "additional_non_icu_gac_beds": 0,
    "additional_icu_beds": 0,
    "additional_ed_treatment_stations": 0
  },
  "hospital_interventions": {
    "106190243": {"additional_icu_beds": 4, "closed": false}
  }
}
```

Response schema version is `1.0`. `scenario_id` is a stable hash of normalized request parameters. The response contains `parameters_used`, the P0.1-compatible `arrival_distribution`, `hospital_capacity[]` keyed by `facility_id`, `network_totals`, `assumptions_and_warnings`, and `provenance`. Each hospital includes raw HCAI values, ED eligibility and bucket capacity, non-ICU GAC/ICU baseline and effective capacities, availability statuses, interventions, data-quality flags, and potential displacement. Network totals contain sums over known records plus hospital reporting counts and completeness flags; unknown values are not silently converted to zero.

Example response excerpt for PIH Health Downey (`106190243`) from the default scenario:

```json
{
  "schema_version": "1.0",
  "hospital_capacity": [{
    "facility_id": "106190243",
    "emergency_department": {
      "eligible_for_default_emergency_allocation": true,
      "source_treatment_stations": 29,
      "bucket_capacity": [{
        "bucket_id": "0_6_hours",
        "theoretical_service_slots": 43.5,
        "estimated_baseline_demand": 39.8308,
        "baseline_demand_deficit": 0,
        "estimated_additional_service_slots": 3.6692
      }]
    },
    "resources": {
      "non_icu_gac": {"resource_status": "unknown", "capacity_status": "known", "baseline_estimated_available_beds": null},
      "icu": {"resource_status": "unknown", "capacity_status": "known", "baseline_historical_occupancy_ratio": 1.5914, "baseline_estimated_available_beds": null}
    }
  }],
  "network_totals": {
    "hospital_count": 87,
    "emergency_department": {"eligible_hospital_count": 66, "treatment_stations_sum_known": 2188},
    "non_icu_gac": {"baseline_availability_known_hospitals": 70, "availability_complete": false},
    "icu": {"baseline_availability_known_hospitals": 73, "availability_complete": false}
  }
}
```

The example intentionally shows unknown inpatient availability at a hospital with ICU occupancy above 100%; known licensed capacity does not make historical baseline availability valid.

## Limitations and future accessibility analysis

- Licensed snapshots plus historical averages are not contemporaneous operational availability. Baseline occupied-bed estimates combine a year-end snapshot with a 2025 utilization ratio.
- Occupancy above 100%, missing values, zero denominators, and non-ICU derived inconsistencies reduce resource coverage. Network totals are known-value sums with explicit coverage counts, not complete-county capacity where coverage is incomplete.
- ED treatment duration, ED hours, LOS, and uniform within-day baseline traffic are configurable assumptions. The theoretical ED calculation does not model staff, triage, boarding, queues, or resource-specific equipment.
- The model does not use CMS staffing; it cannot estimate staffed beds, active clinicians, or disaster-time staffing.
- The model does not determine patient eligibility by trauma capability, specialty, age, or equipment, and has no travel times.
- The model reports potential displacement, but does not transfer, discharge, or allocate baseline patients.

The updated P0.3A stage builds an independent tract-to-hospital road-time matrix; it does not combine this capacity output with P0.1 demand or allocate people. A later P0.3B network-vulnerability analysis may compare accessibility against HCAI capacity and explicit closure/disruption scenarios. It must preserve the difference between modeled capacity estimates, static free-flow travel times, unknown source coverage, and actual operational conditions.

## Assessment transfer

The **Evaluate network preparedness →** action transfers the last successful Capacity request into Assessment. Capacity reductions and closures become the disrupted scenario; resource additions become mitigation on top of those disruptions. Per-hospital overrides and ED treatment duration/LOS assumptions are retained. The Assessment API contract accepts the full capacity request shape. Importing capacity does not replace Assessment's demand mix or arrival settings; Assessment aligns capacity buckets with its currently configured demand timing and must be run again. Network additions retain P0.2 semantics: an addition is per modeled hospital, not a countywide total.

## Validation

Focused tests live in `backend/tests/test_hospital_capacity.py`; the metadata key regression is in `backend/tests/test_hospital_ingestion.py`. Run the backend suite from `backend/` with:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
