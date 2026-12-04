# Medical Demand Model (P0.1)

## Scope

`backend/app/medical_demand.py` calculates deterministic, expected fractional patient counts by Los Angeles County Census tract, severity category, and arrival interval. It consumes the existing ACS tract GeoJSON and (for earthquake-weighted distribution) the stored `population_exposure.tract_results` from an existing earthquake artifact. It does not redo geometric overlays, use hospital staffing/capacity, choose a hospital, route patients, or simulate individuals.

The endpoint is `POST /api/simulations/medical-demand`. The schemas are implemented by `MedicalDemandRequest`, `HistoricalReference`, `ArrivalBucket`, and `MedicalDemandResponse`. Extra request/response properties are rejected, and response vectors/conservation totals are validated before returning. Invalid shapes/ranges return FastAPI validation errors (422); unknown event IDs return 404; absent or inconsistent processed files return 503; a positive demand with zero weighted risk returns 422.

## Request contract

Common optional configuration is accepted in either mode:

- `geographic_distribution`: `earthquake_exposure_weighted` or `population_weighted`.
- `severity_distribution`: proportions for exactly `ed_only`, `acute_inpatient`, and `critical_inpatient`; finite, nonnegative, and sum to 1 within `1e-9`.
- `arrival_distribution`: ordered `bucket_id`, `start_hour`, `end_hour`, `proportion` records. Intervals must be contiguous, non-overlapping, cover `[0, time_horizon_hours]`, and proportions sum to 1 within `1e-9`.
- `time_horizon_hours`: default 48. Any alternate horizon requires a supplied compatible arrival distribution.
- `intensity_weights`: finite, nonnegative weights for all six existing MMI bin IDs. These are ignored for population-weighted allocation.

`custom_stress_test` requires `total_patients`, interpreted as **additional patients already seeking healthcare**. It cannot use a care-seeking fraction or historical multiplier. Population weighting needs no event. Earthquake weighting requires a supported `event_id`.

`historical_reference` requires a target `event_id` and an explicit `historical_reference` object containing `reference_value_patients`, `demand_basis`, `source_reference`, `reference_event_id`, `geographic_coverage`, `observation_period`, `outcome_measured`, non-empty `known_limitations`, and `verified`. The basis is either `people_needing_medical_attention` or `patients_seeking_care`. A care-seeking fraction in `[0,1]` is required only for people needing care. It is rejected when the reference already counts care-seeking patients. The optional `demand_multiplier` applies after relative-exposure scaling; `scale_by_relative_exposure` compares target to reference earthquake weighted population exposure.

No verified historical countywide medical-demand reference is included in this repository. An unverified supplied reference produces `calibration_status: assumption_based_unverified_reference`; the service does not invent or supply a countywide total. If a caller marks a source verified, the result calls it caller-attested and warns that the service has not independently checked that claim.

## Calculation

The earthquake artifacts define the six bins below, and demand reuses each tract's corresponding `population_by_intensity` values:

| Existing bin ID | Existing range label | Default experimental relative weight |
| --- | --- | ---: |
| `mmi_below_4_5` | Below 4.5 | 0 |
| `mmi_4_5_to_5_5` | 4.5 to below 5.5 | 1 |
| `mmi_5_5_to_6_5` | 5.5 to below 6.5 | 2 |
| `mmi_6_5_to_7_5` | 6.5 to below 7.5 | 5 |
| `mmi_7_5_to_8_5` | 7.5 to below 8.5 | 15 |
| `mmi_8_5_and_above` | 8.5 and above | 40 |

The weights are a configurable mapping of the requested below-V, V, VI, VII, VIII, and IX+ experiments onto the existing 4.5-wide bins. Because the artifact bins do not exactly match integer MMI categories, this mapping is approximate. These values are experimental relative scores, **not scientifically validated injury probabilities**.

For earthquake-weighted mode, the observed tract risk score and allocation are:

```text
R_t = sum(population_by_intensity[t][i] * intensity_weight[i])
D_t = total_estimated_healthcare_demand * R_t / sum(R_j)
```

