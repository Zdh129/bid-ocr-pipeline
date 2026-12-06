"""Regression and adversarial ownership checks for source-table overlays."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import unittest

from ocr_suite.export.lineage import analyses, load, replay_overlay
from ocr_suite.export.reader import _check_overlay

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "test_run/v2_round2/table_lineage"
OUT = ROOT / "test_run/consolidation_20261125/export/lineage_tests"


class LineageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.by_page, cls.diagnosis = analyses(FIXTURE / "traces", ROOT / "test_run/v2_candidate_run/prediction.json")
        cls.tables = [t for tables in cls.by_page.values() for t in tables]
        cls.derived = [t for t in cls.tables if t["derived_overlay"]]
        cls.trace = load(FIXTURE / "traces/F04/trace.json")
        marker = next(k for k, v in cls.trace["source_tables"].items() if v["source_local_page"] == 2)
        cls.source = cls.trace["source_tables"][marker]
        cls.before = cls.trace["stages"]["layout_prior_before"][marker]["text"]
        cls.after = cls.trace["stages"]["layout_prior_after"][marker]["text"]
        cls.final = cls.trace["stages"]["final"][marker]["text"]
        cls.rule_source = cls.trace["layout_prior_source"]

    def test_all_57_have_observed_source_ids_and_four_are_separate_derived_class(self):
        index = load(FIXTURE / "traces/index.json")
        self.assertEqual(index["pages"], 143)
        self.assertEqual(index["tables"], 57)
        self.assertTrue(index["all_final_objects_equal_after_strip"])
        self.assertEqual(sum(t["mapping_class"] == "source_text_exact" for t in self.tables), 42)
        self.assertEqual(len(self.derived), 4)
        self.assertEqual(sum(t["mapping_class"] == "source_id_only_cell_mapping_unverified" for t in self.tables), 11)

    def test_derived_404_cells_preserve_original_cells_and_unknown_probability(self):
        self.assertEqual(sum(len(t["derived_overlay"]["cells"]) for t in self.derived), 404)
        for table in self.derived:
            overlay = table["derived_overlay"]
            original_cells = sorted(table["source_table"]["cells"], key=lambda c: (c["row"], c["col"]))
            self.assertEqual([c["source_cell"] for c in overlay["cells"]], original_cells)
            self.assertTrue(all(c["confidence"] is None for c in overlay["cells"]))
            self.assertEqual(overlay["human_review_status"], "unreviewed")
            self.assertTrue(overlay["needs_review"])
        self.assertEqual(sum(len(c["edits"]) for t in self.derived for c in t["derived_overlay"]["cells"]), 4)

    def test_inserted_symbol_is_not_forged_as_a_source_cell(self):
        self.assertIsNone(replay_overlay(self.source, self.before, self.after + "⊗", self.final + "⊗", self.rule_source))

    def test_same_character_bag_reordering_is_not_cell_alignment(self):
        self.assertIsNone(replay_overlay(self.source, self.before, self.after[::-1], self.final[::-1], self.rule_source))

    def test_tampered_source_owner_is_rejected_by_portable_reader(self):
        overlay = copy.deepcopy(next(t["derived_overlay"] for t in self.derived if t["source_block_id"] == "b-002-001"))
        cell = next(c for c in overlay["cells"] if c["edits"])
        cell["edits"][0]["source_cell_character_offset"] = -1
        with self.assertRaises(ValueError):
            _check_overlay(overlay, self.final)

    def test_tampered_final_spans_are_rejected_by_portable_reader(self):
        overlay = copy.deepcopy(next(t["derived_overlay"] for t in self.derived if t["source_block_id"] == "b-002-001"))
        cell = next(c for c in overlay["cells"] if c["final_text_spans"])
        cell["final_text_spans"] = [[0, 1]]
        with self.assertRaises(ValueError):
            _check_overlay(overlay, self.final)

    def test_wrong_frozen_rule_hash_is_rejected_before_execution(self):
        source = {**self.rule_source, "sha256": "0" * 64}
        with self.assertRaises(ValueError):
            replay_overlay(self.source, self.before, self.after, self.final, source)

    def test_new_non_rule_glyph_is_rejected(self):
        self.assertIsNone(replay_overlay(self.source, self.before, self.after + "A", self.final + "A", self.rule_source))


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(LineageTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    report = {"passed": result.wasSuccessful(), "tests_run": result.testsRun,
              "failures": len(result.failures), "errors": len(result.errors),
              "network_calls": 0, "new_OCR_cost_cny": 0}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "tests_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
