# Integrated Healthcare Network Assessment (P0.5)

## Scope

`POST /api/simulations/network-assessment` composes the existing P0.1 medical-demand engine and P0.2 hospital-capacity engine. It compares one medical-demand request against baseline, disrupted, and mitigated hospital configurations. Demand is calculated once and shared by all three scenarios. The endpoint estimates aggregate resource pressure; it does not assign patients to hospitals, simulate movement, queues, admissions, denied care, or clinical outcomes.

The Palisades road-accessibility analysis remains a separate, precomputed geographic-access scenario. It is not an input to, or mathematical component of, this assessment.

## Existing contracts and composition

- Demand reuses `MedicalDemandRequest` and `calculate_medical_demand` from `backend/app/medical_demand.py`. It retains P0.1 modes, geographic allocation, mutually exclusive `ed_only`, `acute_inpatient`, and `critical_inpatient` categories, arrival buckets, validation, population/exposure coverage, and conservation checks.
- Capacity reuses `HospitalCapacityRequest` and `calculate_hospital_capacity` from `backend/app/hospital_capacity.py`. Network intervention fields apply to each hospital; local scalar overrides inherit omitted network fields. Closures combine by logical OR. Reductions are applied before additive surge; closed hospitals receive no surge.
- All scenario arrival bucket IDs, boundaries, proportions, and horizons must exactly match the demand request. ED duration, ED hours, acute LOS, and critical LOS must be the same in all scenarios.
- Baseline disallows interventions. Mitigation must preserve disrupted network and facility closures/reductions and cannot remove additions already present in the disrupted configuration. New resource additions use P0.2 semantics, including per-hospital network additions.

## Mathematical formulation

Let `D[s,b]` be the P0.1 expected count of unique patients in mutually exclusive severity `s` and arrival bucket `b`. The total demand is conserved as `sum(s,b) D[s,b]`; ED treatment use and inpatient bed use are resource requirements for these same patients and are not added to the unique patient total.

### Emergency department

For each bucket `b`, additional initial ED treatment requirements are:

```text
ED_required[b] = D[ed_only,b]
               + f_acute * D[acute_inpatient,b]
               + f_critical * D[critical_inpatient,b]
```

`f_acute` and `f_critical` are configurable fractions in `[0,1]`. Both default to `1.0`, an explicit experimental assumption that every additional patient requires initial ED treatment. Slots are the sum of P0.2 `estimated_additional_service_slots` for hospitals with a known, eligible bucket estimate. P0.2's Basic/Comprehensive receiving policy is reused; other classifications are counted as policy exclusions, not as observed closed departments. Unknown eligible station/visit inputs are omitted from the known sum and counted as unknown capacity.

```text
potential_shortfall[b] = max(0, ED_required[b] - known_additional_slots[b])
pressure[b] = ED_required[b] / known_additional_slots[b]  when known slots > 0
```

When there are no hospitals contributing known slots, capacity, shortfall, and pressure are null. With known zero slots, the shortfall is defined and pressure is null. Partial coverage means the known-only comparison is not a definitive countywide shortage. ED shortfalls are not carried into later buckets.

P0.2 slots are theoretical estimates from reported stations, treatment duration, historical baseline ED demand, and configured operating hours. They are not validated staffed throughput or queue capacity.

### Inpatient beds

P0.1 acute inpatient arrivals contribute to the non-ICU GAC pool; critical inpatient arrivals contribute to ICU. For severity `s`, bucket `b=[a_b,z_b]` with expected arrivals `D[s,b]`, fixed length of stay `L_s`, and time `t`, concurrent additional bed requirement is:

```text
R_s(t) = sum_b D[s,b] * length([a_b,z_b] intersect [t-L_s,t]) / (z_b-a_b)
```

This is the expectation under arrivals uniform within each bucket and a fixed LOS. Requirements are evaluated at bucket boundaries and at LOS-shifted arrival boundaries, which include all piecewise-linear turning points; each output bucket reports start, end, and within-bucket peak requirements. Patients remain in the calculation only while their modeled stay overlaps the simulation horizon. No patient-level schedule is generated.

For each scenario and resource, estimated remaining capacity is calculated hospital by hospital only where both baseline occupied beds and effective post-intervention capacity are known:

```text
scenario_available = max(0, effective_capacity - baseline_estimated_occupied_beds)
known_network_available = sum(scenario_available over known hospitals)
peak_shortfall = max(0, peak_requirement - known_network_available)
peak_pressure = peak_requirement / known_network_available, when known_network_available > 0
```

This carries P0.2's historical occupancy proxy into the scenario capacity estimate; licensed beds are not treated as open beds. Unknown hospital values are not filled with zero. Shortfall comparisons use the known subset and are labeled partial when coverage is incomplete. Potentially displaced baseline patients remain separate and are not added to medical demand. These hypothetical additional requirements do not imply that patients were admitted or occupied beds.

## Scenario comparison semantics

The response reports ED requirements, slots, pressure, and potential shortfall by matching arrival bucket; concurrent non-ICU and ICU requirements by bucket; peak requirements; estimated remaining resources; potential shortfalls; known-resource counts; and demand coverage. It also reports baseline-to-disrupted and mitigated-to-disrupted resource/shortfall changes. A change is emitted only when the compared scenarios have matching known/eligible coverage; otherwise the change is null and marked invalid.

An improvement in aggregate resource estimates does not guarantee that patients can reach those resources, that additions at one location help elsewhere, or that geographic access is adequate. Palisades remains an independent access example.

## Missing data and JSON safety

