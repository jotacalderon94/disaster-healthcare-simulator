"""Ingest the HCAI 2025 Hospital Annual Utilization workbook.

Run manually from ``backend`` with ``python -m app.hospital_ingestion``. This
module creates the processed point layer; FastAPI serves that saved artifact
and never opens the source workbook during a request.
"""

from __future__ import annotations

import json
import logging
import math
import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

LOGGER = logging.getLogger("hospital_ingestion")
ROOT_DIR = Path(__file__).resolve().parents[2]
SOURCE_WORKBOOK_PATH = ROOT_DIR / "data" / "raw" / "hosp25_util_data_final.xlsx"
PROCESSED_DIR = ROOT_DIR / "data" / "processed"
HOSPITAL_GEOJSON_PATH = PROCESSED_DIR / "la_county_hospitals_2025.geojson"
HOSPITAL_METADATA_PATH = PROCESSED_DIR / "la_county_hospitals_2025_metadata.json"
REPORTING_YEAR = 2025
HCAI_EXTRACT_DATE = "2026-10-01"
REQUIRED_SHEETS = {"Tips", "Page 1-6", "NonResp 1-6"}
COUNTY_NAME = "los angeles"
GENERAL_ACUTE_CATEGORY = "general acute care hospital"
OPEN_STATUS = "open"
OPERATED_VALUE = "yes"

# These fields are reported for a period and must be summed only after verifying
# that duplicate reporting periods do not overlap.
ANNUAL_SUM_FIELDS = (
    "TOT_LIC_BED_DAYS",
    "GAC_SUBTOT_LIC_BED_DAYS",
    "IC_LIC_BED_DAYS",
    "GAC_SUBTOT_CEN_DAYS",
    "IC_CEN_DAYS",
    "ER_TRAFFIC_TOT",
    "EMS_VISITS_NON_URGENT_TOT",
    "EMS_VISITS_URGENT_TOT",
    "EMS_VISITS_MODERATE_TOT",
    "EMS_VISITS_SEVERE_TOT",
    "EMS_VISITS_CRITICAL_TOT",
    "ADMITTED_FROM_EMER_DEPT_TOT",
)

# These are year-end snapshots (or facility descriptors); keep the row with the
# latest operation-period end date rather than adding or averaging snapshots.
SNAPSHOT_FIELDS = (
    "FAC_NAME",
    "FAC_STR_ADDR",
    "FAC_CITY",
    "LONGITUDE",
    "LATITUDE",
    "LICENSE_STATUS",
    "LIC_CAT",
    "FACILITY_LEVEL",
    "TRAUMA_CTR",
    "EMSA_TRAUMA_DESIGNATION",
    "EMSA_TRAUMA_DESIGNATION_PEDIATRIC",
    "LIC_ED_LEV_BEGIN",
    "LIC_ED_LEV_END",
    "TOT_LIC_BEDS",
    "GAC_SUBTOT_LIC_BEDS",
    "MED_SURG_LIC_BEDS",
    "IC_LIC_BEDS",
    "BURN_LIC_BEDS",
    "EMER_MED_TREAT_STATIONS_ON_1231",
)

NUMERIC_FIELDS = (
    "LONGITUDE",
    "LATITUDE",
    "TOT_LIC_BEDS",
    "GAC_SUBTOT_LIC_BEDS",
    "MED_SURG_LIC_BEDS",
    "IC_LIC_BEDS",
    "BURN_LIC_BEDS",
    *ANNUAL_SUM_FIELDS,
    "EMER_MED_TREAT_STATIONS_ON_1231",
)

IMPORTANT_MISSING_FIELDS = {
    "total_licensed_beds": "TOT_LIC_BEDS",
    "general_acute_care_licensed_beds": "GAC_SUBTOT_LIC_BEDS",
    "medical_surgical_licensed_beds": "MED_SURG_LIC_BEDS",
    "intensive_care_licensed_beds": "IC_LIC_BEDS",
    "burn_care_licensed_beds": "BURN_LIC_BEDS",
    "general_acute_care_licensed_bed_days": "GAC_SUBTOT_LIC_BED_DAYS",
    "general_acute_care_census_days": "GAC_SUBTOT_CEN_DAYS",
    "intensive_care_licensed_bed_days": "IC_LIC_BED_DAYS",
    "intensive_care_census_days": "IC_CEN_DAYS",
    "annual_emergency_department_visits": "ER_TRAFFIC_TOT",
    "emergency_treatment_stations_dec_31": "EMER_MED_TREAT_STATIONS_ON_1231",
    "admissions_from_emergency_department": "ADMITTED_FROM_EMER_DEPT_TOT",
}

