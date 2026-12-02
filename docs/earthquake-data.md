# Historical earthquake and ShakeMap data

## Inputs and identity checks

The pipeline reads the local catalog `data/raw/usgs_earthquake_catalog.csv` and the three directories under `data/raw/shakemaps/`. It does not download or modify source files. The supported catalog records and metadata verified against `grid.xml` are:

| Display name | Catalog ID | UTC origin time | Catalog magnitude | Depth | Epicenter (lat, lon) | ShakeMap grid |
| --- | --- | --- | --- | --- | --- | --- |
| Northridge | `ci3144585` | 1994-01-17 12:30:55.390 | 6.70 Mw | 18.202 km | 34.2130, -118.5370 | 422 × 511; nominal 0.0167° |
| Chino Hills | `ci14383980` | 2008-07-29 18:42:15.670 | 5.44 Mw | 15.503 km | 33.9485, -117.7663333 | 217 × 261; nominal 0.0083° |
| Ojai | `ci39645386` | 2023-08-20 21:41:00.970 | 5.08 Mw | 4.84 km | 34.4085, -119.1883333 | 433 × 523; nominal 0.0083° |

The catalog supplies the display name, precise UTC time, magnitude type, magnitude, depth, and epicenter used by the app. ShakeMap event metadata is preserved separately, including its description, rounded values, event ID, contributor, product version, code version, processing time, and status. Small differences are not silently reconciled:

- Chino Hills ShakeMap reports magnitude 5.4 versus catalog 5.44, depth 15.5 versus 15.503 km, and longitude -117.7663 versus -117.7663333.
- Ojai ShakeMap reports magnitude 5.1 versus catalog 5.08, depth 4.8 versus 4.84 km, and longitude -119.1883 versus -119.1883333. Catalog ID `ci39645386` includes the `ci` network prefix; that ShakeMap product stores `39645386` in its XML/event and rupture metadata. The contour file uses the same unprefixed ID.
- ShakeMap event timestamps have whole-second precision, while the catalog includes fractional seconds. Both source timestamps remain available in the result metadata.
- Catalog place text and ShakeMap descriptions are both retained. For example, the catalog calls the Ojai event “7 km SE of Ojai, CA” while ShakeMap reports “6.7 km (4.1 mi) SE of Ojai, CA.”

Differences are checked against rounding tolerances and emitted as data-quality warnings; both source values remain in the event metadata. A ShakeMap ID that cannot be normalized to the selected catalog ID is rejected. Grid coordinates that do not match their declared regular grid are also rejected.

## ShakeMap XML format found in these files

All three XML files use the default namespace `http://earthquake.usgs.gov/eqcenter/shakemap`. `grid_specification` dimensions match the number of rows and columns in `grid_data` exactly:

| Event | Grid samples | MMI range in supplied grid | `grid.xml` bytes | `uncertainty_grid.xml` bytes |
| --- | ---: | ---: | ---: | ---: |
| Northridge | 215,642 | 2.7–8.8 | 12,782,231 | 12,343,554 |
| Chino Hills | 56,637 | 2.7–6.5 | 3,348,820 | 3,249,281 |
| Ojai | 226,459 | 1.0–6.3 | 14,277,984 | 12,994,822 |

Each `grid_field` has a one-based index, name, and unit. The parser looks up `MMI` by its name and uses its declared index; it does not assume that MMI is column 3. In these specific files MMI happens to be index 3, with LON and LAT at indices 1 and 2. This name-based lookup matters because ShakeMap says field ordering can vary. The full field definition list is copied to each processed event’s metadata.

The grid coordinates are regular nodes: longitude increases across each row, latitude decreases by row, and each row has the declared number of nodes. The nominal spacing is rounded in the XML. The processor validates the listed coordinates against the declared extent and nominal interval, then uses the actual adjacent coordinate midpoints for cell edges. No NaN, infinite, or sentinel-like missing values were present in the supplied MMI grids; every MMI sample is finite. The parser treats non-finite MMI samples as missing coverage and rejects finite values outside its valid range. Coordinate samples must always be finite.

The uncertainty grids align with the MMI dimensions and coordinates and contain `STDMMI`, `STDPGA`, `STDPGV`, `STDPSA03`, `STDPSA10`, and `STDPSA30`. All have a `STDMMI` field in linear intensity units; supplied `STDMMI` ranges are 0.48–0.96 (Northridge), 0.45–0.90 (Chino Hills), and 0.37–0.96 (Ojai). Other listed standard errors use the units reported in their XML fields, including natural-log units for PGA/PGV/PSA. Hospital records include bilinearly sampled `STDMMI` when the uncertainty grid is present. These are ShakeMap model standard errors, not confidence intervals for population exposure.

The [USGS ShakeMap XML format description](https://earthquake.usgs.gov/product/shakemap/us100077hw/us/1483060441799/about_formats.html) documents `grid_field` as the mechanism to identify available fields and their ordering, and describes `STDMMI` as intensity standard error in linear intensity units. The [ShakeMap product documentation](https://ghsc.code-pages.usgs.gov/esi/shakemap/docs2020/manual4_0/ug_products.html) describes the available uncertainty grid fields and GIS polygon products.

## Other supplied ShakeMap products

- `intens_cont.json` contains MMI contour isolines. All observed geometries are `MultiLineString`; they are lines, not filled intensity polygons. Its feature property `value` gives line intensity values. This file is inspected for identity and geometry type but never used to calculate area exposure.
- The misspelled source filename `suplementalinf.json` is preserved as supplied. It contains ShakeMap processing/model metadata and is inspected for presence and top-level keys.
- `fault_rupture.json` contains the event origin and rupture features. Its event identity and epicenter are cross-checked with the XML. The rupture itself is not used as an impact polygon.
- `shape.zip` contains MMI, PGA, PGV, and PSA shapefile layers. The inspected `mi.shp`, `pga.shp`, and `pgv.shp` geometries are Polygon or MultiPolygon in EPSG:4326, with value attributes such as `PARAMVALUE`; these are filled GIS products. They are not used as the population exposure source. The XML MMI node grid remains authoritative.

## Coverage findings

Grid node bounds are compared with Los Angeles County and hospital coordinates after reconstructing half-spacing cell edges. Coverage area uses California Albers EPSG:3310 and the processed tract geometries.

| Event | LA County area covered | Tracts partially covered | Fully uncovered tracts | Hospitals covered |
| --- | ---: | ---: | ---: | ---: |
| Northridge | 100.0% | 0 | 0 | 87 / 87 |
| Chino Hills | 93.1% | 9 | 0 | 87 / 87 |
| Ojai | 100.0% | 0 | 0 | 87 / 87 |

Chino Hills has approximately 848.6 km² of county geometry outside valid ShakeMap cells. That area and its estimated residential population remain in the separate outside-coverage totals; they are not classified as MMI below 4.5. All 87 hospital points are within the Chino Hills grid. Coverage refers to spatial extent of valid grid cells, not strength or completeness of observations at each point.

## Rebuild processed scenarios

From the repository root in PowerShell:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m app.earthquake_ingestion
```

The command validates all source products, reads the existing processed population/hospital data, and writes:

- `data/processed/earthquake_scenarios.json` — compact scenario registry and processing metadata.
- `data/processed/earthquake_exposure/ci3144585.json`
- `data/processed/earthquake_exposure/ci14383980.json`
- `data/processed/earthquake_exposure/ci39645386.json`

The API serves the processed results; it does not parse raw XML on request. Raw data remains under ignored `data/raw/` and is not modified.
