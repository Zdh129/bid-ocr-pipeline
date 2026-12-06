"""Native source-structure gate; unchanged existing thresholds."""
from __future__ import annotations
import unicodedata
import pymupdf as fitz
from .common import norm
from .table_rules import reorder_single_table

def source_probe(page):
    """Structural features only, without page IDs, paid OCR or expected text."""
    canvas = page.rect * page.derotation_matrix
    traces = page.get_texttrace()
    fonts = page.get_fonts(full=True)
    native = page.get_text("text", sort=True)
    source = page.get_text("text", sort=False)
    unembedded = [f[3] for f in fonts if f[1] in ("n/a", "") and
                  (f[2].startswith("CID") or any(x in f[3].lower() for x in ("song", "sim", "hei", "cjk", "ming", "fang")))]
    nonhorizontal = sum(len(s.get("chars") or []) for s in traces if abs(s.get("dir", (1, 0))[0]-1) > .01 or abs(s.get("dir", (1, 0))[1]) > .01)
    invisible = sum(len(s.get("chars") or []) for s in traces if s.get("type") == 3 or s.get("opacity", 1) <= .01)
    outside = sum(1 for s in traces for c in s.get("chars") or [] if not canvas.intersects(fitz.Rect(c[3])))
    unknown = sum(c == "\ufffd" or unicodedata.category(c) == "Co" for c in norm(native))
    colored = sum(len(s.get("chars") or []) for s in traces if max(s.get("color", (0, 0, 0)))-min(s.get("color", (0, 0, 0))) > .02)
    return {"rotation": page.rotation, "native_characters": len(norm(native)),
            "raster_images": len(page.get_image_info()), "drawings": len(page.get_drawings()),
            "annotations": sum(1 for _ in page.annots() or []), "widgets": sum(1 for _ in page.widgets() or []),
            "nonhorizontal_text_chars": nonhorizontal, "invisible_text_chars": invisible,
            "outside_canvas_text_chars": outside, "unembedded_cjk_fonts": unembedded,
            "unknown_codepoints": unknown, "colored_text_characters": colored,
            "source_and_position_order_equal": norm(native) == norm(source)}, native

def clean_body_gate(probe):
    reasons = []
    if probe["native_characters"] < 40: reasons.append("insufficient_native_text")
    for key in ("rotation", "raster_images", "drawings", "annotations", "widgets", "nonhorizontal_text_chars", "invisible_text_chars", "outside_canvas_text_chars", "unembedded_cjk_fonts", "unknown_codepoints", "colored_text_characters"):
        if probe[key]: reasons.append(key)
    if not probe["source_and_position_order_equal"]: reasons.append("source_position_order_disagree")
    return {"enabled": not reasons, "reasons": reasons,
            "scope": "black/gray plain native text; no diagram/image/vector drawing/annotation/interactive field"}

def inspect_table(page, probe):
    info, text = reorder_single_table(page, probe)
    cells = info.pop("structured_table", None)
    if not info["enabled"]:
        return info, text, None
    reasons = []
    if probe["annotations"] or probe["widgets"]: reasons.append("annotations_or_widgets")
    if probe["colored_text_characters"]: reasons.append("colored_native_text_requires_review")
    tables = [t for t in page.find_tables(strategy="lines_strict").tables if t.row_count >= 2 and t.col_count >= 2]
    table = next(t for t in tables if list(t.bbox) == info["table_bbox"])
    if any(box is None for row in table.rows for box in row.cells): reasons.append("merged_or_missing_cells")
    bbox = fitz.Rect(table.bbox)
    for drawing in page.get_drawings():
        if drawing.get("fill") is not None:
            reasons.append("filled_vector_shape_requires_review");break
        if drawing.get("width", 1) > 2:
            reasons.append("heavy_vector_stroke_requires_review");break
        expanded = bbox + (-2, -2, 2, 2)
        if not expanded.contains(fitz.Rect(drawing["rect"])):
            reasons.append("vector_shape_outside_table");break
        for item in drawing["items"]:
            if item[0] == "l":
                a, b = item[1], item[2]
                if abs(a.x-b.x) > .1 and abs(a.y-b.y) > .1:
                    reasons.append("nonaxis_vector_shape");break
            elif item[0] != "re":
                reasons.append("curved_or_unclassified_vector_shape");break
    if reasons:
        return {**info, "enabled": False, "reasons": sorted(set(reasons)), "frozen_gate_would_accept": True}, None, None
    structure = {"n_rows": table.row_count, "n_cols": table.col_count, "cells": []}
    for r, row in enumerate(table.rows):
        for c, box in enumerate(row.cells):
            structure["cells"].append({"row": r, "col": c, "rowspan": 1, "colspan": 1,
                                        "text": cells[r][c], "bbox": list(box), "bbox_unit": "pt"})
    return {**info, "reasons": [], "extra_native_geometry_checks": True}, text, structure