SEVERITY_FIELDS = {
    "non_urgent": "EMS_VISITS_NON_URGENT_TOT",
    "urgent": "EMS_VISITS_URGENT_TOT",
    "moderate": "EMS_VISITS_MODERATE_TOT",
    "severe": "EMS_VISITS_SEVERE_TOT",
    "critical": "EMS_VISITS_CRITICAL_TOT",
}

SUPPRESSED_MARKERS = {"*", "**", "***", "suppressed", "masked"}


class HospitalIngestionError(RuntimeError):
    """Raised when the workbook or required hospital data fail validation."""


class HospitalDataQualityError(HospitalIngestionError):
    """Raised when records cannot safely be filtered or consolidated."""


def _clean_text(value: Any) -> str | None:
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    return text or None


def _normalized_category(value: Any) -> str:
    return (_clean_text(value) or "").casefold()


def parse_optional_number(
    value: Any,
    *,
    source_field: str,
    suppressed_counts: Counter[str] | None = None,
) -> int | float | None:
    """Parse a source number while preserving blanks and explicit suppression."""
    if value is None or pd.isna(value):
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.casefold() in SUPPRESSED_MARKERS:
            if suppressed_counts is not None:
                suppressed_counts[source_field] += 1
            return None
        text = text.replace(",", "")
    else:
        text = value
    try:
        result = float(text)
    except (TypeError, ValueError):
        raise HospitalDataQualityError(
            f"Unexpected non-numeric value in source field {source_field}."
        ) from None
    if not math.isfinite(result):
        raise HospitalDataQualityError(
            f"Non-finite value in source field {source_field}."
        )
    if result.is_integer():
        return int(result)
    return result


def validate_coordinates(longitude: Any, latitude: Any) -> tuple[float, float]:
    """Validate WGS84 longitude/latitude and return ``(longitude, latitude)``."""
    lon = parse_optional_number(longitude, source_field="LONGITUDE")
    lat = parse_optional_number(latitude, source_field="LATITUDE")
    if lon is None or lat is None:
        raise HospitalDataQualityError("Hospital has missing longitude or latitude.")
    lon_float, lat_float = float(lon), float(lat)
    if not (-180 <= lon_float <= 180 and -90 <= lat_float <= 90):
        raise HospitalDataQualityError("Hospital coordinates are outside WGS84 ranges.")
    return lon_float, lat_float


def calculate_utilization_indicators(
    *,
    gac_bed_days: int | float | None,
    gac_census_days: int | float | None,
    icu_bed_days: int | float | None,
    icu_census_days: int | float | None,
    operating_days: int | None,
) -> tuple[dict[str, float | None], list[str]]:
    """Calculate historical proxies without imputing or clamping source values."""
    flags: list[str] = []

    def occupancy(bed_days: int | float | None, census_days: int | float | None, prefix: str):
        if bed_days is None or census_days is None:
            flags.append(f"{prefix}_occupancy_inputs_missing")
            return None
        if bed_days < 0 or census_days < 0:
            flags.append(f"{prefix}_negative_utilization_input")
            return None
        if bed_days == 0:
            flags.append(f"{prefix}_zero_licensed_bed_days")
            if census_days > 0:
                flags.append(f"{prefix}_census_without_licensed_bed_days")
            return None
        ratio = float(census_days) / float(bed_days)
        if ratio > 1:
            flags.append(f"{prefix}_census_exceeds_licensed_bed_days")
        return ratio

    gac_occupancy = occupancy(gac_bed_days, gac_census_days, "gac")
    icu_occupancy = occupancy(icu_bed_days, icu_census_days, "icu")
    if operating_days is None or operating_days <= 0:
        flags.append("operating_days_missing_or_zero")
        gac_adc = icu_adc = gac_unoccupied = None
    else:
        gac_adc = (
            float(gac_census_days) / operating_days
            if gac_census_days is not None else None
        )
        icu_adc = (
            float(icu_census_days) / operating_days
            if icu_census_days is not None else None
        )
        if gac_census_days is not None and gac_census_days < 0:
            flags.append("gac_negative_census_days")
        if icu_census_days is not None and icu_census_days < 0:
            flags.append("icu_negative_census_days")
        gac_unoccupied = (
            (float(gac_bed_days) - float(gac_census_days)) / operating_days
            if gac_bed_days is not None and gac_census_days is not None else None
        )
        if gac_unoccupied is not None and gac_unoccupied < 0:
            flags.append("gac_negative_unoccupied_bed_proxy")

    return {
        "gac_historical_occupancy_proxy": gac_occupancy,
        "icu_historical_occupancy_proxy": icu_occupancy,
        "gac_estimated_average_daily_census": gac_adc,
        "icu_estimated_average_daily_census": icu_adc,
        "gac_estimated_average_unoccupied_licensed_beds_proxy": gac_unoccupied,
    }, sorted(set(flags))


