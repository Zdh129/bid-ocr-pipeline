"""Decision unit/negative tests; no actual OCR/provider response is invented."""
from __future__ import annotations
import copy
import unittest
from . import router as R


class RouterTests(unittest.TestCase):
    def setUp(self):
        text = "这是公开的普通说明正文用于验证通用识别和结构化文字一致性的实验规则" * 4
        self.doc = {"pages": [{"page_number": 1, "width": 600, "height": 800}],
                    "blocks": [{"page": 1, "reading_order": 0, "type": "paragraph", "id": "b1", "bbox": [50, 50, 550, 600], "text": text}]}
        self.page = {"page": 1, "image_ref": "not_read_by_decision", "width_px": 1667, "height_px": 2223,
                     "local_seal_boxes": [], "local_table_boxes": []}
        self.cheap = {"words_result": [{"words": text[i:i+20], "location": {"left": 50, "top": 50+(i//20)*40, "width": 600, "height": 30}, "probability": {"average": .999}} for i in range(0, len(text), 20)]}
    def decision(self, cheap=None, missing=0, mode="balanced", doc=None):
        before = R.prefilter(doc or self.doc, self.page, mode)
        return R.decide(before, cheap or self.cheap, self.page, missing, mode)
    def test_exact_high_confidence_simple_body_accepts(self):
        self.assertTrue(self.decision()["accept_general_without_high_A"])
    def test_character_change_requires_high_A(self):
        altered = copy.deepcopy(self.cheap);altered["words_result"][0]["words"] += "错"
        self.assertFalse(self.decision(altered)["accept_general_without_high_A"])
    def test_coverage_gap_always_falls_back(self):
        self.assertFalse(self.decision(missing=1)["accept_general_without_high_A"])
    def test_missing_probability_never_means_confidence(self):
        altered = copy.deepcopy(self.cheap);altered["words_result"][0].pop("probability")
        self.assertFalse(self.decision(altered)["accept_general_without_high_A"])
    def test_bad_coordinate_frame_requires_high_A(self):
        altered = copy.deepcopy(self.cheap);altered["words_result"][0]["location"]["left"] = 9999
        self.assertFalse(self.decision(altered)["accept_general_without_high_A"])
    def test_B_table_is_not_body(self):
        doc = copy.deepcopy(self.doc);doc["blocks"][0]["type"] = "table"
        self.assertFalse(self.decision(doc=doc)["accept_general_without_high_A"])
    def test_strict_critical_is_rejected_before_paid_cheap_attempt(self):
        doc = copy.deepcopy(self.doc);doc["blocks"][0]["text"] += "型号：TEST-001"
        self.assertFalse(R.prefilter(doc, self.page, "strict_critical")["eligible_for_cheap_attempt"])
    def test_expensive_confidence_cannot_enter_metadata_allowlist(self):
        source = {"page": 1, "image_ref": "x", "width_px": 1000, "height_px": 1500,
                  "old_recognized_text": "not_allowed", "coverage": {"still_missing": []}, "n_words_main": 999,
                  "route": {"api": "accurate", "seal_boxes": [], "tables": []}}
        value = R.metadata_only_page(source)
        self.assertNotIn("coverage", value);self.assertNotIn("old_recognized_text", value);self.assertNotIn("n_words_main", value)
    def test_high_price_answer_not_an_input_to_decision(self):
        import inspect
        self.assertEqual(list(inspect.signature(R.decide).parameters), ["prefilter_report", "cheap", "page", "coverage_missing_count", "mode"])


if __name__ == "__main__": unittest.main()
