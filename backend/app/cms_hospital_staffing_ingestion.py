"""Build LA hospital staffing from CMS CCN affiliation + DAC clinician records.

Run from ``backend``::

    python -m app.cms_hospital_staffing_ingestion

This pipeline does **not** use DAC group/practice names for hospital affiliation.
HCAI hospitals are matched to CMS Hospital Compare CCNs, then Facility_Affiliation
NPI lists are joined to DAC credentials.
"""

from __future__ import annotations

import csv
import json
import logging
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import pandas as pd

LOGGER = logging.getLogger("cms_hospital_staffing")
ROOT_DIR = Path(__file__).resolve().parents[2]
PROCESSED_DIR = ROOT_DIR / "data" / "processed"
HOSPITAL_GEOJSON_PATH = PROCESSED_DIR / "la_county_hospitals_2025.geojson"

CMS_HOSPITAL_CSV = ROOT_DIR / "data" / "raw" / "cms" / "Hospital_General_Information_2.csv"
CROSSWALK_XLSX = ROOT_DIR / "data" / "raw" / "cdph" / "elms_aspen_oshpd_crosswalk.xlsx"
FACILITY_AFFILIATION_CSV = ROOT_DIR / "data" / "raw" / "cms" / "Facility_Affiliation.csv"
DAC_CSV = ROOT_DIR / "data" / "raw" / "cms" / "DAC_NationalDownloadableFile.csv"

STAFFING_JSON = PROCESSED_DIR / "la_county_hospital_staffing.json"
STAFFING_METADATA_JSON = PROCESSED_DIR / "la_county_hospital_staffing_metadata.json"
STAFFING_CLINICIANS_JSON = PROCESSED_DIR / "la_county_hospital_staffing_clinicians_optional.json"
MATCHING_INVESTIGATION_JSON = PROCESSED_DIR / "la_county_hospital_matching_investigation.json"
LEGACY_HEURISTIC_JSON = PROCESSED_DIR / "la_county_hospitals_dac_clinicians_by_hospital.json"

CROSSWALK_SOURCE_URL = "https://publish.data.ca.gov/dataset/licensed-and-certified-healthcare-facility-crosswalk"
GACH_FACILITY_TYPE = "GENERAL ACUTE CARE HOSPITAL"

# Snapshot from the name/address heuristic pipeline run before crosswalk integration.
PRIOR_NAME_HEURISTIC_COVERAGE = {
    "matched_to_ccn": 64,
    "ambiguous": 4,
    "unmatched": 19,
    "match_method": "conservative_name_address_heuristic",
    "unresolved_facility_count": 23,
}
PRIOR_NAME_HEURISTIC_AMBIGUOUS_IDS = (
    "106190243",
    "106190631",
    "106190883",
    "106196403",
)

CMS_HOSPITAL_RELEASED = "2026-11-12"
CMS_HOSPITAL_MODIFIED = "2026-10-26"
CMS_DAC_RELEASED = "2026-11-12"
CMS_DAC_MODIFIED = "2026-10-30"
CMS_FACILITY_AFFILIATION_RELEASED = "2026-11-12"
CMS_FACILITY_AFFILIATION_MODIFIED = "2026-10-30"
CMS_FACILITY_AFFILIATION_SOURCE = (
    "data/raw/cms/Facility_Affiliation.csv (CMS Doctors & Clinicians national bundle, local copy)"
)

PHYSICIAN_CREDS = {"MD", "DO"}
NP_PRIMARY = "NURSE PRACTITIONER"
PA_PRIMARY = "PHYSICIAN ASSISTANT"

NAME_STOP = {
    "THE",
    "OF",
    "AND",
    "AT",
    "FOR",
    "INC",
    "LLC",
    "LP",
    "CORP",
    "CORPORATION",
    "HOSPITAL",
    "MEDICAL",
    "CENTER",
    "CENTRE",
    "HEALTH",
    "HEALTHCARE",
    "REGIONAL",
    "COMMUNITY",
    "MEMORIAL",
    "GENERAL",
    "UNIVERSITY",
    "SAINT",
    "ST",
    "LOS",
    "ANGELES",
    "COUNTY",
    "SYSTEM",
    "FOUNDATION",
    "REHABILITATION",
    "REHAB",
    "SPECIALTY",
    "SPECIAL",
    "CARE",
    "UCLA",
    "USC",
    "UC",
    "KAISER",
    "ADVENTIST",
    "PROVIDENCE",
}


