from __future__ import annotations

import copy
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw

from ocr_suite.core import engine as E
from ocr_suite.rules.quality import certificate_evidence, grid_rows, horizontal_rule_evidence, quality_guards, protected_table_rows

ROOT = Path(__file__).resolve().parents[3]


def title_units(title="质量管理体系认证证书", probability=.99, height=30, field="有效期至"):
    def unit(text, y, h=10, p=.99):
        return {"t": text, "x": 10, "y": y, "h": h, "prob": p, "vert": False}
    return [unit(title, 10, height, probability), unit("普通段落", 60), unit(field, 100), unit("底部", 190)]


def table_grid(ids=("1", "2", "3")):
    cells = [{"row": r, "col": c, "rowspan": 1, "colspan": 1,
              "text": ids[r] if c == 0 else f"内容{r}{c}",
              "bbox": [10+c*30, 10+r*20, 40+c*30, 30+r*20]}
             for r in range(3) for c in range(3)]
    return {"n_rows": 3, "n_cols": 3, "cells": cells}


class QualityGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        E.install_offline_guard()
        E.prepare_modules(ROOT / "repo_fixed")

    def test_certificate_requires_large_confident_title_and_field(self):
        self.assertIsNotNone(certificate_evidence({}, title_units()))
        self.assertIsNone(certificate_evidence({}, title_units(probability=.5)))
        self.assertIsNone(certificate_evidence({}, title_units(height=10)))
        self.assertIsNone(certificate_evidence({}, title_units(field="介绍文字")))
        self.assertIsNone(certificate_evidence({}, title_units(title="产品宣传彩页")))

    def test_grid_rejects_merged_multirecord_identifier(self):
        self.assertIsNotNone(grid_rows(table_grid()))
        self.assertIsNone(grid_rows(table_grid(("1\n2", "3\n4", "5\n6"))))

    def test_grid_rejects_nonunique_or_nonmonotone_record_ids(self):
        self.assertIsNone(grid_rows(table_grid(("1", "1", "2"))))
        self.assertIsNone(grid_rows(table_grid(("3", "2", "1"))))

    def test_grid_rejects_missing_and_spanned_cells(self):
        table = table_grid()
        table["cells"].pop()
        self.assertIsNone(grid_rows(table))
        table = table_grid()
        table["cells"][0]["rowspan"] = 2
        self.assertIsNone(grid_rows(table))

    def test_source_rulings_are_required_at_both_borders(self):
        mask = np.zeros((100, 200), dtype="uint8")
        self.assertIsNone(horizontal_rule_evidence(mask, [10, 20, 190, 60], 1))
        mask[20, 10:190] = 255
        self.assertIsNone(horizontal_rule_evidence(mask, [10, 20, 190, 60], 1))
        mask[60, 10:190] = 255
        self.assertIsNotNone(horizontal_rule_evidence(mask, [10, 20, 190, 60], 1))

    def test_already_flattened_two_ids_are_rejected_by_physical_id_lines(self):
        import layer1 as L1
        table = table_grid(("12", "34", "56"))
        doc = {"blocks": [{"id": "table0", "type": "table", "page": 1,
                           "bbox": [10, 10, 100, 70], "table": table}]}
        prediction = {"1": {"sections": [{"section": "table", "text": "\n".join(
            " ".join(c["text"] for c in table["cells"] if c["row"] == r) for r in range(3))}]}}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            image = Image.new("RGB", (310, 240), "white")
            draw = ImageDraw.Draw(image)
            for r in range(4):
                draw.line((round(10*L1.PX), round((10+r*20)*L1.PX), round(100*L1.PX), round((10+r*20)*L1.PX)), fill="black", width=2)
            image.save(path / "page.png")
            (path / "call_summary.json").write_text(json.dumps({"pages": [{"page": 1, "image_ref": str(path / "page.png")}]}))
            source = []
            for r, text in enumerate(("12", "34", "56")):
                for i, digit in enumerate(text):
                    source.append({"t": digit, "x0": 15*L1.PX, "x1": 23*L1.PX,
                                   "y0": (13+r*20+i*7)*L1.PX, "y1": (17+r*20+i*7)*L1.PX})
            old = L1.a_lines
            L1.a_lines = lambda *args: source
            try:
                self.assertEqual(protected_table_rows(prediction, doc, path), [])
            finally:
                L1.a_lines = old

    def test_certificate_changes_only_B_E_flags_and_records_reversible_outputs(self):
        import v3_layers as V3
        calls = []
        old = V3.noise_page
        def original(pg, units, cfg):
            calls.append(dict(cfg))
            return {**pg, "sections": [{"section": "body", "text": "deleted" if cfg["第三版B_认可标志页脚"] else "retained"}]}, {"flags": dict(cfg)}
        V3.noise_page = original
        cfg = {"第三版B_认可标志页脚": True, "第三版E_页首英文徽标": True,
               "第三版C_低置信度英文杂字": True, "第三版D_超大字低置信度": True}
        pg = {"sections": [{"section": "body", "text": "input"}], "seal": ""}
        try:
            with tempfile.TemporaryDirectory() as temp:
                with quality_guards(temp, certificate=True) as audit:
                    output, _ = V3.noise_page(pg, title_units(), cfg)
                self.assertEqual(output["sections"][0]["text"], "retained")
                self.assertTrue(calls[1]["第三版C_低置信度英文杂字"])
                self.assertTrue(calls[1]["第三版D_超大字低置信度"])
                self.assertFalse(calls[1]["第三版B_认可标志页脚"])
                self.assertFalse(calls[1]["第三版E_页首英文徽标"])
                self.assertEqual(audit["certificate_operations"][0]["full_input"], pg)
                self.assertEqual(audit["certificate_operations"][0]["original_proposal"]["sections"][0]["text"], "deleted")
        finally:
            V3.noise_page = old

    def test_context_restores_functions_on_failure(self):
        import v3_layers as V3
        import layer1 as L1
        before = (V3.noise_page, V3.layer_noise, L1.apply)
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(RuntimeError):
                with quality_guards(temp, certificate=True, table=True):
                    raise RuntimeError("synthetic stop")
        self.assertEqual((V3.noise_page, V3.layer_noise, L1.apply), before)


if __name__ == "__main__":
    unittest.main()
