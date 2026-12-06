"""Consumer-proof boundary tests against the actual frozen implementations."""
from __future__ import annotations
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ocr_suite.core import engine as E
from .adapter import (block_original_raw, plan_original_empty,
                      potential_vertical_duplicate_pairs, simulate_B_only_vertical)
from .scanner import forbid_target_paths, verify_consumer_sources

ROOT = Path(__file__).resolve().parents[3]


class ConsumerProofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        E.prepare_modules(ROOT / "repo_fixed")
        from baidu_ocr.postprocess import vertical_margin
        import dedup, layout_prior, consistency_check, eseal, phys_order, v3_layers
        cls.V, cls.D = vertical_margin, dedup
        cls.LP, cls.CC, cls.ES, cls.PO, cls.N = layout_prior, consistency_check, eseal, phys_order, v3_layers
        verify_consumer_sources()

    def page(self, *texts):
        return {"sections": [{"section": "body", "text": t} for t in texts], "seal": "retained seal"}

    def block(self, **changes):
        return {"id": "arbitrary-source-block", "page": 1, "type": "paragraph", "text": "甲乙丙",
                "bbox": [10, 10, 18, 100], "reading_order": 1, "verification_status": "auto_passed", **changes}

    def strip(self, **changes):
        return {"page": 1, "side": "L", "box_px": [28, 28, 50, 280], **changes}

    def test_only_exact_empty_non_table_sections_admit(self):
        for page in (self.page(""), self.page("", ""), self.page()):
            result = plan_original_empty({"1": page}, {"blocks": []}, {"1": "independent-id"})
            self.assertEqual(result["dropped_local_pages"], [1])
        for page in (self.page(" "), self.page("\n"), self.page("x"), self.page(None), {"sections": None},
                     {"sections": [{}]}, {"sections": [{"section": "table", "text": ""}]}):
            self.assertFalse(plan_original_empty({"1": page}, {"blocks": []}, {"1": "x"})["dropped_local_pages"])

    def test_B_table_keeps_original_even_when_output_empty(self):
        result = plan_original_empty({"1": self.page("")}, {"blocks": [self.block(type="table")]}, {"1": "x"})
        self.assertFalse(result["dropped_local_pages"])

    def test_actual_empty_late_consumers_ignore_future_original_content(self):
        page = self.page("")
        for text in ("X", "CNAS", "完税证明", "发票专用章", "价税合计项目名称", "甲乙丙"):
            chars = [{"ch": ch, "bbox": [i, 0, i+1, 1]} for i, ch in enumerate(text)]
            self.assertEqual(self.LP.apply_page(page, achars=chars)[0], page)
            self.assertEqual(self.CC.check_page(page, alts=[text])[0], page)
            self.assertEqual(self.ES.clean_page(page, [text], [text])[0], page)
            # n=0 returns before touching any unit fields or probabilities.
            self.assertEqual(self.PO.reorder(page, [{"malformed": True}])[0], page)
            self.assertEqual(self.N.noise_page(page, [{"malformed": True}], {})[0], page)

    def test_raw_guard_handles_three_digit_pages_and_retained_reads(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary);raw = folder / "raw";raw.mkdir()
            omitted = raw / "p100_main_accurate.json";omitted.write_text("synthetic")
            retained = raw / "p01_main_accurate.json";retained.write_text("retained")
            with block_original_raw(folder, {"name": "planning"}):
                with self.assertRaises(RuntimeError):omitted.read_text()
                with self.assertRaises(RuntimeError):open(retained).read()
            with block_original_raw(folder, {"name": "execution", "dropped": {100}}):
                self.assertEqual(retained.read_text(), "retained")
                with self.assertRaises(RuntimeError):omitted.read_text()

    def test_explicit_target_guard_blocks_both_read_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            file = Path(temporary) / "target.json";file.write_text("synthetic")
            with forbid_target_paths([file]) as report:
                with self.assertRaises(RuntimeError):file.read_bytes()
                with self.assertRaises(RuntimeError):open(file).read()
            self.assertEqual(len(report["target_read_attempts"]), 2)

    def test_vertical_B_inside_is_independent_of_every_future_read(self):
        document = {"blocks": [self.block()]};unit = self.strip()
        self.assertEqual(simulate_B_only_vertical(document, [unit])["all_B_inside_local_pages"], [1])
        expected = copy.deepcopy(document);self.V.apply(expected, [{**unit, "reads": {}, "best": None}], [])
        for text in ("", "wrong", "different source text", "甲乙丙"):
            for probability in (0, .79, .8, 1):
                actual = copy.deepcopy(document)
                self.V.apply(actual, [{**unit, "reads": {"cw": {"text": text, "prob": probability}}, "best": {"text": text, "prob": probability}}], [])
                self.assertEqual(actual, expected)

    def test_missing_rejected_table_and_wide_B_never_prove(self):
        for blocks in ([], [self.block(type="table")], [self.block(verification_status="rejected")],
                       [self.block(bbox=[0, 10, 100, 100])]):
            self.assertFalse(simulate_B_only_vertical({"blocks": blocks}, [self.strip()])["all_B_inside_local_pages"])

    def test_whole_page_induction_rejects_one_unknown_strip(self):
        document = {"blocks": [self.block()]}
        units = [self.strip(box_px=[500, 28, 520, 280]), self.strip()]
        proof = simulate_B_only_vertical(document, units)
        self.assertTrue(proof["strips"][0]["OCR_text_needed_by_vertical_margin"])
        self.assertFalse(proof["all_B_inside_local_pages"])

    def test_overlapping_known_strips_simulate_the_actual_updated_state(self):
        document = {"blocks": [self.block()]};units = [self.strip(), self.strip()]
        self.assertEqual(simulate_B_only_vertical(document, units)["all_B_inside_local_pages"], [1])
        expected = copy.deepcopy(document);self.V.apply(expected, [{**u, "best": None} for u in units], [])
        actual = copy.deepcopy(document);self.V.apply(actual, [{**u, "best": {"text": "wrong", "prob": 1}} for u in units], [])
        self.assertEqual(actual, expected)

    def test_no_potential_dedup_pairs_means_any_reads_cannot_delete(self):
        fixtures = [self.page("ABCDEFGHIJ"), self.page("ABC", "完全不同的汉字内容"), self.page("ABC\nDEF", "ABC"), self.page("A", "B")]
        for page in fixtures:
            self.assertFalse(potential_vertical_duplicate_pairs(page))
            for text in ("", "ABC", "ABCDEFGHIJ", "完全不同的汉字内容"):
                actual, _ = self.D.dedup({"1": page}, [{"page": 1, "reads": {"cw": {"text": text}}}])
                self.assertEqual(actual, {"1": page})

    def test_dedup_pair_counterexample_keeps_vertical_calls(self):
        page = self.page("ABCDEFGHIJ", "BCDE")
        self.assertTrue(potential_vertical_duplicate_pairs(page))
        actual, log = self.D.dedup({"1": page}, [{"page": 1, "reads": {"cw": {"text": "ABCDEFGHIJ"}}}])
        self.assertNotEqual(actual, {"1": page});self.assertTrue(log)

    def test_changed_consumer_implementation_invalidates_proof(self):
        with patch.object(E, "sha", return_value="changed"):
            with self.assertRaises(ValueError):verify_consumer_sources()


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ConsumerProofTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    out = ROOT / "test_run/v2_cost_round5/consumer_pruning/unit_tests.json"
    E.write_json(out, {"tests": result.testsRun, "status": "passed" if result.wasSuccessful() else "failed",
                       "failures": len(result.failures), "errors": len(result.errors), "new_API_calls": 0})
    if not result.wasSuccessful():raise SystemExit(1)