def classify_emergency_receiving(ed_level_at_year_end: Any) -> tuple[bool, str]:
    """Treat a reported year-end HCAI licensed ED level as verified eligibility.

    A blank level is not upgraded to eligible based on capacity or missing ED
    totals; it is retained as unverified and still included in the map layer.
    """
    level = _clean_text(ed_level_at_year_end)
    if level:
        return True, "eligible_year_end_ed_level_reported"
    return False, "not_verified_no_year_end_ed_level_reported"


def _parse_period_date(value: Any) -> date | None:
    if value is None or pd.isna(value):
        return None
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed.date()


def _load_sheet(workbook_path: Path, sheet_name: str) -> pd.DataFrame:
    try:
        frame = pd.read_excel(
            workbook_path,
            sheet_name=sheet_name,
            header=0,
            skiprows=[1, 2, 3, 4],
            dtype={"FAC_NO": "string"},
            keep_default_na=False,
            na_values=[""],
            engine="openpyxl",
        )
    except Exception as exc:
        raise HospitalIngestionError(
            f"Unable to read worksheet {sheet_name!r} ({type(exc).__name__})."
        ) from None
    if "FAC_NO" not in frame.columns:
        raise HospitalDataQualityError(f"Worksheet {sheet_name!r} has no FAC_NO column.")
    frame["FAC_NO"] = frame["FAC_NO"].astype("string").str.strip()
    frame.loc[frame["FAC_NO"].eq(""), "FAC_NO"] = pd.NA
    return frame