Existing P0.1 and P0.2 source validation and missingness rules are preserved. ED slots sum only known eligible rows; policy-excluded and unknown hospitals have distinct counts. Bed sums include only hospitals with known occupancy and effective capacity. Every aggregate reports a contributing hospital count and total; a known-only comparison with incomplete reporting is explicitly partial. Zero capacity never causes division by zero. Undefined pressure or wholly unknown comparisons serialize as JSON `null`; non-finite output is rejected.

## Data provenance

- Demand source: `data/processed/la_county_acs2024_population.geojson` (ACS 2020–2024 tract estimates) and, when selected, the existing `data/processed/earthquake_exposure/<event>.json` artifact.
- Capacity source: `data/processed/la_county_hospitals_2025.geojson`, derived from HCAI Final 2025 Hospital Annual Utilization Database.
- Demand formulas, calibration status, exposure coverage, and warnings come from the P0.1 result. Capacity provenance and scenario IDs come from each P0.2 result. The endpoint adds no data downloads or datasets.

## Assumptions and limitations

- Acute and critical arrivals require initial ED treatment at configurable fractions, defaulting to all patients. This is an experimental assumption, not a clinical estimate.
- Within-bucket arrival timing is uniform; inpatient LOS is fixed and severity-specific. P0.1 bucket proportions and severity shares remain caller-defined experimental assumptions unless independently supported.
- ED treatment slots remain P0.2 theoretical service estimates. Annual visits and hospital utilization are historical, not live.
- P0.2's Basic/Comprehensive eligibility rule is used. Standby, unreported, and other ED classifications are excluded from default receiving estimates and reported separately.
- Baseline occupancy is estimated from historical utilization proxies. Available resources are not staffed or real-time capacity.
- No demand is assigned to a hospital; no patient movement, allocation, ED backlog, bed queue, or dynamic occupancy is modeled. ED deficits do not roll over.
- A resource shortfall is a modeled comparison, not observed denied care, a waiting time, an actual queue, mortality, or another clinical outcome.
- Known-only county aggregates may omit hospitals with unknown values; a partial estimate cannot establish a countywide shortage or sufficiency.
- Aggregate resources do not establish geographic accessibility or access for a patient at any location.
- Earthquake exposure is not converted to injuries, damage, closures, or capacity reduction. Network disruption is configured explicitly by the caller.

## Validation and integrated artifact demonstration

The focused tests are in `backend/tests/test_network_assessment.py`. Automated validation completed: **102 backend tests passed**, `python -m pip check` reported no broken requirements, frontend `npm run lint`, `npm run typecheck`, and `npm run build` passed, and `git diff --check` passed. The original scenario and manual Tests A and B below were successfully verified in the browser. This does not constitute a full browser regression or clinical validation.

The route/model was run with the existing Los Angeles County ACS and HCAI artifacts using population-weighted demand of 1,000 unique additional patients (80% ED-only, 17% acute inpatient, 3% critical inpatient); 25% reductions for each capacity type; and mitigated additions of 2 non-ICU beds, 1 ICU bed, and 1 ED station **at each hospital**. ED duration was 4 hours, acute LOS 72 hours, critical LOS 120 hours, and both inpatient ED fractions were 1.0.

| Scenario | Estimated non-ICU beds available (70 known of 87) | Estimated ICU beds available (73 known of 87) | Peak requirements non-ICU / ICU | Peak bed shortfalls non-ICU / ICU |
| --- | ---: | ---: | ---: | ---: |
| Baseline | 6,605.6 | 765.2 | 170 / 30 | 0 / 0 |
| Disrupted | 2,804.8 | 347.1 | 170 / 30 | 0 / 0 |
| Mitigated | 2,920.8 | 406.0 | 170 / 30 | 0 / 0 |

There were 800 ED-only, 170 acute inpatient, and 30 critical inpatient patients. Each ED estimate includes 66 hospitals with known eligible capacity; 21 hospitals are excluded by the P0.2 receiving policy.

| Arrival bucket | ED requirements | Additional slots: baseline / disrupted / mitigated | Potential shortfall: baseline / disrupted / mitigated |
| --- | ---: | ---: | ---: |
| 0–6 h | 400 | 950.5 / 321.5 / 370.5 | 0 / 78.5 / 29.5 |
| 6–12 h | 250 | 950.5 / 321.5 / 370.5 | 0 / 0 / 0 |
| 12–24 h | 200 | 1,901.1 / 643.0 / 741.1 | 0 / 0 / 0 |
| 24–48 h | 150 | 3,802.2 / 1,285.9 / 1,482.1 | 0 / 0 / 0 |

Mitigation reduces the first-bucket modeled shortfall by approximately **62.5%**. Bed and ED resource estimates are historical/scenario-based and do not establish actual operational availability or geographic access.

### Manual browser scenarios

The developer manually reran the Network Assessment feature in the browser and verified:

- **Test A — PASS:** All capacity reductions and mitigation additions were set to zero. Baseline, disrupted, and mitigated resource results were identical.
- **Test B — PASS:** The original disruption was retained and mitigation was increased from one to two additional ED stations per hospital. First six-hour mitigated ED slots increased to **427.1**, modeled shortfall decreased to **0**, and resource pressure decreased to **0.94**. Non-ICU and ICU results remained unchanged.

A transient HTTP 422 occurred during manual testing. The user cleared the browser cache and successfully reran the assessment. The root cause was not established. Full browser regression testing and clinical validation remain outstanding.

These manual results remain experimental aggregate resource comparisons. They are not clinical predictions, observed outcomes, geographically allocated patient flows, or optimized interventions. All missing-data, provenance, temporal, and scientific limitations described above continue to apply.
