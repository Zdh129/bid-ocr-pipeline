"""Generic, reversible quality guards around unmodified frozen V2 functions.

Rules use page-local OCR/geometry only. No file names, page IDs, reference text,
specific dates, certificate numbers or manufacturers enter their decisions.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
import hashlib
import json
from pathlib import Path
import re
import unicodedata

CONFIG = {
    "protocol": "quality_guards_v2",
    "certificate_title_pattern": r"(?:认证证书|资格证书|资质证书)",
    "certificate_field_pattern": r"(?:证书编号|注册编号|注册号|有效期|有效至|签发|颁发|发证)",
    "title_min_probability": .9,
    "title_min_median_height_ratio": 1.2,
    "title_max_page_y_ratio": .55,
    "table_min_rows": 3,
    "table_min_columns": 3,
    "table_bbox_tolerance_pt": 2.0,
    "table_min_horizontal_rule_coverage": .70,
    "table_rule_search_pad_px": 6,
    "table_rule_gray_threshold": 160,
    "certificate_deletion_rules_changed": ["B", "E"],
    "certificate_low_confidence_rules_retained": ["C", "D"],
}


def norm(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text or "") if not c.isspace())


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def certificate_evidence(pg, units):
    from statistics import median
    horizontal = [u for u in units if not u["vert"]]
    if not horizontal:
        return None
    med = median(u["h"] for u in horizontal)
    height = max(u["y"] + u["h"] for u in horizontal)
    titles = [{"text": u["t"], "x": u["x"], "y": u["y"], "h": u["h"], "probability": u["prob"]}
              for u in horizontal if re.search(CONFIG["certificate_title_pattern"], norm(u["t"]))
              and (u["prob"] or 0) >= CONFIG["title_min_probability"]
              and u["h"] >= CONFIG["title_min_median_height_ratio"] * med
              and u["y"] <= CONFIG["title_max_page_y_ratio"] * height]
    fields = [u["t"] for u in horizontal if re.search(CONFIG["certificate_field_pattern"], norm(u["t"]))]
    if not titles or not fields:
        return None
    return {"title_units": titles, "field_labels": fields,
            "median_unit_height": med, "observed_page_text_height": height,
            "decision_uses_reference": False}


def grid_rows(table):
    """Complete unmerged grid with one monotone integer record ID per row."""
    nr, nc, cells = table.get("n_rows", 0), table.get("n_cols", 0), table.get("cells") or []
    if nr < CONFIG["table_min_rows"] or nc < CONFIG["table_min_columns"] or len(cells) != nr * nc:
        return None
    if any(c.get("rowspan", 1) != 1 or c.get("colspan", 1) != 1 or not c.get("bbox") for c in cells):
        return None
    rows, occupied = {}, set()
    for cell in cells:
        r, c = cell["row"], cell["col"]
        if not 0 <= r < nr or not 0 <= c < nc or (r, c) in occupied:
            return None
        occupied.add((r, c))
        rows.setdefault(r, []).append(cell)
    tolerance = CONFIG["table_bbox_tolerance_pt"]
    for c in range(nc):
        column = [x for x in cells if x["col"] == c]
        if any(max(x["bbox"][i] for x in column) - min(x["bbox"][i] for x in column) > tolerance for i in (0, 2)):
            return None
    numbered = []
    for r in range(nr):
        row = sorted(rows[r], key=lambda c: c["col"])
        rows[r] = row
        if any(max(x["bbox"][i] for x in row) - min(x["bbox"][i] for x in row) > tolerance for i in (1, 3)):
            return None
        # Joining whitespace could mistake two merged record IDs "1\n2" for
        # one ID12. Internal whitespace is therefore not normalized away.
        text = unicodedata.normalize("NFKC", row[0]["text"] or "").strip()
        if re.fullmatch(r"[1-9][0-9]{0,5}", text):
            numbered.append((r, int(text)))
    if len(numbered) < max(3, nr - 2) or any(b[1] <= a[1] for a, b in zip(numbered, numbered[1:])):
        return None
    return rows, numbered


def horizontal_rule_evidence(mask, bbox, px):
    """Both cell-row borders must have a real local horizontal ruling."""
    height, width = mask.shape
    x0, x1 = max(0, round(bbox[0] * px)), min(width, round(bbox[2] * px))
    if x1 - x0 < 20:
        return None
    pad = CONFIG["table_rule_search_pad_px"]
    ratios = []
    for y in (bbox[1], bbox[3]):
        cy = round(y * px)
        strip = mask[max(0, cy-pad):min(height, cy+pad+1), x0:x1]
        if strip.size == 0:
            return None
        ratios.append(float((strip > 0).mean(axis=1).max()))
    if min(ratios) < CONFIG["table_min_horizontal_rule_coverage"]:
        return None
    return {"top_rule_coverage": ratios[0], "bottom_rule_coverage": ratios[1]}


def protected_table_rows(pred, doc, sa):
    import cv2
    import numpy as np
    from PIL import Image
    import layer1 as L1
    summary = json.loads((Path(sa) / "call_summary.json").read_text())
    images = {p["page"]: p["image_ref"] for p in summary["pages"]}
    masks, protected = {}, []
    for block in doc["blocks"]:
        if block["type"] != "table" or not block.get("table"):
            continue
        grid = grid_rows(block["table"])
        q = block["page"]
        if grid is None or str(q) not in pred or q not in images:
            continue
        if q not in masks:
            with Image.open(images[q]) as image:
                gray = np.asarray(image.convert("L"))
            dark = (gray < CONFIG["table_rule_gray_threshold"]).astype("uint8") * 255
            width = max(20, round((block["bbox"][2]-block["bbox"][0]) * L1.PX / 4))
            masks[q] = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((1, width), dtype="uint8"))
        rows, numbered = grid
        a_lines = L1.a_lines(sa, q)
        sections = [norm(s["text"]) for s in pred[str(q)]["sections"] if s.get("section") == "table"]
        for r, value in numbered:
            row = rows[r]
            identifier_lines = [line for line in a_lines if L1.inbox(line, row[0]["bbox"])]
            if L1.nlines(identifier_lines) != 1 or norm("".join(line["t"] for line in identifier_lines)) != norm(row[0]["text"]):
                continue
            text = norm("".join(c.get("text") or "" for c in row))
            # Unique exact current source-cell sequence only; fuzzy row matches
            # and earlier modified rows retain the original layer's behavior.
            if not text or sum(s.count(text) for s in sections) != 1:
                continue
            bbox = [min(c["bbox"][0] for c in row), min(c["bbox"][1] for c in row),
                    max(c["bbox"][2] for c in row), max(c["bbox"][3] for c in row)]
            ruling = horizontal_rule_evidence(masks[q], bbox, L1.PX)
            if ruling is None:
                continue
            protected.append({"page": q, "block_id": block["id"], "row": r,
                              "row_identifier": value, "bbox": bbox, "cells": copy.deepcopy(row),
                              "ruling": ruling, "source_sequence_sha256": digest(text),
                              "reason": "complete_ruled_grid_single_monotone_record_id_and_unique_exact_cell_sequence"})
    return protected


@contextmanager
def quality_guards(work_dir, *, certificate=False, table=False, page_map=None):
    """Install after engine.prepare_modules, around engine.run_v2.

    Yields mutable audit. Patch state is restored on success or error. All
    changed outputs and original proposals are recorded for reversible review.
    """
    import layer1 as L1
    import v3_layers as V3
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    old_noise, old_table, old_layer_noise = V3.noise_page, L1.apply, V3.layer_noise
    page_context = {"local_page": None}
    audit = {"protocol": CONFIG["protocol"], "config": copy.deepcopy(CONFIG),
             "certificate_enabled": certificate, "table_enabled": table,
             "certificate_operations": [], "table_operations": [], "network_calls": 0}
    def noise(pg, units, cfg):
        original, original_log = old_noise(pg, units, cfg)
        evidence = certificate_evidence(pg, units)
        if not certificate or evidence is None:
            return original, original_log
        guarded_cfg = {**cfg, "第三版B_认可标志页脚": False, "第三版E_页首英文徽标": False}
        result, applied_log = old_noise(pg, units, guarded_cfg)
        if result != original:
            audit["certificate_operations"].append({"operation": "retain_certificate_B_E_content_with_annotation",
                "local_page": page_context["local_page"],
                "page_id": (page_map or {}).get(str(page_context["local_page"])),
                "evidence": evidence, "input_page_sha256": digest(pg),
                "original_proposal_sha256": digest(original), "guarded_output_sha256": digest(result),
                "original_noise_log": original_log, "remaining_C_D_log": applied_log,
                "original_proposal": copy.deepcopy(original), "guarded_output": copy.deepcopy(result),
                "full_input": copy.deepcopy(pg), "decision_uses_reference": False})
            return result, {"quality_guard": "certificate_B_E_annotations_only", "original_proposal": original_log,
                            "remaining_C_D": applied_log, "review_required": True}
        return result, applied_log
    def layer_noise(sub, sa_dir, cfg):
        out, logs = {}, {}
        # The original function treats each page independently. Splitting calls
        # observes its page identity without changing its own decision code.
        for q, pg in sub.items():
            page_context["local_page"] = int(q)
            one, log = old_layer_noise({q: pg}, sa_dir, cfg)
            out.update(one)
            logs.update(log)
        page_context["local_page"] = None
        return out, logs
    def apply(pred, doc_path, sa, row_gate=.95):
        doc = json.loads(Path(doc_path).read_text())
        protected = protected_table_rows(pred, doc, sa) if table else []
        if not protected:
            return old_table(pred, doc_path, sa, row_gate=row_gate)
        original, original_log = old_table(pred, doc_path, sa, row_gate=row_gate)
        filtered = copy.deepcopy(doc)
        keys = {(r["block_id"], r["row"]) for r in protected}
        for block in filtered["blocks"]:
            if block.get("table"):
                block["table"]["cells"] = [c for c in block["table"]["cells"] if (block["id"], c["row"]) not in keys]
        path = work / ("layer1_execution_view_" + str(len(audit["table_operations"])) + ".json")
        write(path, filtered)
        result, log = old_table(pred, str(path), sa, row_gate=row_gate)
        if result != original:
            changed = [q for q in result if result[q] != original[q]]
            audit["table_operations"].append({"operation": "preserve_proven_source_cell_sequence",
                "changed_local_pages": [int(q) for q in changed],
                "changed_page_ids": [(page_map or {}).get(str(q)) for q in changed],
                "source_document": str(doc_path), "source_document_sha256": hashlib.sha256(Path(doc_path).read_bytes()).hexdigest(),
                "protected_rows": protected, "input_sha256": digest(pred),
                "original_proposal": original, "guarded_output": result,
                "original_layer_log": original_log, "remaining_layer_log": log,
                "decision_uses_reference": False})
        return result, log
    V3.noise_page, L1.apply = noise, apply
    if certificate:
        V3.layer_noise = layer_noise
    try:
        yield audit
    finally:
        V3.noise_page, L1.apply, V3.layer_noise = old_noise, old_table, old_layer_noise
        audit["triggered_local_pages"] = sorted({op["local_page"] for op in audit["certificate_operations"]}
            | {q for op in audit["table_operations"] for q in op["changed_local_pages"]})
        audit["triggered_page_ids"] = [(page_map or {}).get(str(q)) for q in audit["triggered_local_pages"]]
        write(work / "quality_operations.json", audit)
