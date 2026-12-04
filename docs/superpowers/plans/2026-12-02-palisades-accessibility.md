# Palisades Accessibility Implementation Plan

> **For agentic workers:** Execute inline with verification checkpoints. The user has requested work on `doyoung`; do not create another branch or worktree.

**Goal:** Calculate and display a small, source-audited Palisades closure scenario and its modeled effect on emergency-department access.

**Architecture:** A directed routing module compares an unchanged baseline graph with a graph excluding curated closure edges. A local ingestion command joins Census adult population, PLACES prevalence, and existing HCAI hospitals, then emits a self-contained result served by FastAPI and rendered in the existing Leaflet dashboard.

**Tech Stack:** Python standard library, existing Shapely/GeoPandas/FastAPI, Next.js/TypeScript/React Leaflet. No new routing dependency.

**Spec:** `docs/superpowers/specs/2026-12-02-palisades-accessibility-design.md`

## Global constraints

- Work on `doyoung`; preserve existing earthquake endpoints and UI.
- Use the January 8 23:10 PST report; observation timestamp is not closure onset.
- Keep observed data, modeling assumptions, and derived estimates distinct.
- Reject unresolved closure matches; preserve directionality and parallel edges.
- Distinguish baseline unreachable, newly unreachable, snap exclusions, and missing prevalence.
- No January 21 boundary presented as January 8 exposure; no live-capacity or ambulance-time claims.

## Task 1: Directed routing and hand-checked behavior

Files: create `backend/app/road_accessibility.py`, `backend/tests/test_road_accessibility.py`.

- [x] Write graph fixtures with literal expected durations, destinations, and blocked directions; run them before implementation.
- [x] Implement OSM graph parsing, speed/length validation, multi-source routing, route extraction, and origin comparisons using `heapq` and existing geometry utilities.
- [x] Verify closure monotonicity, one-way roads, unreachable handling, parallel edges, and nullable asthma estimates.

## Task 2: Auditable real scenario and ingestion

Files: create `backend/app/palisades_ingestion.py`, `data/scenarios/palisades_20250108.json`, `data/processed/palisades_accessibility.json`, `docs/palisades-accessibility.md`.

- [x] Save original source downloads to ignored `data/raw/palisades/`; include metadata, report URL/time, network snapshot and checksums.
- [x] Parse Census geography/adult counts and PLACES prevalence; validate IDs and population counts.
- [x] Match and inspect the selected road restrictions, record exact directed OSM segments, and reject empty/ambiguous matches.
- [x] Compute paired routes for populated origins; report coverage and exclusions, representative route geometries, conservation, and nonnegative deltas.
- [x] Document actual results and the precise reproduction command; mark unverified historical ED availability.

## Task 3: Read-only API and existing dashboard

Files: create `backend/app/api/routes/accessibility.py`, `frontend/src/lib/accessibility.ts`, `frontend/src/components/accessibility-simulation.tsx`; modify `backend/app/api/router.py`, `frontend/src/components/dashboard.tsx`, `frontend/src/components/county-map.tsx`, `frontend/src/app/globals.css`, `README.md`.

- [x] Test valid artifact responses and unavailable/corrupt artifacts, then implement the route following existing read-only endpoints.
- [x] Add a scenario panel with adjustable delay threshold, actual source/mapping audit, and clear model labels.
- [x] Render closure segments, affected origins, modeled destinations, and selected before/after routes in Leaflet.
- [x] Run relevant backend tests and frontend lint/typecheck/build; record exact outcomes in the data documentation.
- [x] Verify desktop/mobile layout and actual control behavior in a browser. Production build and Chromium checks passed after permissions changed and the previous Next cache was preserved/cleared. See `tests/playwright_accessibility.py` and the verification section in the data documentation.
- [x] Report exact checks, measured results, missing raw-source baseline checks, and remaining limits.
