"""Source-table lineage and conservative rule-derived cell-text overlays.

Exact source tables remain exact. A derived overlay is a different class: its
source cells/geometry are untouched, and each edit must be replayed by the real
frozen V2 digit-lookalike function at the actual observed stage. No fuzzy match
or automatic business approval is allowed.
"""
from __future__ import annotations

import argparse
from collections import Counter
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil

from ocr_suite.export import base as H
from .trace import sha

HERE = Path(__file__).resolve().parent


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def ref(path):
    return {"path": str(Path(path).resolve()), "sha256": sha(path)}


def load_rule(source):
    if sha(source["path"]) != source["sha256"]:
        raise ValueError("Frozen replay rule SHA changed")
    spec = importlib.util.spec_from_file_location("_observed_frozen_layout_prior", source["path"])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def replay_overlay(source, before_text, after_text, final_text, rule_source):
    """Return derived cells only when a complete length-preserving replay proves ownership.

    All non-whitespace source characters must still be in their original order
    immediately before the observed rule. Whitespace may have changed. No
    insertion/deletion, cell reassignment, NFKC or approximate matching is used.
    """
    table = source["source_table"]
    if H._table_structure_errors(table):
        return None
    original_flat = H.nonspace(H._table_text(table))
    if not original_flat or H.nonspace(before_text) != original_flat:
        return None
    rule = load_rule(rule_source)
    log = []
    replayed = rule.fix_digit_lookalikes(before_text, log)
    if not log or H.nonspace(replayed) != H.nonspace(after_text) or H.nonspace(replayed) != H.nonspace(final_text):
        return None
    if len(replayed) != len(before_text):
        return None
    changes = [(i, old, new) for i, (old, new) in enumerate(zip(before_text, replayed)) if old != new]
    if not changes or any(old.isspace() or new.isspace() for _, old, new in changes):
        return None
    source_cells = sorted(table["cells"], key=lambda c: (c["row"], c["col"]))
    owners = [(cell_index, char_index) for cell_index, cell in enumerate(source_cells)
              for char_index, char in enumerate(cell["text"]) if not char.isspace()]
    if len(owners) != len(original_flat):
        raise ValueError("Source cell ownership does not cover serialized table")
    nonspace_indices = {index: n for n, index in enumerate(i for i, c in enumerate(before_text) if not c.isspace())}
    derived_cells = copy.deepcopy(source_cells)
    cell_edits = {i: [] for i in range(len(source_cells))}
    for index, old, new in changes:
        nonspace_index = nonspace_indices[index]
        cell_index, char_index = owners[nonspace_index]
        cell = derived_cells[cell_index]
        if source_cells[cell_index]["text"][char_index] != old:
            raise ValueError("Observed rule edit is not owned by original source character")
        cell["text"] = cell["text"][:char_index] + new + cell["text"][char_index + 1:]
        cell_edits[cell_index].append({"source_cell_character_offset": char_index,
                                      "observed_rule_input_character_offset": index,
                                      "source_nonspace_offset": nonspace_index,
                                      "old": old, "new": new,
                                      "origin": "existing_V2_rule_not_new_OCR_observation"})
    derived_table = {**copy.deepcopy(table), "cells": derived_cells}
    if H.nonspace(H._table_text(derived_table)) != H.nonspace(final_text):
        raise ValueError("Rule overlay does not cover the complete final table")
    align = H._cell_alignment(derived_table, final_text)
    cells = [{"source_cell": copy.deepcopy(source_cells[i]),
              "final_text": cell["text"], "edits": cell_edits[i],
              "final_text_spans": align[i]["final_text_spans"],
              "confidence": None,
              "geometry_origin": "unchanged_source_cell_bbox_not_a_new_final_character_box"}
             for i, cell in enumerate(derived_cells)]
    return {"alignment_class": "rule_derived_cell_overlay",
            "verification_method": "stable_source_id_plus_actual_stage_and_frozen_digit_rule_replay",
            "source_table": copy.deepcopy(table), "cells": cells,
            "n_rows": table["n_rows"], "n_cols": table["n_cols"],
            "rule_source": copy.deepcopy(rule_source), "rule_function": "fix_digit_lookalikes",
            "rule_log": log, "observed_rule_input": before_text,
            "observed_rule_output": after_text, "replayed_rule_output": replayed,
            "final_text_sha256": H.text_sha256(final_text),
            "source_geometry_preserved": True, "final_confidence": None,
            "human_review_status": "unreviewed", "needs_review": True}