def read_hospital_source(path: Path = SOURCE_WORKBOOK_PATH) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Read the three documented workbook tabs and validate expected schema."""
    if not path.is_file():
        raise HospitalIngestionError(f"HCAI source workbook not found: {path}")
    try:
        with pd.ExcelFile(path, engine="openpyxl") as excel:
            missing_sheets = sorted(REQUIRED_SHEETS - set(excel.sheet_names))
            if missing_sheets:
                raise HospitalDataQualityError(
                    "Workbook is missing required worksheets: " + ", ".join(missing_sheets)
                )
            # The Tips tab is read as documentation rather than as data rows.
            tips = pd.read_excel(excel, sheet_name="Tips", header=None, nrows=39)
            main = _load_sheet(path, "Page 1-6")
            nonrespondents = _load_sheet(path, "NonResp 1-6")
    except HospitalIngestionError:
        raise
    except Exception as exc:
        raise HospitalIngestionError(
            f"Unable to inspect HCAI workbook ({type(exc).__name__})."
        ) from None

    required_columns = {
        "FAC_NO", "FAC_NAME", "FAC_STR_ADDR", "FAC_CITY", "FAC_OPERATED_THIS_YR",
        "FAC_OP_PER_BEGIN_DT", "FAC_OP_PER_END_DT", "LICENSE_STATUS", "FACILITY_LEVEL",
        "TRAUMA_CTR", "LONGITUDE", "LATITUDE", "COUNTY", "LIC_CAT", "PRIN_SERVICE_TYPE",
        "TOT_LIC_BEDS", "GAC_SUBTOT_LIC_BEDS", "MED_SURG_LIC_BEDS", "IC_LIC_BEDS",
        "BURN_LIC_BEDS", *ANNUAL_SUM_FIELDS, "LIC_ED_LEV_BEGIN", "LIC_ED_LEV_END",
        "EMER_MED_TREAT_STATIONS_ON_1231", "EMSA_TRAUMA_DESIGNATION",
        "EMSA_TRAUMA_DESIGNATION_PEDIATRIC",
    }
    for label, frame in (("Page 1-6", main), ("NonResp 1-6", nonrespondents)):
        missing = sorted(required_columns - set(frame.columns))
        if missing:
            raise HospitalDataQualityError(
                f"Worksheet {label!r} is missing required source columns: " + ", ".join(missing)
            )

    footer_rows_main = int(main["FAC_NO"].isna().sum())
    footer_rows_nonrespondent = int(nonrespondents["FAC_NO"].isna().sum())
    main = main.dropna(subset=["FAC_NO"]).copy()
    nonrespondents = nonrespondents.dropna(subset=["FAC_NO"]).copy()
    main["FAC_NO"] = main["FAC_NO"].astype(str)
    nonrespondents["FAC_NO"] = nonrespondents["FAC_NO"].astype(str)

    workbook_info = {
        "sheet_names": ["Tips", "Page 1-6", "NonResp 1-6"],
        "tips_rows_read": len(tips),
        "page_1_6_data_rows": len(main),
        "page_1_6_footer_or_blank_id_rows": footer_rows_main,
        "nonrespondent_data_rows": len(nonrespondents),
        "nonrespondent_footer_or_blank_id_rows": footer_rows_nonrespondent,
        "page_1_6_column_count": len(_load_sheet(path, "Page 1-6").columns),
    }
    return main, nonrespondents, workbook_info


def _filter_reporting_rows(main: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    counts = {"source_rows": len(main)}
    county_mask = main["COUNTY"].map(_normalized_category).eq(COUNTY_NAME)
    county = main.loc[county_mask].copy()
    counts["los_angeles_county_rows"] = len(county)

    gac_mask = county["LIC_CAT"].map(_normalized_category).eq(GENERAL_ACUTE_CATEGORY)
    gac = county.loc[gac_mask].copy()
    counts["general_acute_care_rows"] = len(gac)

    open_mask = gac["LICENSE_STATUS"].map(_normalized_category).eq(OPEN_STATUS)
    opened = gac.loc[open_mask].copy()
    counts["open_license_rows"] = len(opened)

    operated_mask = opened["FAC_OPERATED_THIS_YR"].map(_normalized_category).eq(OPERATED_VALUE)
    operated = opened.loc[operated_mask].copy()
    counts["reported_operating_during_2025_rows"] = len(operated)
    counts["target_unique_facilities_before_consolidation"] = int(operated["FAC_NO"].nunique())
    return operated, counts


def _normalize_numeric_source_fields(
    records: pd.DataFrame, suppressed_counts: Counter[str]
) -> pd.DataFrame:
    normalized = records.copy()
    for source_field in NUMERIC_FIELDS:
        normalized[source_field] = [
            parse_optional_number(value, source_field=source_field, suppressed_counts=suppressed_counts)
            for value in normalized[source_field]
        ]
    return normalized


def _reported_periods(group: pd.DataFrame, facility_id: str) -> list[tuple[date, date]]:
    periods: list[tuple[date, date]] = []
    for _, row in group.iterrows():
        start = _parse_period_date(row["FAC_OP_PER_BEGIN_DT"])
        end = _parse_period_date(row["FAC_OP_PER_END_DT"])
        if start is None or end is None:
            raise HospitalDataQualityError(
                f"Duplicate FAC_NO {facility_id} has a missing reporting-period boundary."
            )
        if start > end or start.year != REPORTING_YEAR or end.year != REPORTING_YEAR:
            raise HospitalDataQualityError(
                f"Duplicate FAC_NO {facility_id} has an invalid 2025 reporting period."
            )
        periods.append((start, end))
    periods.sort(key=lambda period: (period[0], period[1]))
    for previous, current in zip(periods, periods[1:]):
        if current[0] <= previous[1]:
            raise HospitalDataQualityError(
                f"Duplicate FAC_NO {facility_id} has overlapping reporting periods; refusing to sum."
            )
    return periods


def consolidate_reporting_periods(records: pd.DataFrame) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Consolidate verified non-overlapping partial-year facility reports.

    Period totals are summed only when every segment reports that metric. All
    snapshots and descriptors are taken from the segment with the latest end
    date. Duplicate groups with overlapping or invalid periods fail closed.
    """
    consolidated_rows: list[dict[str, Any]] = []
    duplicate_audit: list[dict[str, Any]] = []
    for facility_id, group in records.groupby("FAC_NO", sort=True, dropna=False):
        facility_id = str(facility_id)
        periods = _reported_periods(group, facility_id) if len(group) > 1 else []
        indexed_rows = list(group.iterrows())
        if len(group) == 1:
            _, source_row = indexed_rows[0]
            start = _parse_period_date(source_row["FAC_OP_PER_BEGIN_DT"])
            end = _parse_period_date(source_row["FAC_OP_PER_END_DT"])
            period_days = (end - start).days + 1 if start and end and start <= end else None
            latest = source_row.copy()
            gap_days = 0
        else:
            periods = _reported_periods(group, facility_id)
            for field in ("COUNTY", "LIC_CAT", "LICENSE_STATUS", "LONGITUDE", "LATITUDE"):
                values = {_clean_text(value) for value in group[field]}
                if len(values) != 1:
                    raise HospitalDataQualityError(
                        f"Duplicate FAC_NO {facility_id} has conflicting {field} values."
                    )
            period_days = sum((end - start).days + 1 for start, end in periods)
            gap_days = sum(
                (current_start - previous_end).days - 1
                for (_, previous_end), (current_start, _) in zip(periods, periods[1:])
            )
            end_dates = group["FAC_OP_PER_END_DT"].map(_parse_period_date)
            latest_index = max(range(len(group)), key=lambda i: (end_dates.iloc[i], i))
            latest = group.iloc[latest_index].copy()
            for field in ANNUAL_SUM_FIELDS:
                values = group[field].tolist()
                if all(value is not None and not pd.isna(value) for value in values):
                    latest[field] = sum(values)
                else:
                    latest[field] = None
            duplicate_audit.append({
                "facility_id": facility_id,
                "source_report_count": len(group),
                "periods": [
                    {"start": start.isoformat(), "end": end.isoformat(), "days": (end - start).days + 1}
                    for start, end in periods
                ],
                "annual_metrics": "summed across disjoint periods when complete; null retained if any segment is missing",
                "snapshot_fields": "taken from the report with the latest period end date",
                "reporting_gap_days": gap_days,
            })

        latest["__reporting_period_start"] = _parse_period_date(
            min((_parse_period_date(v) for v in group["FAC_OP_PER_BEGIN_DT"] if _parse_period_date(v)), default=None)
        )
        latest["__reporting_period_end"] = _parse_period_date(
            max((_parse_period_date(v) for v in group["FAC_OP_PER_END_DT"] if _parse_period_date(v)), default=None)
        )
        latest["__reporting_days"] = period_days
        latest["__reporting_gap_days"] = gap_days
        latest["__source_report_count"] = len(group)
        consolidated_rows.append(latest.to_dict())

    result = pd.DataFrame(consolidated_rows)
    if result["FAC_NO"].duplicated().any():
        raise HospitalDataQualityError("Duplicate FAC_NO values remain after consolidation.")
    return result.sort_values("FAC_NO", kind="stable").reset_index(drop=True), duplicate_audit


