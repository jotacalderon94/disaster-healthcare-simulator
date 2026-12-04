"use client";

import { useEffect, useState } from "react";
import { apiUrl } from "@/lib/api";
import { accessNumber as number, type AccessibilityResult } from "@/lib/accessibility";

type Props = {
  result: AccessibilityResult | null;
  onResult: (result: AccessibilityResult) => void;
  threshold: number;
  onThreshold: (value: number) => void;
  selectedGeoid: string | null;
  onSelect: (geoid: string) => void;
};

export default function AccessibilitySimulation({ result, onResult, threshold, onThreshold, selectedGeoid, onSelect }: Props) {
  const [error, setError] = useState(false);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    if (result) return;
    const controller = new AbortController();
    fetch(`${apiUrl}/api/simulations/accessibility/palisades-20250108`, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error(`Accessibility endpoint returned ${response.status}`);
        const data = await response.json() as AccessibilityResult;
        if (data.schema_version !== 1 || !Array.isArray(data.origins?.features) || !Array.isArray(data.closures?.features)) {
          throw new Error("Unsupported accessibility result");
        }
        onResult(data);
      })
      .catch((requestError: unknown) => {
        if (requestError instanceof Error && requestError.name === "AbortError") return;
        setError(true);
      });
    return () => controller.abort();
  }, [result, onResult, reload]);

  if (!result) return (
    <section className="panel-card access-panel" aria-labelledby="access-heading">
      <div className="section-kicker">REPORTED CLOSURES · MODELED ACCESS</div>
      <h2 id="access-heading">Palisades road access</h2>
      {error ? <div role="alert"><p>Included Palisades analysis unavailable. Check the API and processed artifact.</p><button className="run-simulation-button" onClick={() => { setError(false); setReload(reload + 1); }}>Retry analysis</button></div>
        : <p role="status">Loading paired road-network analysis…</p>}
    </section>
  );

  const rows = result.origins.features.map((feature) => feature.properties);
  const delayed = rows.filter((row) => row.delay_minutes !== null && row.delay_minutes >= threshold);
  const delayedPopulation = delayed.reduce((sum, row) => sum + row.population, 0);
  const asthma = delayed.some((row) => row.estimated_adults_with_asthma === null) ? null
    : delayed.reduce((sum, row) => sum + (row.estimated_adults_with_asthma ?? 0), 0);
  const baselineUnreachableBlocks = rows.filter((row) => row.status === "baseline_unreachable").length;
  const examples = result.route_examples;
  const defaultGeoid = examples.find((example) => example.closure)?.geoid ?? examples[0]?.geoid ?? "";
  const selected = rows.find((row) => row.geoid === (selectedGeoid ?? defaultGeoid));
  const hospitalName = (id: string | null) => result.hospitals.features.find((feature) => feature.properties.facility_id === id)?.properties.hospital_name ?? "No route in model";

  return (
    <>
      <section className="panel-card access-panel" aria-labelledby="access-heading">
        <div className="section-kicker">REPORTED CLOSURES · MODELED ACCESS</div>
        <h2 id="access-heading">Palisades road access</h2>
        <p>How could selected road restrictions change modeled routes from western Los Angeles Census blocks?</p>
        <div className="access-context"><strong>Report · Jan 8, 2025, 11:10 pm PST</strong><span>Three selected restrictions on a {result.network.snapshot_at_utc.slice(0, 10)} OSM network. Counterfactual comparison; actual 2025 journeys are unverified.</span></div>
        <p className="access-policy"><strong>Destination policy differs:</strong> this Palisades scenario includes hospitals classified Basic, Standby, or Comprehensive ED. P0.2 capacity treats only Basic and Comprehensive as eligible. The destination sets and results are not directly comparable.</p>
        <label className="access-threshold" htmlFor="delay-threshold">Additional travel time threshold <strong>{threshold} min</strong></label>
        <input id="delay-threshold" type="range" min="1" max="30" step="1" value={threshold} onChange={(event) => onThreshold(Number(event.target.value))} />
        <small>Analysis setting; not a clinical standard. Changing it reclassifies saved routes.</small>
        <div className="access-metrics access-primary-metrics" aria-live="polite" aria-atomic="true">
          <div><span>Residents in newly unreachable modeled blocks</span><strong>{number(result.summary.newly_unreachable_population)}</strong><small>No path in the closure case; baseline path existed.</small></div>
          <div><span>Residents with ≥{threshold} min added modeled travel</span><strong data-testid="delayed-population">{number(delayedPopulation)}</strong><small>Only blocks with a route in both cases.</small></div>
          <div><span>Residents whose nearest modeled ED changes</span><strong>{number(result.summary.changed_hospital_population)}</strong><small>Destination change in the paired route results.</small></div>
          <div><span>Estimated adults with asthma in newly unreachable blocks</span><strong>{number(result.summary.newly_unreachable_estimated_adults_with_asthma)}</strong><small>Among ≥{threshold} min delayed residents: {number(asthma)}. PLACES-based estimate; not ED demand.</small></div>
        </div>
        {delayedPopulation === 0 && <p className="access-empty">No finite detours meet this threshold. Maximum modeled increase: {number(result.summary.max_finite_delay_minutes, 1)} min.</p>}
        <dl className="access-stat-list">
          <div><dt>Estimated adults with asthma in newly unreachable blocks</dt><dd>{number(result.summary.newly_unreachable_estimated_adults_with_asthma)}</dd></div>
          <div><dt>Baseline-unreachable residents (separate connectivity limitation)</dt><dd>{number(result.summary.baseline_unreachable_population)} / {number(baselineUnreachableBlocks)} blocks</dd></div>
        </dl>
        <p className="access-limit">“Unreachable” means no path in this bounded road model. These modeled results do not establish observed loss of healthcare access or real-world deprivation.</p>
      </section>

      <section className="panel-card access-panel" aria-labelledby="route-heading">
        <div className="section-kicker">INSPECT THE COMPARISON</div><h2 id="route-heading">Before &amp; after routes</h2>
        <label className="scenario-select-label" htmlFor="route-example">Sample Census block</label>
        <select className="scenario-select" id="route-example" value={selected?.geoid ?? ""} onChange={(event) => onSelect(event.target.value)}>
          {selected && !examples.some((example) => example.geoid === selected.geoid) && <option value={selected.geoid}>{selected.geoid} · map selection</option>}
          {examples.map((example) => <option key={example.geoid} value={example.geoid}>{example.geoid} · {example.closure ? "detour" : "disconnected"}</option>)}
        </select>
        {selected && <>
          <p>{selected.status === "baseline_unreachable" ? "No baseline path: model connectivity limitation." : selected.status === "newly_unreachable" ? "A baseline path exists; no path remains in the closure case under the modeled restrictions." : `Additional modeled travel: ${number(selected.delay_minutes, 1)} min.`}</p>
          <div className="route-pair">
            <div><strong>Before restrictions</strong><span>{number(selected.baseline_minutes, 1)} modeled minutes</span><small>{hospitalName(selected.baseline_hospital_id)}</small></div>
            <div><strong>After restrictions</strong><span>{number(selected.closure_minutes, 1)} modeled minutes</span><small>{hospitalName(selected.closure_hospital_id)}</small></div>
          </div>
          <p>Travel-time difference: {selected.delay_minutes == null ? "No paired route available" : `${number(selected.delay_minutes, 1)} minutes`}. Destination change: {selected.hospital_changed ? "Yes" : "No or unavailable"}.</p>
          <dl className="access-stat-list">
            <div><dt>2020 usual residents</dt><dd>{number(selected.population)}</dd></div>
          </dl>
          <p>{examples.some((example) => example.geoid === selected.geoid) ? "Map: dashed blue baseline, orange closure-case route. A missing orange route means no model path." : "Block selected on map. Route lines are saved for the 12 examples in this menu."}</p>
        </>}
      </section>

      <section className="panel-card access-panel" aria-labelledby="evidence-heading">
        <div className="section-kicker">OBSERVATIONS, ASSUMPTIONS & ESTIMATES</div><h2 id="evidence-heading">Evidence &amp; coverage</h2>
        <p>{number(result.coverage.analyzed_population)} usual residents across {number(result.coverage.analyzed_block_count)} analyzed blocks; {result.coverage.modeled_hospital_count} modeled ED destinations.</p>
        <p>{number(result.coverage.excluded_population)} residents in {number(result.coverage.excluded_block_count)} blocks were excluded because their road snap exceeded {result.network.max_snap_meters} m. They are separate from {number(result.summary.baseline_unreachable_population)} residents in {number(baselineUnreachableBlocks)} analyzed blocks without a baseline path. Neither group is counted as newly unreachable under the restrictions.</p>
        <small>This is a counterfactual road network analysis, not observed evacuation behavior or actual loss of healthcare access. Residents are 2020 Census usual residents, not counts of people present during evacuation. CDC PLACES 2025 release is used for the asthma estimate; HCAI ED classification is dated Jan 1, 2025.</small>
        <details><summary>Inspect the three road matches</summary>
          {result.closures.features.map(({ properties: closure }) => <div className="access-road" key={closure.id}>
            <strong>{closure.label}</strong><span>{closure.direction} · {closure.directed_segment_count} directed segments</span><p>{closure.mapping_note}</p>
            <a href={`https://www.openstreetmap.org/way/${closure.osm_way_ids[0]}`} target="_blank" rel="noreferrer">Inspect a matched OSM way ↗</a>
          </div>)}
        </details>
        <details><summary>Sources &amp; model assumptions</summary>
          <ul>{result.sources.map((source) => <li key={source.id}><a href={source.url} target="_blank" rel="noreferrer">{source.title} ↗</a><small>{source.classification}</small></li>)}</ul>
          <ul>{result.assumptions.map((assumption) => <li key={assumption}>{assumption}</li>)}</ul>
        </details>
      </section>
    </>
  );
}