def analyses(trace_root, prediction_path):
    trace_root = Path(trace_root)
    index = load(trace_root / "index.json")
    if not index["valid"] or not index["all_final_objects_equal_after_strip"]:
        raise ValueError("Observed rule replay is not validated")
    original_prediction = load(index["prediction"]["path"])
    if sha(index["prediction"]["path"]) != index["prediction"]["sha256"]:
        raise ValueError("Observed replay's prediction changed")
    prediction = load(prediction_path)
    if prediction["pages"] != original_prediction["pages"]:
        raise ValueError("This trace does not prove the candidate's complete page objects")
    by_page, diagnosis = {}, []
    for item in index["segments"]:
        path = Path(item["trace"]["path"])
        if sha(path) != item["trace"]["sha256"]:
            raise ValueError("Observed trace SHA mismatch")
        trace = load(path)
        stages = trace["stages"]
        for marker, source in trace["source_tables"].items():
            if marker not in trace["surviving_final_source_ids"]:
                continue
            if sha(source["source_document"]["path"]) != source["source_document"]["sha256"]:
                raise ValueError("Observed source document changed")
            doc = load(source["source_document"]["path"])
            block = next(b for b in doc["blocks"] if b["id"] == source["source_block_id"] and b["page"] == source["source_local_page"])
            if block["table"] != source["source_table"]:
                raise ValueError("Observed source cells differ")
            final = stages["final"][marker]
            pid = trace["final_page_ids"][str(final["local_page"])]
            section = prediction["pages"][pid]["sections"][final["section_index"]]
            if section["section"] != "table" or section["text"] != final["text"]:
                raise ValueError("Final source marker points to a different section")
            source_text = H._table_text(source["source_table"])
            exact = H.nonspace(source_text) == H.nonspace(final["text"])
            overlay = None
            if not exact:
                overlay = replay_overlay(source, stages["layout_prior_before"][marker]["text"],
                                         stages["layout_prior_after"][marker]["text"], final["text"],
                                         trace["layout_prior_source"])
            changes = []
            prev = None
            for stage, values in stages.items():
                value = values[marker]
                if prev is not None and H.nonspace(value["text"]) != H.nonspace(prev):
                    changes.append(stage)
                prev = value["text"]
            entry = {"observed_source_id": marker, "final_section_index": final["section_index"],
                     "source_document": source["source_document"], "source_block_id": source["source_block_id"],
                     "source_bbox": source["source_bbox"], "source_bbox_unit": source["source_bbox_unit"],
                     "source_table": source["source_table"], "trace_evidence": ref(path),
                     "all_observed_stages_preserve_source_id": True,
                     "character_changing_stages": changes,
                     "mapping_class": "source_text_exact" if exact else "rule_derived_cell_overlay" if overlay else "source_id_only_cell_mapping_unverified",
                     "human_review_status": "unreviewed", "needs_review": True,
                     "derived_overlay": overlay}
            by_page.setdefault(pid, []).append(entry)
            if not exact:
                a, b = Counter(H.nonspace(source_text)), Counter(H.nonspace(final["text"]))
                diagnosis.append({"page_id": pid, "section_index": final["section_index"],
                                  "source_block_id": source["source_block_id"], "mapping_class": entry["mapping_class"],
                                  "character_changing_stages": changes,
                                  "same_character_multiset": a == b,
                                  "source_only_characters": dict(a - b), "final_only_characters": dict(b - a),
                                  "structural_errors": H._table_structure_errors(source["source_table"]),
                                  "rule_derived_edits": sum(len(c["edits"]) for c in overlay["cells"]) if overlay else 0})
    return by_page, diagnosis