`population_outside_shakemap_coverage` is not assigned an MMI weight and is not interpreted as zero exposure. When coverage is incomplete, the response reports the population and area coverage and states that tract allocations are conditional on valid observed weighted exposure; demand in unknown areas is not estimated. Positive demand with no known positive weighted score is an error; there is no uniform fallback. Zero demand with zero risk is valid and returns zero in each tract.

Population-weighted mode uses `population_estimate` as the tract weight and does not need an earthquake artifact. Both modes conserve the modeled healthcare demand across tract, severity, arrival, and joint severity-arrival totals within floating-point precision.

For `historical_reference`, before severity and time allocation:

```text
scaled reference = reference_value_patients
                   * relative_exposure_ratio (or 1 when disabled)
                   * demand_multiplier
```

If the reference measures people needing care, this scaled need is multiplied once by `care_seeking_fraction`. If it already measures patients seeking care, no fraction is applied. When exposure scaling is enabled, the ratio is `target weighted population exposure / reference weighted population exposure`; a zero reference score is rejected. This cross-earthquake scaling is an **unvalidated modeling assumption**, and incomplete coverage can affect both scores.

## Severity, time, and resources

Default mutually exclusive patient categories are `ed_only: 0.80`, `acute_inpatient: 0.17`, and `critical_inpatient: 0.03`. These are synthetic scenario assumptions, not clinically validated earthquake injury distributions. Acute and critical inpatient patients remain unique patients and may also require ED resources; patient counts do not imply additive or mutually exclusive resource use.

The default 48-hour arrival distribution is 0–6 hours (0.40), 6–12 (0.25), 12–24 (0.20), and 24–48 (0.15). These proportions are illustrative assumptions. The same arrival distribution is applied independently across severity categories; different severity-specific arrival curves are not modeled in P0.1.

Expected fractional counts are retained in the API response. The frontend rounds only when presenting values. No random sampling or individual patient agents are implemented.

## Response

The response includes scenario and event metadata; calibration and demand-basis labels; `total_estimated_medical_demand` (patients seeking care); optional `total_estimated_medical_need`; totals by severity, arrival bucket, and their cross-product; and one `demand_by_tract` row per ACS `GEOID`. Each tract carries its `population_estimate`, observed weighted score (null in population mode), exposure coverage fraction, outside-coverage population, total demand, demand by severity, by arrival bucket, and a flattened severity-major joint array. The corresponding orders are provided in `severity_category_order` and `arrival_bucket_order`.

The response also includes input parameters, caller-supplied historical reference metadata when relevant, coverage and missing-data information, conservation totals, and assumption/warning strings. Per-tract `exposure_status` distinguishes covered, partially covered, outside-coverage/unknown, excluded-geometry, and population-weighted/not-applicable tracts. Demand results are not hospital assignments or capacity estimates.

## Frontend

The dashboard's Medical Demand panel provides historical-reference and custom stress-test modes, distribution strategy, event selection when needed, user-supplied reference metadata, severity proportions, arrival shares, and advanced MMI weights. An unverified historical reference is always sent as unverified by the UI. Results include severity/time summaries and limitations. The map has a toggleable tract demand layer for the latest result; colors show expected patients per tract and are a presentation aid only.

The **Use this demand scenario in Assessment →** action transfers the exact request from the last successful custom stress-test run, including patient count, geographic distribution, event and experimental intensity weights when applicable, severity, arrival proportions, and horizon. Assessment retains its capacity settings and must be run again. Historical-reference configurations are not transferred because Assessment's current controls do not represent their full reference, multiplier, care-seeking, and exposure-scaling configuration; the UI explains this and prevents a partial import.

## Validation

Automated deterministic tests live in `backend/tests/test_medical_demand.py`. They cover both distribution strategies, conservation, zero demand/risk, input validation, missing/incomplete data, optional scaling, care-seeking semantics, and repeatability. Run all backend tests from `backend/` using `python -m unittest discover -s tests -v`.