def _nonrespondent_audit(nonrespondents: pd.DataFrame) -> dict[str, Any]:
    county = nonrespondents[nonrespondents["COUNTY"].map(_normalized_category).eq(COUNTY_NAME)]
    gac = county[county["LIC_CAT"].map(_normalized_category).eq(GENERAL_ACUTE_CATEGORY)]
    opened = gac[gac["LICENSE_STATUS"].map(_normalized_category).eq(OPEN_STATUS)]
    census_fields = ["GAC_SUBTOT_CEN_DAYS", "IC_CEN_DAYS"]
    missing_census = opened[census_fields].isna().any(axis=1)
    return {
        "nonrespondent_rows": len(nonrespondents),
        "los_angeles_county_rows": len(county),
        "los_angeles_open_general_acute_care_rows": len(opened),
        "open_la_general_acute_care_rows_missing_operation_status": int(opened["FAC_OPERATED_THIS_YR"].isna().sum()),
        "open_la_general_acute_care_rows_missing_census_days": int(missing_census.sum()),
        "open_la_general_acute_care_rows_missing_ed_traffic": int(opened["ER_TRAFFIC_TOT"].isna().sum()),
        "excluded_from_hospital_layer": int(len(opened)),
        "exclusion_reason": "NonResp records do not report FAC_OPERATED_THIS_YR and lack census-day and ED-traffic totals, so inclusion under the operating-in-2025 filter and complete utilization indicators cannot be verified. Some licensed bed-day fields are present.",
    }


def _safe_mean(values: Iterable[int | float | None]) -> float | None:
    valid = [float(value) for value in values if value is not None and math.isfinite(float(value))]
    return sum(valid) / len(valid) if valid else None


def _json_number(value: Any) -> int | float | None:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if not math.isfinite(number):
            return None
        return int(number) if number.is_integer() else number
    return value