def apply(prediction_path, contract_path, intermediate_root, output_dir, *, trace_root, source_root=None):
    """Enhance an already exported handoff, then expose data via a portable reader.

    ``intermediate_root`` and ``contract_path`` are checked as the requested
    candidate input boundary. The trace may point to a separate replay of the
    same exact pages, with their original actual source-document hashes.
    """
    output = Path(output_dir).resolve()
    index_path = output / "index.json"
    index = load(index_path)
    contract = load(contract_path)
    expected = {pid for s in contract["segments"] for pid in s["page_map"].values()}
    if expected != {entry["page_id"] for entry in index["pages"]} or not Path(intermediate_root).is_dir():
        raise ValueError("Handoff/contract/intermediate boundary mismatch")
    by_page, diagnosis = analyses(trace_root, prediction_path)
    counts = Counter()
    for entry in index["pages"]:
        path = output / entry["path"]
        core = load(path)
        tables = by_page.get(entry["page_id"], [])
        for table in tables:
            counts[table["mapping_class"]] += 1
            section = core["handoff"]["final_output"]["sections"][table["final_section_index"]]
            if section["section"] != "table":
                raise ValueError("Handoff section order changed")
            table["final_section_id"] = section["id"]
            if table["derived_overlay"]:
                table["derived_overlay"]["final_section_id"] = section["id"]
        core["handoff"]["table_lineage"] = {"extension_version": "1.0.0", "tables": tables,
            "status": "observed_rule_provenance_not_human_or_business_approval",
            "prediction_page_id": entry["page_id"]}
        write(path, core)
        entry["sha256"] = sha(path)
    write(index_path, index)
    schema = load(output / "recognition_handoff.schema.json")
    schema["properties"]["handoff"]["properties"]["table_lineage"] = load(HERE / "table_lineage.schema.json")
    write(output / "recognition_handoff.schema.json", schema)
    shutil.copy2(HERE / "table_lineage.schema.json", output / "table_lineage.schema.json")
    shutil.copy2(HERE / "reader.py", output / "table_lineage_reader.py")
    write(output / "table_lineage_diagnosis.json", diagnosis)
    report = validate(output, prediction_path, trace_root=trace_root)
    report.update({"counts": dict(counts), "network_calls": 0, "new_OCR_cost_cny": 0,
                   "final_text_or_recognition_rules_changed": False,
                   "diagnosis": diagnosis,
                   "mapping_interpretation": "Source-text-exact matches and independently rule-derived cell overlays remain separate classes. Source-ID-only tables keep cell mapping unverified. Counts are dataset-specific; no class implies human approval."})
    write(output / "table_lineage_validation.json", report)
    return report


def validate(output_dir, prediction_path, *, trace_root):
    from jsonschema import Draft202012Validator
    output = Path(output_dir)
    index = load(output / "index.json")
    by_page, _ = analyses(trace_root, prediction_path)
    schema = load(HERE / "table_lineage.schema.json")
    validator = Draft202012Validator(schema)
    # Existing validation against the enhanced schema adds the same full
    # underlying source/asset/probability/character checks as the base exporter.
    previous = H.SCHEMA_DIR
    H.SCHEMA_DIR = output.resolve()
    try:
        base = H.validate_handoff(output / "index.json", prediction_path)
    finally:
        H.SCHEMA_DIR = previous
    counts = Counter()
    for entry in index["pages"]:
        core = load(output / entry["path"])
        lineage = core["handoff"]["table_lineage"]
        validator.validate(lineage)
        if len(lineage["tables"]) != len(by_page.get(entry["page_id"], [])):
            raise ValueError("Missing/added source-lineage tables")
        for actual, expected in zip(lineage["tables"], by_page.get(entry["page_id"], [])):
            expected["final_section_id"] = core["handoff"]["final_output"]["sections"][expected["final_section_index"]]["id"]
            if expected["derived_overlay"]:
                expected["derived_overlay"]["final_section_id"] = expected["final_section_id"]
            if actual != expected:
                raise ValueError("Source lineage/derived overlay differs from independently replayed proof")
            counts[actual["mapping_class"]] += 1
    return {"valid": True, "pages": base["page_count"], "base_full_validation_passed": base["valid"],
            "final_text_and_seal_exact_candidate": base["reader_final_text_equal_prediction"],
            "mapping_classes": dict(counts), "all_proofs_recomputed": True,
            "human_review_status": "unreviewed"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["analyse", "apply", "validate"])
    p.add_argument("--prediction", required=True)
    p.add_argument("--trace-root", required=True)
    p.add_argument("--contract")
    p.add_argument("--intermediate-root")
    p.add_argument("--output", required=True)
    a = p.parse_args()
    if a.action == "analyse":
        by_page, diagnosis = analyses(a.trace_root, a.prediction)
        out = Path(a.output);out.mkdir(parents=True, exist_ok=True)
        write(out / "analysis.json", {"page_tables": by_page, "diagnosis": diagnosis})
        counts = Counter(t["mapping_class"] for ts in by_page.values() for t in ts)
        print(json.dumps(dict(counts)))
    else:
        result = apply(a.prediction, a.contract, a.intermediate_root, a.output, trace_root=a.trace_root) if a.action == "apply" else validate(a.output, a.prediction, trace_root=a.trace_root)
        print(json.dumps({k: v for k, v in result.items() if k != "diagnosis"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
