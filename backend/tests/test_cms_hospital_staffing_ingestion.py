"""Tests for CMS affiliation-based hospital staffing ingestion helpers."""

import unittest

from app import cms_hospital_staffing_ingestion as staffing


class CmsStaffingHelperTests(unittest.TestCase):
    def test_select_gach_ccn_requires_medicare_certification(self) -> None:
        import pandas as pd

        rows = pd.DataFrame(
            [
                {
                    "CCN_NORM": None,
                    "FACNAME": "TEST HOSPITAL",
                    "FAC_TYPE_DESCRIPTION": "GENERAL ACUTE CARE HOSPITAL",
                    "LICENSED_CERTIFIED": "LICENSED ONLY",
                }
            ]
        )
        ccn, reasons, _ = staffing.select_gach_ccn_from_crosswalk(rows)
        self.assertIsNone(ccn)
        self.assertIn("gach_present_but_licensed_only_without_medicare_certification", reasons)
    def test_normalize_ccn_zero_pads(self) -> None:
        self.assertEqual(staffing.normalize_ccn("50056"), "050056")
        self.assertEqual(staffing.normalize_ccn("050056"), "050056")

    def test_classify_clinician_categories(self) -> None:
        self.assertEqual(
            staffing.classify_clinician({"credential": "MD", "primary_specialty": "INTERNAL MEDICINE"}),
            "physicians_md_do",
        )
        self.assertEqual(
            staffing.classify_clinician({"credential": "RN", "primary_specialty": staffing.NP_PRIMARY}),
            "nurse_practitioners",
        )


if __name__ == "__main__":
    unittest.main()