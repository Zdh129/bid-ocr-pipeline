"""Native source-only candidate API, kept experimental until independent review.

No cloud fields are accepted. Confidence is deliberately omitted because native
glyph extraction/geometry is not calibrated recognition correctness.
"""
from __future__ import annotations
import copy
from pathlib import Path

import pymupdf as fitz

from .common import sha, norm
from .gate import source_probe, clean_body_gate, inspect_table
TABLE_RULE = Path(__file__).with_name("table_rules.py")
TABLE_SHA = 'f61103e8f6da32c3e08a229e4d01677c398bab8975429bebb952c7aef57b3b39'


def recognize_native_page(native_pdf, page_number, *, expected_pdf_sha256=None):
    path = Path(native_pdf).resolve()
    actual_sha = sha(path)
    if expected_pdf_sha256 and actual_sha != expected_pdf_sha256:
        raise ValueError("Native PDF input changed")
    if sha(TABLE_RULE) != TABLE_SHA:
        raise ValueError("Frozen native table rule changed")
    with fitz.open(path) as doc:
        page = doc[int(page_number)-1]
        probe, text = source_probe(page)
        table_info, table_text, structure = inspect_table(page, probe)
        body_info = clean_body_gate(probe)
        if not table_info["enabled"] and not body_info["enabled"]:
            return {"eligible": False, "source_probe": probe, "strict_table": table_info, "plain_body": body_info,
                    "native_pdf": str(path), "native_pdf_sha256": actual_sha, "source_page": int(page_number)}
        blocks = []
        table_box = fitz.Rect(table_info["table_bbox"]) if table_info["enabled"] else None
        outside = []
        for block in page.get_text("rawdict")["blocks"]:
            for line in block.get("lines", []):
                chars, boxes = [], []
                for span in line.get("spans", []):
                    for char in span.get("chars", []):
                        box = fitz.Rect(char["bbox"])
                        if table_box is None or not table_box.contains(fitz.Point((box.x0+box.x1)/2, (box.y0+box.y1)/2)):
                            chars.append(char["c"]);boxes.append(box)
                line_text = "".join(chars)
                if norm(line_text):
                    outside.append({"text": line_text, "bbox": [min(b.x0 for b in boxes), min(b.y0 for b in boxes), max(b.x1 for b in boxes), max(b.y1 for b in boxes)]})
        items = [(b["bbox"][1], b["bbox"][0], "paragraph", b) for b in outside]
        if table_box is not None:
            grid_text = "\n".join("\t".join(c["text"] for c in sorted((c for c in structure["cells"] if c["row"] == row), key=lambda c:c["col"])) for row in range(structure["n_rows"]))
            items.append((table_box.y0, table_box.x0, "table", {"text": grid_text, "bbox": list(table_box), "table": structure}))
        for index, (_, _, kind, data) in enumerate(sorted(items, key=lambda x:(x[0], x[1]))):
            block = {"id": f"native-{page_number}-{index}", "page": int(page_number),
                     "bbox": data["bbox"], "bbox_unit": "pt", "type": kind,
                     "reading_order": index, "text": data["text"], "source": "rule",
                     "verification_status": "needs_review", "needs_review": True,
                     "provider": "PyMuPDF_native_source", "confidence_origin": "not_available"}
            if kind == "table":block["table"] = copy.deepcopy(data["table"])
            blocks.append(block)
        final_text = table_text if table_box is not None else text
        section = "table" if table_box is not None else "body"
        return {"eligible": True, "route": "strict_native_table" if table_box is not None else "plain_native_body",
                "native_pdf": str(path), "native_pdf_sha256": actual_sha, "source_page": int(page_number),
                "page_geometry": {"page_number": int(page_number), "width": page.rect.width, "height": page.rect.height, "unit": "pt", "rotation": page.rotation},
                "source_probe": probe, "strict_table": table_info, "plain_body": body_info,
                "prediction": {"sections": [{"section": section, "text": final_text}], "text": final_text, "seal": ""},
                "blocks": blocks, "table_structure": structure,
                "cloud_geometry_dependency": False, "cloud_text_dependency": False,
                "API_calls": 0, "human_verified": False,
                "stamp_semantics": "No seal borrowed or asserted; full source page remains evidence, native semantics need review"}