def _hospital_properties(row: pd.Series) -> dict[str, Any]:
    facility_id = str(row["FAC_NO"])
    longitude, latitude = validate_coordinates(row["LONGITUDE"], row["LATITUDE"])
    eligible, eligibility_status = classify_emergency_receiving(row["LIC_ED_LEV_END"])
    reporting_days = row["__reporting_days"]
    reporting_days = int(reporting_days) if reporting_days is not None and not pd.isna(reporting_days) else None

    utilization, flags = calculate_utilization_indicators(
        gac_bed_days=_json_number(row["GAC_SUBTOT_LIC_BED_DAYS"]),
        gac_census_days=_json_number(row["GAC_SUBTOT_CEN_DAYS"]),
        icu_bed_days=_json_number(row["IC_LIC_BED_DAYS"]),
        icu_census_days=_json_number(row["IC_CEN_DAYS"]),
        operating_days=reporting_days,
    )
    if int(row["__reporting_gap_days"] or 0) > 0:
        flags = sorted(set(flags + ["reporting_periods_have_gaps"]))
    if int(row["__source_report_count"] or 1) > 1:
        flags = sorted(set(flags + ["partial_year_reports_consolidated"]))

    properties: dict[str, Any] = {
        "facility_id": facility_id,
        "hospital_name": _clean_text(row["FAC_NAME"]),
        "address": _clean_text(row["FAC_STR_ADDR"]),
        "city": _clean_text(row["FAC_CITY"]),
        "latitude": latitude,
        "longitude": longitude,
        "license_category": _clean_text(row["LIC_CAT"]),
        "license_status": _clean_text(row["LICENSE_STATUS"]),
        "operated_during_2025": True,
        "facility_level": _clean_text(row["FACILITY_LEVEL"]),
        "reporting_period_start": (
            row["__reporting_period_start"].isoformat()
            if isinstance(row["__reporting_period_start"], date) else None
        ),
        "reporting_period_end": (
            row["__reporting_period_end"].isoformat()
            if isinstance(row["__reporting_period_end"], date) else None
        ),
        "reported_operating_days": reporting_days,
        "source_report_count": int(row["__source_report_count"] or 1),
        "trauma_center_designation": _clean_text(row["TRAUMA_CTR"]),
        "emsa_trauma_designation_year_end": _clean_text(row["EMSA_TRAUMA_DESIGNATION"]),
        "pediatric_trauma_designation_year_end": _clean_text(row["EMSA_TRAUMA_DESIGNATION_PEDIATRIC"]),
        "emergency_department_level_jan_1": _clean_text(row["LIC_ED_LEV_BEGIN"]),
        "emergency_department_level_dec_31": _clean_text(row["LIC_ED_LEV_END"]),
        "emergency_receiving_eligible": eligible,
        "emergency_receiving_classification": eligibility_status,
        "total_licensed_beds": _json_number(row["TOT_LIC_BEDS"]),
        "general_acute_care_licensed_beds": _json_number(row["GAC_SUBTOT_LIC_BEDS"]),
        "medical_surgical_licensed_beds": _json_number(row["MED_SURG_LIC_BEDS"]),
        "intensive_care_licensed_beds": _json_number(row["IC_LIC_BEDS"]),
        "burn_care_licensed_beds": _json_number(row["BURN_LIC_BEDS"]),
        "total_licensed_bed_days": _json_number(row["TOT_LIC_BED_DAYS"]),
        "general_acute_care_licensed_bed_days": _json_number(row["GAC_SUBTOT_LIC_BED_DAYS"]),
        "intensive_care_licensed_bed_days": _json_number(row["IC_LIC_BED_DAYS"]),
        "general_acute_care_census_days": _json_number(row["GAC_SUBTOT_CEN_DAYS"]),
        "intensive_care_census_days": _json_number(row["IC_CEN_DAYS"]),
        "annual_emergency_department_visits": _json_number(row["ER_TRAFFIC_TOT"]),
        "emergency_visits_by_severity": {
            severity: _json_number(row[source_field])
            for severity, source_field in SEVERITY_FIELDS.items()
        },
        "emergency_treatment_stations_dec_31": _json_number(row["EMER_MED_TREAT_STATIONS_ON_1231"]),
        "admissions_from_emergency_department": _json_number(row["ADMITTED_FROM_EMER_DEPT_TOT"]),
        **utilization,
        "utilization_data_quality_flags": flags,
    }
    return properties


def build_hospital_geojson(records: pd.DataFrame) -> dict[str, Any]:
    """Create a GeoJSON FeatureCollection with valid WGS84 Point geometries."""
    features: list[dict[str, Any]] = []
    for _, row in records.iterrows():
        properties = _hospital_properties(row)
        features.append({
            "type": "Feature",
            "id": properties["facility_id"],
            "geometry": {
                "type": "Point",
                "coordinates": [properties["longitude"], properties["latitude"]],
            },
            "properties": properties,
        })
    ids = [feature["properties"]["facility_id"] for feature in features]
    if len(ids) != len(set(ids)):
        raise HospitalDataQualityError("GeoJSON output would contain duplicate facility IDs.")
    return {"type": "FeatureCollection", "features": features}


