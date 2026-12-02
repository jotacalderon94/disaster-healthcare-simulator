# Population layer data notes

## Sources and reporting period

- **Population estimates:** U.S. Census Bureau, 2024 American Community Survey (ACS) 5-Year Estimates, table B01003, variable `B01003_001E` (total population estimate). The five-year reporting period is 2020–2024.
- **Geometries and land area:** 2024 Census TIGER/Line California census tract shapefile, supplied locally as `data/raw/tl_2024_06_tract.zip`. The archive is read in place and is not modified.
- **Geographic scope:** California state FIPS `06`, Los Angeles County FIPS `037`, census tract geography. Tract GEOIDs are 11-character strings assembled as state (2) + county (3) + tract (6), preserving leading zeros.
- **Official sources:** [2024 ACS API](https://api.census.gov/data/2024/acs/acs5) · [2024 TIGER/Line files](https://www.census.gov/geographies/mapping-files/time-series/geo/tiger-line-file.2024.html)

## Processing and outputs

Run the ingestion process manually from `backend/` with `python -m app.data_ingestion`. It reads the local TIGER ZIP with GeoPandas, selects rows whose state and county codes are `06` and `037`, and requests the tract estimates and the corresponding county estimate from the Census API. The API key is read from the process environment or `backend/.env`; it is passed only to the backend request and is not included in output files or logs.

The supplied archive was verified to contain the shapefile sidecars (`.shp`, `.shx`, `.dbf`, `.prj`, and `.cpg`) and 9,129 California tract features in EPSG:4269. Its verified schema includes string fields `STATEFP`, `COUNTYFP`, `TRACTCE`, `GEOID`, `GEOIDFQ`, and `NAME`, integer square-meter area fields `ALAND` and `AWATER`, plus tract attributes and geometry. The Los Angeles filter selected 2,498 rows before joining.

The TIGER `ALAND` field is in square meters and is converted to square kilometers by dividing by 1,000,000. Tract population density is the ACS population estimate divided by land area in square kilometers. A zero-land-area tract receives a null density; missing population estimates are treated as a validation failure and are never replaced with zero. Geometries are converted from the shapefile CRS (EPSG:4269) to EPSG:4326 for Leaflet.

The script writes:

- `data/processed/la_county_acs2024_population.geojson` — tract geometries with `GEOID`, `NAME`, `NAMELSAD`, `population_estimate`, `land_area_sq_km`, and `population_density_per_sq_km` properties.
- `data/processed/la_county_acs2024_population_metadata.json` — source and vintage, aggregate statistics, county-to-tract comparison, and quality counts.

The FastAPI endpoints serve these processed artifacts. Frontend requests do not call the Census API.

## Known limitations

- ACS values are statistical estimates for a five-year period, not exact or real-time population counts. Tract boundaries are statistical areas and do not imply precise population distribution inside a tract.
- ACS estimates have sampling error; this MVP retrieves the estimate variable but not its margin of error.
- Density uses TIGER land area and excludes water area. It is a tract-wide average and does not represent population distribution within a tract.
- Three included tracts have zero land area, so their density is null and they are shown as no-data areas in the map legend.
- This layer contains no hospital locations, current incident perimeters, evacuation information, or simulation results.

## Attribution

The application displays the required notice: “This product uses the Census Bureau Data API but is not endorsed or certified by the Census Bureau.”