def normalize_text(value: Any) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value).upper().strip()
    text = re.sub(r"[^A-Z0-9 ]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def street_number(address: Any) -> str | None:
    match = re.match(r"(\d+)", normalize_text(address))
    return match.group(1) if match else None


def distinctive_tokens(name: str) -> set[str]:
    return {
        token
        for token in normalize_text(name).split()
        if len(token) >= 4 and token not in NAME_STOP and not token.isdigit()
    }


def name_similarity(left: str, right: str) -> float:
    a, b = normalize_text(left), normalize_text(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ratio = SequenceMatcher(None, a, b).ratio()
    left_tokens = distinctive_tokens(a)
    right_tokens = distinctive_tokens(b)
    if left_tokens and right_tokens:
        jaccard = len(left_tokens & right_tokens) / len(left_tokens | right_tokens)
        return max(ratio, jaccard)
    return ratio


def normalize_ccn(value: Any) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = re.sub(r"\D", "", str(value).strip())
    if not text:
        return None
    return text.zfill(6)[-6:]


def normalize_hcai_id(value: Any) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    if not text.isdigit():
        return text or None
    return text.zfill(9)


def load_hcai_hospitals() -> list[dict[str, Any]]:
    geojson = json.loads(HOSPITAL_GEOJSON_PATH.read_text(encoding="utf-8"))
    hospitals: list[dict[str, Any]] = []
    for feature in geojson["features"]:
        props = dict(feature["properties"])
        props["facility_id"] = str(props["facility_id"])
        hospitals.append(props)
    hospitals.sort(key=lambda item: item["facility_id"])
    return hospitals


def load_cms_hospitals_la() -> pd.DataFrame:
    frame = pd.read_csv(CMS_HOSPITAL_CSV, dtype=str)
    frame["ccn"] = frame["Facility ID"].map(normalize_ccn)
    frame["county_norm"] = frame["County/Parish"].map(normalize_text)
    los_angeles = frame["county_norm"].str.contains("LOS ANGELES", na=False)
    california = frame["State"].str.upper() == "CA"
    return frame[california & los_angeles].copy()


def load_cms_hospitals_by_ccn() -> dict[str, dict[str, Any]]:
    frame = pd.read_csv(CMS_HOSPITAL_CSV, dtype=str)
    hospitals: dict[str, dict[str, Any]] = {}
    for _, row in frame.iterrows():
        ccn = normalize_ccn(row.get("Facility ID"))
        if not ccn:
            continue
        hospitals[ccn] = {
            "facility_name": row.get("Facility Name"),
            "address": row.get("Address"),
            "city": row.get("City/Town"),
            "state": row.get("State"),
            "zip_code": row.get("ZIP Code"),
            "county": row.get("County/Parish"),
            "hospital_type": row.get("Hospital Type"),
        }
    return hospitals


def load_crosswalk() -> pd.DataFrame:
    frame = pd.read_excel(CROSSWALK_XLSX, dtype=str)
    frame["HCAI_ID_NORM"] = frame["HCAI_ID"].map(normalize_hcai_id)
    frame["CCN_NORM"] = frame["CCN"].map(normalize_ccn)
    return frame


def score_hospital_match(hcai: dict[str, Any], cms_row: pd.Series) -> tuple[float, list[str]]:
    reasons: list[str] = []
    score = 0.0
    name_score = name_similarity(hcai.get("hospital_name", ""), cms_row.get("Facility Name", ""))
    if name_score >= 0.98:
        score = max(score, 0.98)
        reasons.append("normalized_name_equality")
    elif name_score >= 0.92:
        score = max(score, name_score)
        reasons.append("high_name_similarity")

    hcai_city = normalize_text(hcai.get("city"))
    cms_city = normalize_text(cms_row.get("City/Town"))
    if hcai_city and hcai_city == cms_city:
        score += 0.05
        reasons.append("same_city")
    else:
        return 0.0, []

    hcai_num = street_number(hcai.get("address"))
    cms_num = street_number(cms_row.get("Address"))
    if hcai_num and cms_num and hcai_num == cms_num:
        score += 0.12
        reasons.append("matching_street_number")

    hcai_addr = normalize_text(hcai.get("address"))
    cms_addr = normalize_text(cms_row.get("Address"))
    if hcai_addr and cms_addr:
        if hcai_addr == cms_addr:
            score = min(1.0, score + 0.15)
            reasons.append("exact_address")
        elif hcai_addr[:12] in cms_addr or cms_addr[:12] in hcai_addr:
            score = min(1.0, score + 0.08)
            reasons.append("partial_address")

    if score < 0.90:
        return 0.0, []
    return min(score, 1.0), reasons


def crosswalk_entries_for_hospital(crosswalk: pd.DataFrame, facility_id: str) -> pd.DataFrame:
    norm_id = normalize_hcai_id(facility_id)
    return crosswalk[crosswalk["HCAI_ID_NORM"] == norm_id].copy()


def select_gach_ccn_from_crosswalk(rows: pd.DataFrame) -> tuple[str | None, list[str], list[dict[str, Any]]]:
    """Return a Medicare-certified GACH CCN when uniquely identified in the crosswalk."""
    candidates: list[dict[str, Any]] = []
    for _, row in rows.iterrows():
        candidates.append(
            {
                "ccn": normalize_ccn(row.get("CCN_NORM")) or normalize_ccn(row.get("CCN")),
                "facility_name": row.get("FACNAME"),
                "facility_type": row.get("FAC_TYPE_DESCRIPTION"),
                "licensed_certified": row.get("LICENSED_CERTIFIED"),
                "license_status": row.get("LICENSE_STATUS_DESCRIPTION"),
            }
        )

    gach_rows = rows[
        rows["FAC_TYPE_DESCRIPTION"].fillna("").str.upper().str.contains(GACH_FACILITY_TYPE, na=False)
    ]
    certified_gach_rows = gach_rows[
        gach_rows["LICENSED_CERTIFIED"].fillna("").str.upper().str.contains("CERTIFIED", na=False)
    ]
    gach_ccns = sorted(
        {
            ccn
            for value in certified_gach_rows["CCN_NORM"]
            for ccn in [normalize_ccn(value)]
            if ccn
        }
    )
    reasons: list[str] = ["elms_aspen_oshpd_crosswalk"]

    if len(gach_ccns) == 1:
        reasons.append("unique_medicare_certified_gach_ccn")
        return gach_ccns[0], reasons, candidates

    if len(gach_ccns) > 1:
        reasons.append("multiple_gach_ccns_in_crosswalk")
        return None, reasons, candidates

    if not gach_rows.empty and not certified_gach_rows.empty and not gach_ccns:
        reasons.append("gach_present_but_no_medicare_ccn_in_crosswalk")
        return None, reasons, candidates

    if not gach_rows.empty and certified_gach_rows.empty:
        reasons.append("gach_present_but_licensed_only_without_medicare_certification")
        return None, reasons, candidates

    reasons.append("no_gach_crosswalk_rows_for_hcai_id")
    return None, reasons, candidates


def heuristic_name_address_candidates(
    hcai: dict[str, Any], cms_la: pd.DataFrame
) -> list[dict[str, Any]]:
    """Investigation-only name/address candidates (never used for affiliation assignment)."""
    candidates: list[dict[str, Any]] = []
    for _, cms_row in cms_la.iterrows():
        score, reasons = score_hospital_match(hcai, cms_row)
        if score <= 0:
            continue
        candidates.append(
            {
                "ccn": cms_row["ccn"],
                "score": round(score, 4),
                "match_reasons": reasons,
                "cms_facility_name": cms_row.get("Facility Name"),
                "cms_address": cms_row.get("Address"),
                "cms_city": cms_row.get("City/Town"),
                "cms_zip": cms_row.get("ZIP Code"),
                "cms_hospital_type": cms_row.get("Hospital Type"),
                "source": "heuristic_investigation_only",
            }
        )
    candidates.sort(key=lambda item: (-item["score"], item["ccn"] or ""))
    return candidates


def match_hcai_to_ccn_via_crosswalk(
    hospitals: list[dict[str, Any]],
    crosswalk: pd.DataFrame,
    cms_by_ccn: dict[str, dict[str, Any]],
    cms_la: pd.DataFrame,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    matches: list[dict[str, Any]] = []
    investigations: list[dict[str, Any]] = []

    for hcai in hospitals:
        facility_id = str(hcai["facility_id"])
        rows = crosswalk_entries_for_hospital(crosswalk, facility_id)
        selected_ccn, crosswalk_reasons, crosswalk_candidates = select_gach_ccn_from_crosswalk(rows)

        status = "unmatched"
        selected: dict[str, Any] | None = None
        ambiguous_candidates: list[dict[str, Any]] = []

        if selected_ccn:
            status = "matched"
            cms_info = cms_by_ccn.get(selected_ccn)
            selected = {
                "ccn": selected_ccn,
                "match_score": 1.0,
                "match_reasons": crosswalk_reasons,
                "cms_facility_name": (cms_info or {}).get("facility_name"),
                "cms_address": (cms_info or {}).get("address"),
                "cms_city": (cms_info or {}).get("city"),
                "cms_zip": (cms_info or {}).get("zip_code"),
                "cms_hospital_type": (cms_info or {}).get("hospital_type"),
            }
        elif any("multiple_gach_ccns" in reason for reason in crosswalk_reasons):
            status = "ambiguous"
            ambiguous_candidates = [
                {
                    "ccn": row.get("ccn"),
                    "facility_name": row.get("facility_name"),
                    "facility_type": row.get("facility_type"),
                    "licensed_certified": row.get("licensed_certified"),
                }
                for row in crosswalk_candidates
                if row.get("ccn")
                and GACH_FACILITY_TYPE in (row.get("facility_type") or "").upper()
            ]
        else:
            status = "unmatched"

        heuristic_candidates = heuristic_name_address_candidates(hcai, cms_la)
        cms_presence = (
            None
            if not selected_ccn
            else {
                "listed_in_cms_hospital_general_information": selected_ccn in cms_by_ccn,
                "ccn": selected_ccn,
            }
        )

        resolution = None
        issue_class = None
        if status == "matched":
            issue_class = "resolved"
            resolution = "Use GACH CCN from ELMS-ASPEN-OSHPD crosswalk for Facility_Affiliation join."
        elif status == "ambiguous":
            issue_class = "ambiguous_crosswalk"
            resolution = "Manually choose the acute care hospital CCN when crosswalk lists multiple certified GACH CCNs."
        elif "licensed_only_without_medicare_certification" in "_".join(crosswalk_reasons):
            issue_class = "gach_licensed_only_no_medicare_ccn"
            resolution = (
                "Crosswalk lists a GACH row as LICENSED ONLY with no Medicare CCN; Facility_Affiliation cannot be joined "
                "without a certified CCN."
            )
        elif "no_medicare_ccn_in_crosswalk" in "_".join(crosswalk_reasons):
            issue_class = "absent_medicare_ccn"
            resolution = (
                "Crosswalk lists GACH rows without CCN; hospital may lack Medicare certification for affiliation extraction."
            )
        elif "no_gach_crosswalk_rows" in "_".join(crosswalk_reasons):
            issue_class = "no_gach_crosswalk_row"
            resolution = (
                "Crosswalk has no General Acute Care Hospital row for this HCAI_ID; use distinct-part CCNs only after "
                "manual clinical review (not auto-matched here)."
            )
        elif not heuristic_candidates:
            issue_class = "absent_from_cms_hospital_compare_candidates"
            resolution = "No conservative CMS Hospital Compare candidate; facility may be non-participating or named differently."
        else:
            issue_class = "crosswalk_and_heuristic_unresolved"
            resolution = (
                "Crosswalk did not yield a unique Medicare GACH CCN; review heuristic CMS candidates manually "
                "without auto-matching."
            )

        investigations.append(
            {
                "facility_id": facility_id,
                "hospital_name": hcai.get("hospital_name"),
                "address": hcai.get("address"),
                "zip_code": selected.get("cms_zip") if selected else None,
                "facility_type": hcai.get("license_category"),
                "match_status": status,
                "issue_class": issue_class,
                "crosswalk_candidates": crosswalk_candidates,
                "heuristic_cms_candidates": heuristic_candidates[:5] or None,
                "matching_evidence": {
                    "crosswalk_reasons": crosswalk_reasons,
                    "crosswalk_row_count": int(len(rows)),
                    "cms_hospital_presence": cms_presence,
                },
                "reason_for_status": crosswalk_reasons[-1] if crosswalk_reasons else None,
                "recommended_resolution": resolution,
            }
        )

        matches.append(
            {
                "facility_id": facility_id,
                "hospital_name": hcai.get("hospital_name"),
                "city": hcai.get("city"),
                "address": hcai.get("address"),
                "zip_code": selected.get("cms_zip") if selected else None,
                "facility_type": hcai.get("license_category"),
                "match_status": status,
                "ccn": selected["ccn"] if selected else None,
                "match_score": selected.get("match_score") if selected else None,
                "match_method": "elms_aspen_oshpd_crosswalk"
                if status == "matched"
                else ("heuristic_not_used" if status == "unmatched" else "crosswalk_ambiguous"),
                "match_reasons": selected["match_reasons"] if selected else crosswalk_reasons,
                "cms_facility": (
                    {
                        "facility_name": selected["cms_facility_name"],
                        "address": selected["cms_address"],
                        "city": selected["cms_city"],
                        "zip_code": selected["cms_zip"],
                        "hospital_type": selected["cms_hospital_type"],
                    }
                    if selected
                    else None
                ),
                "related_crosswalk_ccns_not_used": [
                    {
                        "ccn": row.get("ccn"),
                        "facility_name": row.get("facility_name"),
                        "facility_type": row.get("facility_type"),
                        "licensed_certified": row.get("licensed_certified"),
                    }
                    for row in crosswalk_candidates
                    if row.get("ccn") and row.get("ccn") != (selected["ccn"] if selected else None)
                ]
                or None,
                "ambiguous_candidates": ambiguous_candidates or None,
            }
        )
    return matches, investigations


def load_ccn_to_npis(path: Path) -> tuple[dict[str, set[str]], int, int, int]:
    ccn_to_npis: dict[str, set[str]] = defaultdict(set)
    raw_rows = 0
    hospital_rows = 0
    duplicate_pairs = 0
    seen_pairs: set[tuple[str, str]] = set()
    with path.open(newline="", encoding="utf-8", errors="replace") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            raw_rows += 1
            if (row.get("facility_type") or "").strip().lower() != "hospital":
                continue
            hospital_rows += 1
            ccn = normalize_ccn(row.get("Facility Affiliations Certification Number"))
            npi = (row.get("NPI") or "").strip()
            if not ccn or not npi:
                continue
            pair = (ccn, npi)
            if pair in seen_pairs:
                duplicate_pairs += 1
                continue
            seen_pairs.add(pair)
            ccn_to_npis[ccn].add(npi)
    return ccn_to_npis, raw_rows, hospital_rows, duplicate_pairs


def load_dac_index(path: Path) -> tuple[dict[str, list[dict[str, Any]]], int]:
    by_npi: dict[str, list[dict[str, Any]]] = defaultdict(list)
    rows = 0
    with path.open(newline="", encoding="utf-8", errors="replace") as handle:
        reader = csv.DictReader(handle)
        columns = reader.fieldnames or []
        for row in reader:
            rows += 1
            npi = (row.get("NPI") or "").strip()
            if not npi:
                continue
            record = {column: (row[column] if row[column] != "" else None) for column in columns}
            by_npi[npi].append(record)
    return by_npi, rows


def choose_dac_profile(npi: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    def completeness(item: dict[str, Any]) -> int:
        return sum(
            1
            for key in ("Cred", "pri_spec", "sec_spec_1", "Med_sch", "Grd_yr", "Provider Last Name")
            if item.get(key)
        )

    best = sorted(records, key= completeness, reverse=True)[0]
    secondary: list[str] = []
    for key in ("sec_spec_1", "sec_spec_2", "sec_spec_3", "sec_spec_4"):
        value = best.get(key)
        if value:
            secondary.append(str(value).strip())
    if best.get("sec_spec_all"):
        secondary.extend(
            part.strip()
            for part in str(best["sec_spec_all"]).split(",")
            if part.strip() and part.strip() not in secondary
        )
    return {
        "npi": npi,
        "provider_last_name": best.get("Provider Last Name"),
        "provider_first_name": best.get("Provider First Name"),
        "provider_middle_name": best.get("Provider Middle Name"),
        "gender": best.get("gndr"),
        "credential": best.get("Cred"),
        "medical_school": best.get("Med_sch"),
        "graduation_year": best.get("Grd_yr"),
        "primary_specialty": best.get("pri_spec"),
        "secondary_specialties": secondary or None,
        "telehealth": best.get("Telehlth"),
        "_dac_rows_collapsed": len(records),
    }


def classify_clinician(profile: dict[str, Any]) -> str:
    credential = (profile.get("credential") or "").strip().upper()
    primary = (profile.get("primary_specialty") or "").strip().upper()
    if credential in PHYSICIAN_CREDS:
        return "physicians_md_do"
    if primary == NP_PRIMARY:
        return "nurse_practitioners"
    if primary == PA_PRIMARY:
        return "physician_assistants"
    if credential or primary:
        return "other_clinicians"
    return "unclassified"


def build_staffing(
    hospitals: list[dict[str, Any]],
    match_results: list[dict[str, Any]],
    ccn_to_npis: dict[str, set[str]],
    dac_by_npi: dict[str, list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    hospital_outputs: list[dict[str, Any]] = []
    clinician_outputs: list[dict[str, Any]] = []

    totals = Counter()
    duplicate_affiliation_rows_removed = 0
    duplicate_dac_rows_removed = 0
    physicians_by_specialty: Counter[str] = Counter()
    physician_secondary: Counter[str] = Counter()

    for hcai, match in zip(hospitals, match_results, strict=True):
        ccn = match.get("ccn")
        affiliated_npis: set[str] = set()
        if isinstance(ccn, str) and match["match_status"] == "matched":
            affiliated_npis = set(ccn_to_npis.get(ccn, set()))

        deduped_profiles: dict[str, dict[str, Any]] = {}
        for npi in affiliated_npis:
            dac_rows = dac_by_npi.get(npi)
            if not dac_rows:
                continue
            profile = choose_dac_profile(npi, dac_rows)
            collapsed = int(profile.pop("_dac_rows_collapsed", 1))
            duplicate_dac_rows_removed += max(0, collapsed - 1)
            deduped_profiles[npi] = profile

        categories = Counter()
        primary_specialties = Counter()
        for profile in deduped_profiles.values():
            category = classify_clinician(profile)
            categories[category] += 1
            if category == "physicians_md_do":
                specialty = profile.get("primary_specialty")
                if specialty:
                    primary_specialties[specialty] += 1
                    physicians_by_specialty[specialty] += 1
                for secondary in profile.get("secondary_specialties") or []:
                    physician_secondary[secondary] += 1

        shared_ccn_warning = None
        if match.get("ccn") and match["match_status"] == "matched":
            shared_ccn_warning = match.get("shared_ccn_warning")

        hospital_payload = {
            "facility_id": hcai["facility_id"],
            "hospital_name": hcai.get("hospital_name"),
            "city": hcai.get("city"),
            "address": hcai.get("address"),
            "zip_code": match.get("zip_code"),
            "facility_type": hcai.get("license_category"),
            "latitude": hcai.get("latitude"),
            "longitude": hcai.get("longitude"),
            "hcai_utilization_2025": {
                "total_licensed_beds": hcai.get("total_licensed_beds"),
                "emergency_department_level_dec_31": hcai.get("emergency_department_level_dec_31"),
            },
            "cms_match": {
                "status": match["match_status"],
                "ccn": ccn,
                "match_method": match.get("match_method"),
                "match_score": match.get("match_score"),
                "match_reasons": match.get("match_reasons") or None,
                "cms_facility": match.get("cms_facility"),
                "related_crosswalk_ccns_not_used": match.get("related_crosswalk_ccns_not_used"),
                "ambiguous_candidates": match.get("ambiguous_candidates"),
                "shared_ccn_warning": shared_ccn_warning,
            },
            "staffing_summary": {
                "interpretation_note": (
                    "Affiliated NPI counts come from CMS Facility_Affiliation hospital CCN links. "
                    "They are not real-time staff, shift coverage, or licensed bed staffing ratios."
                ),
                "affiliated_npi_count": len(affiliated_npis),
                "dac_profile_npi_count": len(deduped_profiles),
                "affiliated_npis_without_dac_profile": sorted(affiliated_npis - set(deduped_profiles.keys()))
                or None,
                "clinicians_by_category": {
                    "physicians_md_do": categories["physicians_md_do"],
                    "nurse_practitioners": categories["nurse_practitioners"],
                    "physician_assistants": categories["physician_assistants"],
                    "other_clinicians": categories["other_clinicians"],
                    "unclassified": categories["unclassified"],
                },
                "physicians_by_primary_specialty": (
                    [
                        {"specialty": specialty, "physician_count": count}
                        for specialty, count in primary_specialties.most_common()
                    ]
                    if match["match_status"] == "matched" and primary_specialties
                    else None
                ),
                "physician_secondary_specialties": (
                    [
                        {"specialty": specialty, "physician_count": count}
                        for specialty, count in physician_secondary.most_common()
                    ]
                    if match["match_status"] == "matched" and physician_secondary
                    else None
                ),
            },
        }
        hospital_outputs.append(hospital_payload)

        if deduped_profiles:
            clinician_outputs.append(
                {
                    "facility_id": hcai["facility_id"],
                    "hospital_name": hcai.get("hospital_name"),
                    "ccn": ccn,
                    "clinicians": list(deduped_profiles.values()),
                }
            )

        totals["affiliated_npis"] += len(affiliated_npis)
        totals["dac_profiles"] += len(deduped_profiles)
        totals["physicians_md_do"] += categories["physicians_md_do"]
        totals["hospitals_with_affiliations"] += 1 if affiliated_npis else 0

    aggregate = {
        "duplicate_dac_rows_removed_within_npi": duplicate_dac_rows_removed,
        "physicians_by_primary_specialty_total": [
            {"specialty": specialty, "physician_count": count}
            for specialty, count in physicians_by_specialty.most_common()
        ],
        "totals": dict(totals),
    }
    return hospital_outputs, clinician_outputs, aggregate


def load_previous_name_heuristic_matching(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    coverage = data.get("hospital_matching_coverage")
    if not coverage:
        return None
    return {
        "matched_to_ccn": coverage.get("matched_to_ccn"),
        "ambiguous": coverage.get("ambiguous"),
        "unmatched": coverage.get("unmatched"),
        "match_method": "conservative_name_address_heuristic",
    }


def validate_staffing_outputs(
    hospital_outputs: list[dict[str, Any]],
    clinician_outputs: list[dict[str, Any]],
) -> dict[str, Any]:
    checks: dict[str, Any] = {
        "per_hospital_npi_unique": True,
        "per_hospital_npi_violations": [],
        "shared_ccns": {},
        "staffing_not_double_counted_within_hospital_specialty": True,
        "unmatched_hospitals_use_null_specialty_lists": True,
    }

    ccn_to_facilities: dict[str, list[str]] = defaultdict(list)
    regional_physician_npis: set[str] = set()
    hospital_level_physician_sum = 0

    clinicians_by_facility = {block["facility_id"]: block["clinicians"] for block in clinician_outputs}

    for hospital in hospital_outputs:
        fid = hospital["facility_id"]
        ccn = hospital["cms_match"].get("ccn")
        if hospital["cms_match"]["status"] == "matched" and ccn:
            ccn_to_facilities[ccn].append(fid)

        profiles = clinicians_by_facility.get(fid, [])
        npis = [profile["npi"] for profile in profiles]
        if len(npis) != len(set(npis)):
            checks["per_hospital_npi_unique"] = False
            checks["per_hospital_npi_violations"].append(fid)

        physician_count = hospital["staffing_summary"]["clinicians_by_category"]["physicians_md_do"]
        hospital_level_physician_sum += physician_count

        primary = hospital["staffing_summary"]["physicians_by_primary_specialty"] or []
        primary_total = sum(item["physician_count"] for item in primary)
        if primary and primary_total != physician_count:
            checks["staffing_not_double_counted_within_hospital_specialty"] = False

        for profile in profiles:
            if classify_clinician(profile) == "physicians_md_do":
                regional_physician_npis.add(profile["npi"])

        if hospital["cms_match"]["status"] != "matched":
            summary = hospital["staffing_summary"]
            if summary["physicians_by_primary_specialty"] is not None:
                checks["unmatched_hospitals_use_null_specialty_lists"] = False
            if summary["physician_secondary_specialties"] is not None:
                checks["unmatched_hospitals_use_null_specialty_lists"] = False

    shared_ccns = {ccn: fids for ccn, fids in ccn_to_facilities.items() if len(fids) > 1}
    checks["shared_ccns"] = shared_ccns or None
    checks["regional_unique_physician_npi_count"] = len(regional_physician_npis)
    checks["sum_of_hospital_level_physician_counts"] = hospital_level_physician_sum
    checks["note"] = (
        "Regional physician NPIs are unique across the county; hospital-level physician counts may sum higher "
        "because clinicians can affiliate with multiple hospitals."
    )
    return checks


def load_legacy_heuristic_stats(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    counts = data.get("counts", {})
    return {
        "hospitals_with_dac_rows": counts.get("hospitals_with_dac_rows"),
        "total_dac_row_assignments": counts.get("total_dac_row_assignments"),
        "method": "direct DAC group-name and practice-address heuristics",
    }


def run_ingestion() -> dict[str, Any]:
    for path in (
        CMS_HOSPITAL_CSV,
        CROSSWALK_XLSX,
        FACILITY_AFFILIATION_CSV,
        DAC_CSV,
        HOSPITAL_GEOJSON_PATH,
    ):
        if not path.is_file():
            raise FileNotFoundError(f"Required input missing: {path}")

    previous_name_heuristic = PRIOR_NAME_HEURISTIC_COVERAGE

    hospitals = load_hcai_hospitals()
    crosswalk = load_crosswalk()
    cms_la = load_cms_hospitals_la()
    cms_by_ccn = load_cms_hospitals_by_ccn()
    match_results, investigation_records = match_hcai_to_ccn_via_crosswalk(
        hospitals, crosswalk, cms_by_ccn, cms_la
    )

    ccn_hospital_count: Counter[str] = Counter(
        item["ccn"]
        for item in match_results
        if item["match_status"] == "matched" and isinstance(item.get("ccn"), str)
    )
    for item in match_results:
        if (
            item["match_status"] == "matched"
            and isinstance(item.get("ccn"), str)
            and ccn_hospital_count[item["ccn"]] > 1
        ):
            item["shared_ccn_warning"] = (
                "This CCN is assigned to multiple HCAI hospitals; staffing counts describe CMS affiliations "
                "for the shared CCN, not independent hospital resources."
            )
    ccn_to_npis, affiliation_raw_rows, affiliation_hospital_rows, duplicate_affiliation_rows_removed = (
        load_ccn_to_npis(FACILITY_AFFILIATION_CSV)
    )
    dac_by_npi, dac_rows = load_dac_index(DAC_CSV)
    hospital_outputs, clinician_outputs, aggregate = build_staffing(
        hospitals, match_results, ccn_to_npis, dac_by_npi
    )

    matched = [item for item in match_results if item["match_status"] == "matched"]
    ambiguous = [item for item in match_results if item["match_status"] == "ambiguous"]
    unmatched = [item for item in match_results if item["match_status"] == "unmatched"]

    staffing_payload = {
        "dataset": "Los Angeles County HCAI hospitals with CMS affiliation-based staffing summaries",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "sources": {
            "hcai_hospital_layer": {
                "file": str(HOSPITAL_GEOJSON_PATH.relative_to(ROOT_DIR)),
                "reporting_year": 2025,
            },
            "elms_aspen_oshpd_crosswalk": {
                "file": str(CROSSWALK_XLSX.relative_to(ROOT_DIR)),
                "url": CROSSWALK_SOURCE_URL,
                "match_rule": "Unique Medicare-certified General Acute Care Hospital CCN per HCAI_ID.",
            },
            "cms_hospital_general_information": {
                "file": str(CMS_HOSPITAL_CSV.relative_to(ROOT_DIR)),
                "released": CMS_HOSPITAL_RELEASED,
                "modified": CMS_HOSPITAL_MODIFIED,
                "url": "https://data.cms.gov/provider-data/dataset/xubh-q36u",
            },
            "cms_facility_affiliation": {
                "file": str(FACILITY_AFFILIATION_CSV.relative_to(ROOT_DIR)),
                "source_note": CMS_FACILITY_AFFILIATION_SOURCE,
                "released": CMS_FACILITY_AFFILIATION_RELEASED,
                "modified": CMS_FACILITY_AFFILIATION_MODIFIED,
                "url": "https://data.cms.gov/provider-data/topics/doctors-clinicians/about",
            },
            "cms_dac_national_downloadable_file": {
                "file": str(DAC_CSV.relative_to(ROOT_DIR)),
                "released": CMS_DAC_RELEASED,
                "modified": CMS_DAC_MODIFIED,
                "url": "https://data.cms.gov/provider-data/dataset/mj5m-pzi6",
            },
            "pipeline": [
                "Map HCAI facility_id to CMS CCN via ELMS-ASPEN-OSHPD crosswalk (unique GACH CCN).",
                "Pull affiliated clinician NPIs from Facility_Affiliation.csv for matched CCNs (facility_type=Hospital).",
                "Attach DAC clinician credentials and specialties by NPI; deduplicate one profile per NPI per hospital.",
                "Aggregate category and specialty counts; do not infer live staffing levels.",
                "Name/address heuristics are investigation-only and never assign CCNs.",
            ],
        },
        "hospitals": hospital_outputs,
    }

    legacy = load_legacy_heuristic_stats(LEGACY_HEURISTIC_JSON)
    validation_checks = validate_staffing_outputs(hospital_outputs, clinician_outputs)

    remaining_unresolved = [
        record
        for record in investigation_records
        if record["match_status"] != "matched"
    ]
    remaining_ids = {record["facility_id"] for record in remaining_unresolved}
    resolved_from_prior = sorted(
        fid
        for fid in (*PRIOR_NAME_HEURISTIC_AMBIGUOUS_IDS,)
        if fid not in remaining_ids
    )
    # Heuristic-unmatched hospitals resolved when crosswalk supplies a certified GACH CCN.
    resolved_from_prior_count = (
        PRIOR_NAME_HEURISTIC_COVERAGE["unresolved_facility_count"] - len(remaining_unresolved)
    )

    metadata = {
        "generated_at_utc": staffing_payload["generated_at_utc"],
        "data_release_dates": {
            "cms_hospital_general_information_released": CMS_HOSPITAL_RELEASED,
            "cms_hospital_general_information_modified": CMS_HOSPITAL_MODIFIED,
            "cms_dac_released": CMS_DAC_RELEASED,
            "cms_dac_modified": CMS_DAC_MODIFIED,
            "cms_facility_affiliation_released": CMS_FACILITY_AFFILIATION_RELEASED,
            "cms_facility_affiliation_modified": CMS_FACILITY_AFFILIATION_MODIFIED,
            "cms_facility_affiliation_file": str(FACILITY_AFFILIATION_CSV.relative_to(ROOT_DIR)),
            "cms_dac_file": str(DAC_CSV.relative_to(ROOT_DIR)),
        },
        "hospital_matching_coverage": {
            "hcai_hospitals_total": len(hospitals),
            "matched_to_ccn": len(matched),
            "ambiguous": len(ambiguous),
            "unmatched": len(unmatched),
            "match_rate_exact": round(len(matched) / len(hospitals), 4),
            "match_method": "elms_aspen_oshpd_crosswalk_gach_ccn",
        },
        "hospital_matching_coverage_prior_name_heuristic": previous_name_heuristic,
        "hospital_matching_validation": {
            "resolved_from_prior_unresolved_count": resolved_from_prior_count,
            "resolved_from_prior_ambiguous_facility_ids": resolved_from_prior or None,
            "remaining_unresolved_count": len(remaining_unresolved),
            "remaining_unresolved_facility_ids": sorted(remaining_ids) or None,
        },
        "staffing_validation_checks": validation_checks,
        "matched_hospitals": [
            {
                "facility_id": item["facility_id"],
                "hospital_name": item["hospital_name"],
                "ccn": item["ccn"],
                "match_score": item.get("match_score"),
            }
            for item in matched
        ],
        "ambiguous_hospitals": [
            {
                "facility_id": item["facility_id"],
                "hospital_name": item["hospital_name"],
                "candidates": item.get("ambiguous_candidates"),
            }
            for item in ambiguous
        ],
        "unmatched_hospitals": [
            {
                "facility_id": item["facility_id"],
                "hospital_name": item["hospital_name"],
                "city": item.get("city"),
            }
            for item in unmatched
        ],
        "ccn_to_npi_affiliation_coverage": {
            "facility_affiliation_rows_read_total": affiliation_raw_rows,
            "facility_affiliation_hospital_rows_read": affiliation_hospital_rows,
            "unique_ccns_with_npis_in_source": len(ccn_to_npis),
            "matched_hcai_ccns_with_any_npi": sum(
                1 for item in matched if ccn_to_npis.get(item["ccn"] or "", set())
            ),
            "matched_hcai_ccns_without_npi": [
                item["ccn"]
                for item in matched
                if item["ccn"] and not ccn_to_npis.get(item["ccn"], set())
            ],
            "total_affiliated_npi_assignments": sum(
                len(ccn_to_npis.get(item["ccn"] or "", set())) for item in matched
            ),
        },
        "npi_to_dac_coverage": {
            "dac_rows_read": dac_rows,
            "unique_npis_in_dac": len(dac_by_npi),
            "affiliated_npis_on_matched_hospitals": sum(
                item["staffing_summary"]["affiliated_npi_count"]
                for item in hospital_outputs
                if item["cms_match"]["status"] == "matched"
            ),
            "affiliated_npis_with_dac_profile": sum(
                item["staffing_summary"]["dac_profile_npi_count"]
                for item in hospital_outputs
                if item["cms_match"]["status"] == "matched"
            ),
        },
        "clinician_aggregates": {
            "hospital_level_physician_md_do_sum": sum(
                item["staffing_summary"]["clinicians_by_category"]["physicians_md_do"]
                for item in hospital_outputs
            ),
            "regional_unique_physician_md_do_npi_count": validation_checks[
                "regional_unique_physician_npi_count"
            ],
            "note": validation_checks["note"],
            "physicians_by_primary_specialty_summed_across_hospitals_may_double_count": aggregate[
                "physicians_by_primary_specialty_total"
            ],
            "physicians_by_primary_specialty_regional_unique": None,
        },
        "deduplication": {
            "duplicate_affiliation_rows_removed_by_npi_dedupe": duplicate_affiliation_rows_removed,
            "duplicate_dac_rows_removed_within_npi": aggregate["duplicate_dac_rows_removed_within_npi"],
            "method": "One DAC profile per affiliated NPI per hospital; keep most complete DAC row for that NPI.",
        },
        "comparison_to_legacy_heuristic_output": {
            "legacy_dac_practice_match_file": str(LEGACY_HEURISTIC_JSON.relative_to(ROOT_DIR))
            if LEGACY_HEURISTIC_JSON.is_file()
            else None,
            "legacy_dac_practice_match_stats": legacy,
            "prior_pipeline_name_heuristic_matching": PRIOR_NAME_HEURISTIC_COVERAGE,
            "current_ccn_matched_hospitals_with_affiliation_data": sum(
                1
                for item in hospital_outputs
                if item["cms_match"]["status"] == "matched"
                and item["staffing_summary"]["affiliated_npi_count"] > 0
            ),
            "current_total_affiliated_npis": sum(
                item["staffing_summary"]["affiliated_npi_count"] for item in hospital_outputs
            ),
        },
        "investigation_report_file": str(MATCHING_INVESTIGATION_JSON.relative_to(ROOT_DIR)),
        "output_files": {},
    }

    investigation_payload = {
        "dataset": "HCAI to CMS CCN matching investigation (crosswalk + investigation-only heuristics)",
        "generated_at_utc": staffing_payload["generated_at_utc"],
        "prior_name_heuristic_unresolved_count": (
            (previous_name_heuristic or {}).get("ambiguous", 0)
            + (previous_name_heuristic or {}).get("unmatched", 0)
            if previous_name_heuristic
            else None
        ),
        "currently_unresolved": remaining_unresolved,
        "all_facilities": investigation_records,
    }

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    def _dump(payload: dict[str, Any]) -> str:
        return json.dumps(payload, indent=2, ensure_ascii=False)

    MATCHING_INVESTIGATION_JSON.write_text(_dump(investigation_payload), encoding="utf-8")
    STAFFING_JSON.write_text(_dump(staffing_payload), encoding="utf-8")
    STAFFING_CLINICIANS_JSON.write_text(
        _dump(
            {
                "dataset": "Optional deduplicated clinician records by hospital (CMS affiliation + DAC)",
                "generated_at_utc": staffing_payload["generated_at_utc"],
                "hospitals": clinician_outputs,
            }
        ),
        encoding="utf-8",
    )
    metadata["output_files"] = {
        "la_county_hospital_staffing.json": {
            "path": str(STAFFING_JSON.relative_to(ROOT_DIR)),
            "bytes": STAFFING_JSON.stat().st_size,
        },
        "la_county_hospital_staffing_metadata.json": {
            "path": str(STAFFING_METADATA_JSON.relative_to(ROOT_DIR)),
            "bytes": 0,
        },
        "la_county_hospital_staffing_clinicians_optional.json": {
            "path": str(STAFFING_CLINICIANS_JSON.relative_to(ROOT_DIR)),
            "bytes": STAFFING_CLINICIANS_JSON.stat().st_size,
        },
        "la_county_hospital_matching_investigation.json": {
            "path": str(MATCHING_INVESTIGATION_JSON.relative_to(ROOT_DIR)),
            "bytes": MATCHING_INVESTIGATION_JSON.stat().st_size,
        },
    }
    STAFFING_METADATA_JSON.write_text(_dump(metadata), encoding="utf-8")
    metadata["output_files"]["la_county_hospital_staffing_metadata.json"]["bytes"] = (
        STAFFING_METADATA_JSON.stat().st_size
    )
    STAFFING_METADATA_JSON.write_text(_dump(metadata), encoding="utf-8")

    return metadata


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    metadata = run_ingestion()
    LOGGER.info("Wrote %s", STAFFING_JSON)
    LOGGER.info("Wrote %s", STAFFING_METADATA_JSON)
    LOGGER.info(
        "Matched %s / %s hospitals; ambiguous=%s unmatched=%s",
        metadata["hospital_matching_coverage"]["matched_to_ccn"],
        metadata["hospital_matching_coverage"]["hcai_hospitals_total"],
        metadata["hospital_matching_coverage"]["ambiguous"],
        metadata["hospital_matching_coverage"]["unmatched"],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())