def _data_summary(features: list[dict[str, Any]]) -> dict[str, Any]:
    properties = [feature["properties"] for feature in features]
    ed_levels = Counter(
        p["emergency_department_level_dec_31"] or "No year-end ED level reported"
        for p in properties
    )
    eligible_count = sum(bool(p["emergency_receiving_eligible"]) for p in properties)
    missing_data = {
        output_name: sum(p.get(output_name) is None for p in properties)
        for output_name in IMPORTANT_MISSING_FIELDS
    }
    flag_counts: Counter[str] = Counter(
        flag for p in properties for flag in p["utilization_data_quality_flags"]
    )

    def reported_total(field: str) -> int | float | None:
        known = [p[field] for p in properties if p[field] is not None]
        if not known:
            return None
        return _json_number(sum(known))

    gac_ratios = [p["gac_historical_occupancy_proxy"] for p in properties]
    icu_ratios = [p["icu_historical_occupancy_proxy"] for p in properties]
    return {
        "hospital_count": len(properties),
        "unique_hospital_count": len({p["facility_id"] for p in properties}),
        "emergency_department_classification_counts": dict(sorted(ed_levels.items())),
        "emergency_receiving_eligibility_counts": {
            "eligible_year_end_ed_level_reported": eligible_count,
            "not_verified_no_year_end_ed_level_reported": len(properties) - eligible_count,
        },
        "total_reported_licensed_beds": reported_total("total_licensed_beds"),
        "general_acute_care_licensed_beds": reported_total("general_acute_care_licensed_beds"),
        "intensive_care_licensed_beds": reported_total("intensive_care_licensed_beds"),
        "burn_care_licensed_beds": reported_total("burn_care_licensed_beds"),
        "total_reported_emergency_treatment_stations": reported_total("emergency_treatment_stations_dec_31"),
        "bed_capacity_categories_are_non_additive": True,
        "missing_data_counts": missing_data,
        "historical_utilization_indicators": {
            "mean_gac_occupancy_proxy": _safe_mean(gac_ratios),
            "gac_occupancy_proxy_hospital_count": sum(v is not None for v in gac_ratios),
            "mean_icu_occupancy_proxy": _safe_mean(icu_ratios),
            "icu_occupancy_proxy_hospital_count": sum(v is not None for v in icu_ratios),
            "mean_gac_estimated_average_daily_census": _safe_mean(
                p["gac_estimated_average_daily_census"] for p in properties
            ),
            "mean_gac_estimated_average_unoccupied_licensed_beds_proxy": _safe_mean(
                p["gac_estimated_average_unoccupied_licensed_beds_proxy"] for p in properties
            ),
            "definitions": "Unweighted means across hospitals with valid non-null indicators; not real-time occupancy or staffed capacity.",
        },
        "utilization_data_quality_flag_counts": dict(sorted(flag_counts.items())),
    }


def _all_source_duplicate_groups(main: pd.DataFrame) -> list[dict[str, Any]]:
    duplicate_groups = main[main["FAC_NO"].duplicated(keep=False)].groupby("FAC_NO", sort=True)
    details = []
    for facility_id, group in duplicate_groups:
        details.append({
            "facility_id": str(facility_id),
            "report_count": len(group),
            "county_values": sorted({_clean_text(value) or "" for value in group["COUNTY"]}),
            "license_categories": sorted({_clean_text(value) or "" for value in group["LIC_CAT"]}),
        })
    return details


