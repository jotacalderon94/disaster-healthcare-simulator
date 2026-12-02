"""Hazard-independent spatial exposure calculations.

Callers provide mutually exclusive classified impact cells in an equal-area
CRS. Earthquake ingestion supplies reconstructed ShakeMap cells; a future fire
ingester can supply perimeter/intensity cells without changing this module.
"""

from __future__ import annotations

from typing import Any

import geopandas as gpd
import numpy as np
import shapely
from shapely import STRtree


AREA_CRS = "EPSG:3310"
POPULATION_FIELD = "population_estimate"
GEOID_FIELD = "GEOID"


class ExposureModelError(ValueError):
    """Raised when input geometries cannot support an auditable calculation."""


def calculate_area_weighted_exposure(
    tracts: gpd.GeoDataFrame,
    impact_cells: np.ndarray,
    impact_class_ids: np.ndarray,
    intensity_classes: list[dict[str, Any]],
) -> dict[str, Any]:
    """Allocate tract population over mutually exclusive projected impact cells.

    Areas are measured from the same full tract geometries and projected cell
    geometries in California Albers. The STRtree queries only cells that
    intersect each tract; this avoids a tract-by-every-grid-cell scan.
    Population outside the union of valid cells is reported separately.
    """
    if tracts.crs is None or str(tracts.crs).upper() != AREA_CRS:
        raise ExposureModelError(f"Tracts must be projected to {AREA_CRS} before area calculations.")
    if len(impact_cells) != len(impact_class_ids):
        raise ExposureModelError("Impact geometries and class identifiers have different lengths.")
    if len(impact_cells) == 0:
        raise ExposureModelError("No valid impact cells are available.")
    if len(intensity_classes) == 0:
        raise ExposureModelError("At least one intensity class is required.")

    class_ids = np.asarray(impact_class_ids, dtype=np.int16)
    if np.any(class_ids < 0) or np.any(class_ids >= len(intensity_classes)):
        raise ExposureModelError("An impact cell refers to an unknown intensity class.")
    cell_areas = np.asarray(shapely.area(impact_cells), dtype=np.float64)
    if np.any(~np.isfinite(cell_areas)) or np.any(cell_areas <= 0):
        raise ExposureModelError("Impact cells must have finite, positive area.")

    tree = STRtree(impact_cells)
    class_count = len(intensity_classes)
    class_population = np.zeros(class_count, dtype=np.float64)
    class_area = np.zeros(class_count, dtype=np.float64)
    tract_results: list[dict[str, Any]] = []
    excluded_population = 0.0
    outside_population = 0.0
    valid_population = 0.0
    total_input_population = 0.0
    repaired_geometry_count = 0
    excluded_geometry_count = 0
    zero_area_tract_count = 0
    numerical_adjustment_count = 0

    for _, row in tracts.iterrows():
        geoid = str(row[GEOID_FIELD])
        raw_population = row[POPULATION_FIELD]
        try:
            population = float(raw_population)
        except (TypeError, ValueError):
            raise ExposureModelError(f"Tract {geoid} has a non-numeric population estimate.") from None
        if not np.isfinite(population) or population < 0:
            raise ExposureModelError(f"Tract {geoid} has an invalid population estimate.")
        total_input_population += population

        geometry = row.geometry
        if geometry is None or geometry.is_empty:
            excluded_population += population
            excluded_geometry_count += 1
            tract_results.append(_excluded_tract_result(geoid, population, class_count, "empty_geometry"))
            continue
        if not geometry.is_valid:
            geometry = shapely.make_valid(geometry)
            repaired_geometry_count += 1
        if geometry.is_empty or geometry.geom_type not in {"Polygon", "MultiPolygon"} or not geometry.is_valid:
            excluded_population += population
            excluded_geometry_count += 1
            tract_results.append(_excluded_tract_result(geoid, population, class_count, "invalid_polygon_geometry"))
            continue

        total_area = float(geometry.area)
        if not np.isfinite(total_area) or total_area <= 0:
            excluded_population += population
            zero_area_tract_count += 1
            tract_results.append(_excluded_tract_result(geoid, population, class_count, "zero_area_geometry"))
            continue

        candidates = tree.query(geometry, predicate="intersects")
        estimates = np.zeros(class_count, dtype=np.float64)
        exposed_areas = np.zeros(class_count, dtype=np.float64)
        covered_area = 0.0
        if len(candidates):
            candidate_cells = impact_cells[candidates]
            intersections = shapely.intersection(candidate_cells, geometry)
            areas = np.asarray(shapely.area(intersections), dtype=np.float64)
            positive = areas > 0
            if np.any(positive):
                exposed_areas = np.bincount(
                    class_ids[candidates[positive]], weights=areas[positive], minlength=class_count
                ).astype(np.float64)
                covered_area = float(exposed_areas.sum())

        tolerance = max(total_area * 1e-9, 1e-4)
        if covered_area > total_area + tolerance:
            raise ExposureModelError(f"Impact cells overlap within tract {geoid}; population would be double-counted.")
        if covered_area > 0 and total_area - covered_area <= tolerance:
            scale = total_area / covered_area
            exposed_areas *= scale
            covered_area = total_area
            numerical_adjustment_count += 1
        elif covered_area > total_area:
            scale = total_area / covered_area
            exposed_areas *= scale
            covered_area = total_area
            numerical_adjustment_count += 1

        estimates = population * exposed_areas / total_area
        uncovered_area = max(total_area - covered_area, 0.0)
        uncovered_estimate = population * uncovered_area / total_area
        class_population += estimates
        class_area += exposed_areas
        outside_population += uncovered_estimate
        valid_population += population
        tract_results.append({
            "geoid": geoid,
            "population_estimate": population,
            "population_by_intensity": estimates.tolist(),
            "population_outside_shakemap_coverage": uncovered_estimate,
            "coverage_fraction": min(covered_area / total_area, 1.0),
            "excluded_population_estimate": 0.0,
            "exclusion_reason": None,
        })

    conserved = float(class_population.sum() + outside_population + excluded_population)
    difference = conserved - total_input_population
    if not np.isclose(conserved, total_input_population, rtol=0, atol=max(1e-5, total_input_population * 1e-10)):
        raise ExposureModelError(
            f"Population conservation failed: allocated {conserved:.9f} of {total_input_population:.9f}."
        )

    by_class = []
    for index, definition in enumerate(intensity_classes):
        by_class.append({
            **definition,
            "estimated_population": float(class_population[index]),
            "area_sq_km": float(class_area[index] / 1_000_000),
        })

    return {
        "total_population_estimate": total_input_population,
        "population_by_intensity": by_class,
        "population_outside_shakemap_coverage": float(outside_population),
        "excluded_population_estimate": float(excluded_population),
        "population_conservation": {
            "input_population": total_input_population,
            "allocated_population": conserved,
            "difference": difference,
            "conserved": True,
        },
        "tract_count": len(tracts),
        "repaired_geometry_count": repaired_geometry_count,
        "excluded_geometry_count": excluded_geometry_count,
        "zero_area_tract_count": zero_area_tract_count,
        "numerical_area_adjustment_count": numerical_adjustment_count,
        "tract_results": tract_results,
    }


def _excluded_tract_result(geoid: str, population: float, class_count: int, reason: str) -> dict[str, Any]:
    return {
        "geoid": geoid,
        "population_estimate": population,
        "population_by_intensity": [0.0] * class_count,
        "population_outside_shakemap_coverage": 0.0,
        "coverage_fraction": None,
        "excluded_population_estimate": population,
        "exclusion_reason": reason,
    }
