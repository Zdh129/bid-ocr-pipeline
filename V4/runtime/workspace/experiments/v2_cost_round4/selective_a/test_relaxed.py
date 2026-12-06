from __future__ import annotations
import copy
import unittest
from . import relaxed_router as R


class RelaxedTests(unittest.TestCase):
    def setUp(self):
        text = "这是一段用于测试结构化正文识别和回退规则的普通说明文字。" * 12 + "日期2026年11月25日，金额100.00元，型号AP-9950。"
        self.doc = {"pages": [{"page_number": 1, "width": 600, "height": 800}], "blocks": [{"page": 1, "reading_order": 0, "type": "paragraph", "id": "b1", "bbox": [50, 50, 550, 600], "text": text}]}
        self.page = {"page": 1, "width_px": 1667, "height_px": 2223, "local_seal_boxes": [], "local_table_boxes": []}
        self.raw = {"words_result": [{"words": text[i:i+40], "location": {"left": 50, "top": 50+i, "width": 1000, "height": 30}, "probability": {"average": .98, "min": .2}} for i in range(0, len(text), 40)]}
        self.namespace = R.frozen_router_namespace("relaxed_99_97_85")
        self.before = self.namespace.prefilter(self.doc, self.page)
    def test_preset_accepts_explicit_low_character_min_without_claiming_no_reread(self):
        d = R.decide(self.before, self.raw, self.page, 0)
        self.assertTrue(d["accept_general_without_high_A"]);self.assertEqual(d["minimum_reported_character_probability"],.2)
    def test_changed_protected_number_rejected_even_when_text_similarity_high(self):
        raw=copy.deepcopy(self.raw)
        for w in raw["words_result"]:w["words"]=w["words"].replace("100.00","100.01")
        self.assertFalse(R.decide(self.before,raw,self.page,0)["accept_general_without_high_A"])
    def test_model_identifier_change_rejected(self):
        raw=copy.deepcopy(self.raw)
        for w in raw["words_result"]:w["words"]=w["words"].replace("AP-9950","BP-9950")
        self.assertFalse(R.decide(self.before,raw,self.page,0)["accept_general_without_high_A"])
    def test_unknown_character_probability_not_high(self):
        raw=copy.deepcopy(self.raw);raw["words_result"][0]["probability"].pop("min")
        self.assertFalse(R.decide(self.before,raw,self.page,0)["accept_general_without_high_A"])
    def test_coverage_gap_rejected(self):
        self.assertFalse(R.decide(self.before,self.raw,self.page,1)["accept_general_without_high_A"])
    def test_namespace_does_not_mutate_original_thresholds(self):
        from . import router
        self.assertNotIn("relaxed_99_97_85",router.THRESHOLDS)
    def test_B_geometry_is_still_required(self):
        doc=copy.deepcopy(self.doc);doc["blocks"][0]["type"]="table"
        self.assertFalse(self.namespace.prefilter(doc,self.page)["eligible_for_cheap_attempt"])


if __name__=="__main__":unittest.main()
