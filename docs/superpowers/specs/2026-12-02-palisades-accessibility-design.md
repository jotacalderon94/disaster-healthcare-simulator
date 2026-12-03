# Palisades reported road closures: emergency-care accessibility prototype

## Question and scope

Apply a verified subset of CAL FIRE's January 8, 2025, 23:10 PST reported closures to a directed public-driving road graph. Compare the nearest modeled emergency department before and after those restrictions for populated 2020 Census blocks in western Los Angeles. Report additional travel time, changed destinations, newly unreachable origins, and estimated adults with current asthma among affected residents.

The user-approved handover defines the first deliverable as a small, auditable prototype before countywide expansion. Work stays on the requested `doyoung` branch. Existing earthquake functionality remains available. Arbitrary disaster generation, wildfire spread, patient arrivals, staffing, supplies, and support-site optimization are outside this first deliverable.

## Observations and assumptions

- Source: https://www.fire.ca.gov/incidents/2025/1/7/palisades-fire/updates/fb42ddab-8486-4dc5-be48-c6f1144a1647
- Report timestamp: `2025-01-08T23:10:00-08:00`; closure start/end times are unknown.
- Selected restrictions: PCH between Entrada Drive and Malibu Canyon Road; southbound Topanga Canyon at Mulholland Drive; southbound Stunt Road at Mulholland Drive.
- A continuous road closure removes both directions only on the matched named corridor. A directional closure removes only the matched direction at the intersection. Ramps are never replaced with closures of an entire freeway.
- An unresolved location, direction, or empty match is rejected rather than silently applied to nearby roads. Export OSM identifiers and geometries for manual review.
- The network snapshot date and road-speed assumptions are explicit; times are modeled public-car driving times, not measured January 2025 traffic or ambulance response times.
- Population is the 2020 Census usual-residence population, not people present during evacuation. Join P3 adult counts using LOGRECNO, and join PLACES prevalence by tract GEOID. Missing prevalence stays missing and its population is reported.
- PLACES `yjkw-uj5s` metadata identifies the 2025 GIS-friendly release, principally based on 2023 BRFSS. Block asthma counts assume the tract adult prevalence applies uniformly to each block's adults; they are estimates, not patient counts or individual diagnoses.
- HCAI January 1, 2025 ED classification supplies modeled destinations; operation on January 8 and real-time capacity are not established. Unreported ED classification is unknown, not proof of no ED. Report destination coverage and exclusions.
- Do not use the January 21 fire perimeter to claim January 8 fire exposure. Neither the perimeter nor PM2.5 is necessary for the first routing calculation.

## Calculation and outputs

Use the same directed graph, origins, destination set, snap rules, and speeds for baseline and closure cases. Compute minimum travel time to all destinations with reversed multi-source Dijkstra. Preserve one-way restrictions and parallel road segments. Store example baseline/closure routes for inspection. Closing edges cannot shorten travel times.

The 15-minute additional-delay threshold is an adjustable analytical choice, not a clinical threshold. Newly unreachable and baseline-unreachable origins are distinct categories, never finite delays or zeros. Report the study extent, snapping exclusions, missing asthma coverage, and all selected closure mappings.

## Integration

Reuse processed population/hospital artifacts and the existing FastAPI read-only artifact pattern. Add a focused routing module, a reproducible local ingestion CLI, an API endpoint for the generated scenario, and a client-side panel/map overlay. Generate results offline; serving a result never downloads data or reruns routing. Store original downloads under ignored `data/raw/palisades/`, curated closure provenance and reproducible processed results in the repository.

Keep the existing green/neutral dashboard tokens. Lead the new panel with additional-delay population, a visible prototype/study-area label, observed-closure and estimated-result labels, and a table of source restrictions. Map color conveys delay versus newly unreachable origins; links open source evidence and matched roads. Use the existing Leaflet map, native controls, accessible labels, and loading/error/empty states.

## Verification

Hand-check graph fixtures for directionality, alternative routes, destination changes, parallel edges, disconnection, threshold boundaries, missing prevalence, and input validation. Audit real matched road names/IDs and route examples. Check population conservation and nondecreasing travel times in generated results. Run backend tests, frontend lint/typecheck/build, and browser checks when dependencies are available. Existing baseline: 21/24 backend tests pass; three fail because ignored original HCAI/ShakeMap source files are absent.