def build_hospital_dataset(
    *,
    workbook_path: Path = SOURCE_WORKBOOK_PATH,
    geojson_path: Path = HOSPITAL_GEOJSON_PATH,
    metadata_path: Path = HOSPITAL_METADATA_PATH,
) -> dict[str, Any]:
    """Filter, validate, consolidate and write HCAI hospital point data."""
    source, nonrespondents, workbook_info = read_hospital_source(workbook_path)
    source_duplicate_groups = _all_source_duplicate_groups(source)
    target_rows, filter_counts = _filter_reporting_rows(source)
    if target_rows.empty:
        raise HospitalDataQualityError("No operating, open LA County General Acute Care records found.")

    suppressed_counts: Counter[str] = Counter()
    target_rows = _normalize_numeric_source_fields(target_rows, suppressed_counts)
    hospitals, consolidated_groups = consolidate_reporting_periods(target_rows)
    features = build_hospital_geojson(hospitals)
    feature_properties = [feature["properties"] for feature in features["features"]]

    invalid_coordinates = 0  # build_hospital_geojson fails closed if any coordinate is invalid.
    if len(feature_properties) != len({p["facility_id"] for p in feature_properties}):
        raise HospitalDataQualityError("Hospital dataset does not have unique facility IDs.")

    missing_data_counts = {
        output_name: sum(p.get(output_name) is None for p in feature_properties)
        for output_name in IMPORTANT_MISSING_FIELDS
    }
    summary = _data_summary(features["features"])
    reporting_days = Counter(p["reported_operating_days"] for p in feature_properties)
    metadata: dict[str, Any] = {
        "dataset": "Los Angeles County HCAI hospital network, 2025",
        "source": "California Health Care Access and Information (HCAI), Final 2025 Hospital Annual Utilization Database",
        "source_extract_date": HCAI_EXTRACT_DATE,
        "reporting_year": REPORTING_YEAR,
        "reporting_period": "2025 calendar year or the facility's reported operating period within 2025",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "coordinate_reference_system": "EPSG:4326",
        "geometry_type": "Point",
        "source_workbook": workbook_path.name,
        "source_sheets": workbook_info,
        "summary": summary,
        "filtering": {
            **filter_counts,
            "unique_hospitals_after_consolidation": len(feature_properties),
            "records_after_filter_minus_unique_hospitals": len(target_rows) - len(hospitals),
            "source_rows_excluded_for_blank_facility_id_or_footer": workbook_info["page_1_6_footer_or_blank_id_rows"],
        },
        "duplicate_resolution": {
            "duplicate_groups_in_source": source_duplicate_groups,
            "duplicate_groups_consolidated_into_layer": consolidated_groups,
            "rules": [
                "Consolidate only duplicate FAC_NO records with valid, non-overlapping 2025 reporting periods.",
                "Sum annual totals only when every segment contains a value; if any segment is missing, keep the consolidated metric null.",
                "Use the latest report period's row for year-end bed, treatment-station, license, trauma, ED-level, name and location snapshots; never sum or average snapshots.",
                "Refuse ingestion when duplicate reporting periods overlap or their facility category, county, license status, or coordinates conflict.",
            ],
            "reported_operating_day_counts": {str(k): v for k, v in sorted(reporting_days.items(), key=lambda item: (item[0] is None, item[0] or 0))},
        },
        "nonrespondents": _nonrespondent_audit(nonrespondents),
        "quality": {
            "duplicate_facility_id_count_after_consolidation": len(feature_properties) - len({p["facility_id"] for p in feature_properties}),
            "invalid_coordinate_count": invalid_coordinates,
            "missing_data_counts": missing_data_counts,
            "suppressed_value_counts": {field: count for field, count in sorted(suppressed_counts.items())},
            "utilization_data_quality_flag_counts": summary["utilization_data_quality_flag_counts"],
            "zero_denominator_fields_are_null": True,
            "missing_values_are_not_zero_filled": True,
        },
        "sources": {
            "hcai_hospital_utilization": "https://hcai.ca.gov/data/healthcare-utilization/hospital-utilization/",
            "annual_report_instructions": "https://reports.siera.hcai.ca.gov/",
        },
        "limitations": [
            "Licensed beds and treatment stations are year-end reported snapshots, not staffed or operationally available capacity.",
            "Occupancy, average daily census, and unoccupied-bed values are historical proxies computed from reported utilization and bed-days.",
            "A missing year-end licensed ED level is classified as not verified for emergency receiving; the facility remains in the map and the blank alone does not prove it had no emergency capability.",
            "Nonrespondent facilities with no reported operation status or utilization are counted in metadata but excluded from the hospital layer.",
            "The dataset is a historical 2025 report, not a current facility-status or real-time capacity feed.",
        ],
    }

    geojson_path.parent.mkdir(parents=True, exist_ok=True)
    geojson_path.write_text(
        json.dumps(features, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
        encoding="utf-8",
    )
    metadata_path.parent.mkdir(parents=True, exist_ok=True)
    metadata_path.write_text(
        json.dumps(metadata, ensure_ascii=False, allow_nan=False, indent=2),
        encoding="utf-8",
    )
    return metadata


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        metadata = build_hospital_dataset()
    except HospitalIngestionError as exc:
        LOGGER.error("Hospital ingestion failed: %s", exc)
        return 1
    summary = metadata["summary"]
    LOGGER.info(
        "Hospital layer written: unique=%s ED-level-reported=%s not-verified=%s",
        summary["hospital_count"],
        summary["emergency_receiving_eligibility_counts"]["eligible_year_end_ed_level_reported"],
        summary["emergency_receiving_eligibility_counts"]["not_verified_no_year_end_ed_level_reported"],
    )
    LOGGER.info("GeoJSON: %s", HOSPITAL_GEOJSON_PATH)
    LOGGER.info("Metadata: %s", HOSPITAL_METADATA_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
