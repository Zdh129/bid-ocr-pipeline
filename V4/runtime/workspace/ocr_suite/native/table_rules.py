"""Vendored source-only table rule. No OCR/reference/page-ID inputs.

Parent frozen file SHA b7a06d08ed74a0ba02be5c82c92eb8974e0d93a11968ed1b62784db9bd5c9c4d.
"""
from __future__ import annotations
from collections import Counter
from statistics import median
import hashlib,unicodedata
import pymupdf as fitz
from .common import norm

def reorder_single_table(page, structural_audit):
    """Return an explicit row-major table and unmodified outside text, or reject.

    The structural audit was produced without reference-driven thresholds.
    This helper never receives a page ID, a reference or OCR output.
    """
    before = page.get_text("text", sort=True)
    reject = []
    if page.rotation or structural_audit.get("nonhorizontal_text_chars"):
        reject.append("rotated_or_nonhorizontal_text")
    if page.get_image_info():
        reject.append("raster_image_content")
    if structural_audit.get("invisible_text_chars") or structural_audit.get("outside_canvas_text_chars"):
        reject.append("invisible_or_outside_text")
    if structural_audit.get("unembedded_cjk_fonts"):
        reject.append("unembedded_CJK_font")
    if any(c == "\ufffd" or unicodedata.category(c) == "Co" for c in norm(before)):
        reject.append("unknown_native_glyph_codepoints")
    if reject:
        return {"enabled": False, "reasons": reject}, None
    old_small = fitz.TOOLS.set_small_glyph_heights()
    try:
        tables = page.find_tables(strategy="lines_strict").tables
    finally:
        fitz.TOOLS.set_small_glyph_heights(old_small)
    tables = [t for t in tables if t.row_count >= 2 and t.col_count >= 2]
    if len(tables) != 1:
        return {"enabled": False, "reasons": ["requires_exactly_one_reliable_ruled_table"]}, None
    table = tables[0]
    box = fitz.Rect(table.bbox)
    cells = table.extract()
    if len(cells) != table.row_count or any(len(row) != table.col_count for row in cells):
        return {"enabled": False, "reasons": ["inconsistent_table_shape"]}, None
    raw_lines = [line for block in page.get_text("rawdict")["blocks"] for line in block.get("lines", [])]
    raw_chars = [{"text": c["c"], "bbox": fitz.Rect(c["bbox"]), "origin": c["origin"], "size": span["size"]}
                 for line in raw_lines for span in line.get("spans", []) for c in span.get("chars", [])]
    rebuilt_cells = []
    for row in table.rows:
        rebuilt_row = []
        for cell_box in row.cells:
            if cell_box is None:
                rebuilt_row.append("")
                continue
            rect = fitz.Rect(cell_box)
            selected_chars = [c for c in raw_chars if rect.contains(fitz.Point((c["bbox"].x0+c["bbox"].x1)/2, (c["bbox"].y0+c["bbox"].y1)/2))]
            # PDF glyph bboxes differ for CJK punctuation and letters, so bbox
            # top sorting can move punctuation across wrapped lines. Native
            # character origins provide the actual horizontal text baselines.
            visible_chars = [c for c in selected_chars if norm(c["text"])]
            anchors = [c for c in visible_chars if not unicodedata.category(c["text"]).startswith("P")]
            baselines = sorted({round(c["origin"][1], 3) for c in (anchors or visible_chars)})
            if len(baselines) > 1:
                font_size = median(c["size"] for c in selected_chars if norm(c["text"]))
                if min(b-a for a,b in zip(baselines, baselines[1:])) < .5 * font_size:
                    return {"enabled": False, "reasons": ["ambiguous_cell_baselines_or_superscripts"]}, None
            for char in selected_chars:
                original_baseline = round(char["origin"][1], 3)
                char["cell_baseline"] = original_baseline
                if baselines and unicodedata.category(char["text"]).startswith("P"):
                    nearest = min(baselines, key=lambda y:abs(y-original_baseline))
                    if abs(nearest-original_baseline) <= .5 * char["size"]:
                        # Same-size punctuation can be emitted by a Latin font
                        # with a different baseline than the CJK font on the
                        # same physical line. Attach only punctuation; close
                        # alphanumeric baselines remain rejected above.
                        char["cell_baseline"] = nearest
                    else:
                        return {"enabled": False, "reasons": ["unattached_punctuation_baseline"]}, None
            grouped = []
            for baseline in baselines:
                glyphs = [c for c in selected_chars if c["cell_baseline"] == baseline]
                grouped.append("".join(c["text"] for c in sorted(glyphs, key=lambda c:c["origin"][0])))
            rebuilt_row.append("\n".join(grouped))
        rebuilt_cells.append(rebuilt_row)
    table_text = "\n".join("\t".join((cell or "") for cell in row) for row in rebuilt_cells)
    table_original = page.get_text("text", clip=box, sort=False)
    if Counter(norm(table_text)) != Counter(norm(table_original)):
        return {"enabled": False, "reasons": ["table_cell_text_does_not_preserve_source_characters"]}, None
    outside = []
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", []):
            chars = []
            positions = []
            for span in line.get("spans", []):
                for char in span.get("chars", []):
                    rect = fitz.Rect(char["bbox"])
                    center = fitz.Point((rect.x0+rect.x1)/2, (rect.y0+rect.y1)/2)
                    if not box.contains(center):
                        chars.append(char["c"])
                        positions.append(rect)
            text = "".join(chars)
            if norm(text):
                # Keep source-line order and use geometric order only between
                # separate outside lines. Never reverse or regroup cell text.
                outside.append({"text": text, "bbox": [min(r.x0 for r in positions), min(r.y0 for r in positions), max(r.x1 for r in positions), max(r.y1 for r in positions)]})
    before_lines, after_lines = [], []
    for line in outside:
        if line["bbox"][3] <= box.y0 + .5:
            before_lines.append(line)
        elif line["bbox"][1] >= box.y1 - .5:
            after_lines.append(line)
        else:
            # Side notes, multi-column layouts and text crossing the table's
            # vertical extent are deliberately outside this narrow prototype.
            return {"enabled": False, "reasons": ["outside_text_overlaps_table_vertical_extent"]}, None
    before_lines.sort(key=lambda x: (x["bbox"][1], x["bbox"][0]))
    after_lines.sort(key=lambda x: (x["bbox"][1], x["bbox"][0]))
    result = "\n".join([*(x["text"] for x in before_lines), table_text, *(x["text"] for x in after_lines)])
    if Counter(norm(result)) != Counter(norm(before)):
        return {"enabled": False, "reasons": ["whole_page_character_multiset_changed"]}, None
    return {
        "enabled": True, "table_bbox": list(box), "table_rows": table.row_count, "table_columns": table.col_count,
        "table_characters": len(norm(table_text)), "outside_characters": sum(len(norm(x["text"])) for x in outside),
        "whole_page_characters": len(norm(result)), "whole_page_character_multiset_unchanged": True,
        "before_text_sha256": hashlib.sha256(norm(before).encode()).hexdigest(),
        "after_text_sha256": hashlib.sha256(norm(result).encode()).hexdigest(),
        "structured_table": rebuilt_cells,
    }, result
