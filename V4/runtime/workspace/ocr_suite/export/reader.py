"""Portable stdlib-only enhanced handoff reader.

Import this file as table_lineage_reader in the exported handoff directory.
The original portable reader verifies core/corpus/page/asset hashes first.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path


def _nonspace(text):
    return "".join(ch for ch in text if not ch.isspace())


def _check_overlay(overlay, final_text):
    if overlay["alignment_class"] != "rule_derived_cell_overlay" or overlay["human_review_status"] != "unreviewed" or not overlay["needs_review"]:
        raise ValueError("Derived data must retain its distinct class and human-review status")
    if hashlib.sha256(final_text.encode()).hexdigest() != overlay["final_text_sha256"]:
        raise ValueError("Derived overlay refers to different final text")
    source_cells = sorted(overlay["source_table"]["cells"], key=lambda c: (c["row"], c["col"]))
    if len(source_cells) != len(overlay["cells"]):
        raise ValueError("Derived overlay dropped/added source cells")
    final_positions = []
    for source, cell in zip(source_cells, overlay["cells"]):
        if source != cell["source_cell"] or cell["confidence"] is not None:
            raise ValueError("Derived source cells/unknown probabilities were changed")
        reconstructed = list(source["text"])
        seen = set()
        for edit in cell["edits"]:
            offset = edit["source_cell_character_offset"]
            if offset in seen or not 0 <= offset < len(reconstructed) or reconstructed[offset] != edit["old"]:
                raise ValueError("Derived edit does not identify an unchanged original source character")
            seen.add(offset)
            if (edit["old"], edit["new"]) not in {("O", "0"), ("o", "0"), ("I", "1"), ("i", "1"), ("l", "1")}:
                raise ValueError("Unexpected edit outside the proven frozen rule")
            reconstructed[offset] = edit["new"]
        if "".join(reconstructed) != cell["final_text"]:
            raise ValueError("Final cell text was not produced by the recorded edits")
        positions = []
        for start, end in cell["final_text_spans"]:
            if not 0 <= start < end <= len(final_text):
                raise ValueError("Derived cell span outside final table")
            positions.extend(range(start, end))
        if positions != sorted(set(positions)) or "".join(final_text[i] for i in positions) != _nonspace(cell["final_text"]):
            raise ValueError("Derived source cell does not match the claimed final spans")
        final_positions.extend(positions)
    expected = [i for i, c in enumerate(final_text) if not c.isspace()]
    if final_positions != expected:
        raise ValueError("Derived cells do not exactly cover the complete final table in source order")


def iter_handoff_pages(index_path, expected_project_key=None, verify_hashes=True):
    index_path = Path(index_path).resolve()
    reader_path = index_path.parent / "handoff_reader.py"
    spec = importlib.util.spec_from_file_location("_base_verified_handoff_reader", reader_path)
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    for record in base.iter_handoff_pages(index_path, expected_project_key, verify_hashes):
        core = json.loads(Path(record["page_json_absolute_path"]).read_text(encoding="utf-8"))
        lineage = core["handoff"]["table_lineage"]
        if lineage["prediction_page_id"] != record["page_id"]:
            raise ValueError("Source lineage belongs to another page")
        sections = {s["id"]: s for s in record["sections"]}
        derived, unresolved = [], []
        for table in lineage["tables"]:
            section = sections[table["final_section_id"]]
            if section["section"] != "table" or table["human_review_status"] != "unreviewed":
                raise ValueError("Source lineage section/review state changed")
            if table["derived_overlay"]:
                _check_overlay(table["derived_overlay"], section["text"])
                derived.append({"observed_source_id": table["observed_source_id"],
                                "source_document": copy.deepcopy(table["source_document"]),
                                "source_block_id": table["source_block_id"],
                                "source_bbox": copy.deepcopy(table["source_bbox"]),
                                "source_bbox_unit": table["source_bbox_unit"],
                                **copy.deepcopy(table["derived_overlay"])})
            elif table["mapping_class"] == "source_id_only_cell_mapping_unverified":
                unresolved.append(copy.deepcopy(table))
        record["table_lineage"] = copy.deepcopy(lineage)
        record["derived_tables"] = derived
        record["unresolved_table_mappings"] = unresolved
        yield record
