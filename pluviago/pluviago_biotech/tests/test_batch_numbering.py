"""
Unit tests for utils/batch_numbering.py. No site or database needed:

    python -m unittest pluviago.pluviago_biotech.tests.test_batch_numbering
"""
import unittest

from pluviago.pluviago_biotech.utils.batch_numbering import (
    make_bank_lot_code,
    make_batch_number,
    make_stage_number,
    parent_base,
    stop_code,
)

PARENT = "SG04-64-F10[8→9L]-250311-RB"


class TestStageNumber(unittest.TestCase):
    """Spec Appendix A, plus rows copied from the workbook's Stage Log."""

    def test_fr_root_flask_with_open_end_volume(self):
        self.assertEqual(
            make_stage_number("SG04", 1, "F0.1", 0.1, None, "2025-06-25", "FR"),
            "SG04-01-F0.1[0.1→?L]-250625-FR",
        )

    def test_rb_scale_up_nests_one_level(self):
        parent = PARENT + "(SG04-01-F1[1→2L]-250101-FR)"
        self.assertEqual(
            make_stage_number("SG04", 18, "P25", 15, 20, "2025-03-28", "RB", parent_base(parent)),
            f"SG04-18-P25[15→20L]-250328-RB({PARENT})",
        )

    def test_bk_references_bank_lot(self):
        self.assertEqual(
            make_stage_number("SG01", 8, "P25", 14, 21, "2024-03-01", "BK", "BK01-05-P25-240207"),
            "SG01-08-P25[14→21L]-240301-BK(BK01-05-P25-240207)",
        )

    def test_dc_without_parent(self):
        self.assertEqual(
            make_stage_number("SG03", 27, "F0.5", 0.05, 0.5, "2023-07-01", "DC"),
            "SG03-27-F0.5[0.05→0.5L]-230701-DC",
        )

    def test_revival_plate_has_no_volume(self):
        self.assertEqual(
            make_stage_number("SG01", 81, "PL", None, None, "2026-08-10", "FR", suffix="P1"),
            "SG01-81-PL-260810-FR-P1",
        )

    def test_revival_10ml_starts_at_zero(self):
        self.assertEqual(
            make_stage_number("SG01", 81, "F0.01", 0, 0.01, "2026-08-15", "DC", suffix="M10"),
            "SG01-81-F0.01[0→0.01L]-260815-DC-M10",
        )

    def test_fr_never_takes_a_parent_ref(self):
        self.assertEqual(
            make_stage_number("SG01", 2, "F1", 2.4, None, "2023-01-27", "FR", "IGNORED"),
            "SG01-02-F1[2.4→?L]-230127-FR",
        )

    def test_same_run_sub_lot_has_no_parent_ref(self):
        self.assertEqual(
            make_stage_number("SG01", 4, "F0.5", 0.3, 0.3, "2023-02-01", "RB", suffix="1"),
            "SG01-04-F0.5[0.3→0.3L]-230201-RB-1",
        )


class TestStopCode(unittest.TestCase):
    """Decision table from the client's Batch Stop-Code Rules."""

    def test_decision_table(self):
        cases = [
            ("Pending", "Clean", "Flask", ""),
            ("Pending", "Contaminated", "Flask", ""),
            ("Scale Up", "Clean", "25L PBR", "C"),
            ("Harvest", "Clean", "6600L PBR", "C"),
            ("Harvest", "Clean", "925L PBR", "H"),
            ("Harvest", "Clean", "275L PBR", "H"),
            ("Dispose", "Clean", "Flask", "T"),
            ("Harvest", "Contaminated", "6600L PBR", "T"),
            ("Bank", "Clean", "25L PBR", "B"),
        ]
        for decision, contamination, stage, expected in cases:
            with self.subTest(decision=decision, contamination=contamination, stage=stage):
                self.assertEqual(stop_code(decision, contamination, stage), expected)

    def test_unconfirmed_contamination_is_not_a_failure(self):
        for status in ("Suspect", "Under Investigation"):
            self.assertEqual(stop_code("Scale Up", status, "Flask"), "C")

    def test_batch_number_appends_only_when_set(self):
        number = "SG01-02-F1[2.4→?L]-230127-FR"
        self.assertEqual(make_batch_number(number, "T"), number + "-T")
        self.assertEqual(make_batch_number(number, ""), number)


class TestBankLotCode(unittest.TestCase):
    def test_code(self):
        self.assertEqual(
            make_bank_lot_code("SG04", 20, "P25", "2025-10-28"), "BK04-20-P25-251028"
        )


if __name__ == "__main__":
    unittest.main()
