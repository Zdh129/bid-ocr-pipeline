"""Lossless, offline export of V2/candidate recognition into a traceable handoff.

The existing generation-side core requires a non-null bounding box for every
block. Fused V2 sections do not have such boxes. Therefore final text is exposed
in the versioned ``handoff.final_output`` extension AND in corpus.jsonl, and this
module supplies the reader the generation-side C line must explicitly import.
No fake paragraph boxes, probabilities, cells or final bid page numbers are made.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import inspect
import json
import mimetypes
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Iterator
from zoneinfo import ZoneInfo

from jsonschema import Draft202012Validator, FormatChecker

SCHEMA_DIR = Path(__file__).resolve().parent / "schemas"
CONTRACT_VERSION = "1.1.0"


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def text_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def sha256(path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def nonspace(text: str) -> str:
    # Deliberately no NFKC, punctuation correction, fuzzy matching or LLM repair.
    return "".join(c for c in text if not c.isspace())


def _table_text(table):
    rows = {}
    for cell in sorted(table["cells"], key=lambda c: (c["row"], c["col"])):
        rows.setdefault(cell["row"], []).append(cell["text"])
    return "\n".join(" ".join(cells) for _, cells in sorted(rows.items()))


def _table_structure_errors(table):
    errors, occupied = [], set()
    rows, cols = table.get("n_rows", 0), table.get("n_cols", 0)
    if not isinstance(rows, int) or not isinstance(cols, int) or rows < 1 or cols < 1:
        return ["invalid_dimensions"]
    if not table.get("cells"):
        return ["empty_cells"]
    for cell in table["cells"]:
        r, c = cell.get("row"), cell.get("col")
        rs, cs = cell.get("rowspan", 1), cell.get("colspan", 1)
        if any(not isinstance(n, int) for n in (r, c, rs, cs)) or min(r, c) < 0 or min(rs, cs) < 1:
            errors.append("invalid_cell_indices_or_spans")
            continue
        for rr in range(r, r + rs):
            for cc in range(c, c + cs):
                if rr >= rows or cc >= cols:
                    errors.append("cell_outside_table")
                if (rr, cc) in occupied:
                    errors.append("overlapping_cells")
                occupied.add((rr, cc))
    return sorted(set(errors))


def _cell_alignment(table, final_text):
    """Exact codepoint alignment after dropping only Unicode whitespace.

    Offsets are Python/Unicode codepoint offsets in final section text, [start,
    end). Cell text and all source cells remain unchanged. Empty cells have no
    character evidence and receive an empty span list, not invented geometry.
    """
    positions = [i for i, c in enumerate(final_text) if not c.isspace()]
    if nonspace(_table_text(table)) != nonspace(final_text):
        raise ValueError("table text is not an exact non-whitespace match")
    cursor, mapped = 0, []
    for cell in sorted(table["cells"], key=lambda c: (c["row"], c["col"])):
        n = len(nonspace(cell["text"]))
        indices = positions[cursor:cursor + n]
        spans = []
        for offset in indices:
            if spans and spans[-1][1] == offset:
                spans[-1][1] += 1
            else:
                spans.append([offset, offset + 1])
        assert "".join(final_text[a:b] for a, b in spans) == nonspace(cell["text"])
        mapped.append({"row": cell["row"], "col": cell["col"],
                       "final_text_spans": spans, "nonspace_character_count": n})
        cursor += n
    assert cursor == len(positions)
    return mapped


def _bbox(location):
    if not location or any(k not in location for k in ("left", "top", "width", "height")):
        return None
    return [location["left"], location["top"],
            location["left"] + location["width"], location["top"] + location["height"]]


class _Inputs:
    def __init__(self):
        self.hashes = {}
        self.json = {}

    def hash(self, path):
        path = Path(path).resolve()
        if path not in self.hashes:
            self.hashes[path] = sha256(path)
        return self.hashes[path]

    def ref(self, path):
        path = Path(path).resolve()
        return {"path": str(path), "sha256": self.hash(path)}

    def read(self, path):
        path = Path(path).resolve()
        if path not in self.json:
            self.json[path] = read_json(path)
        return self.json[path]


def _resolve_contract_path(value, contract_path):
    path = Path(value)
    return path.resolve() if path.is_absolute() else (Path(contract_path).parent / path).resolve()


def _observations(inputs, folder, q, variant):
    summary = inputs.read(folder / "call_summary.json")
    page = next(p for p in summary["pages"] if int(p["page"]) == q)
    endpoint = page["route"]["api"]
    main = folder / "raw" / f"p{q:02d}_main_{endpoint}.json"
    sources = [(main, "main", endpoint)]
    retry = folder / "raw" / f"p{q:02d}_retry_mapped.json"
    if retry.exists():
        retry_info = (page.get("coverage") or {}).get("retry") or {}
        sources.append((retry, "coverage_retry_mapped", retry_info.get("retry_api", "unknown")))
    result = []
    for path, role, api in sources:
        raw = inputs.read(path)
        words = raw if isinstance(raw, list) else raw.get("words_result") or []
        parsed = []
        for word in words:
            probability = word.get("probability")
            confidence = probability.get("average") if isinstance(probability, dict) else None
            chars = []
            for char in word.get("chars") or []:
                cp = char.get("probability")
                char_confidence = cp.get("average") if isinstance(cp, dict) else cp if isinstance(cp, (int, float)) else None
                chars.append({"text": char.get("char", ""), "bbox_px": _bbox(char.get("location")),
                              "confidence": char_confidence, "probability": copy.deepcopy(cp)})
            parsed.append({"text": word.get("words", ""), "bbox_px": _bbox(word.get("location")),
                           "confidence": confidence, "probability": copy.deepcopy(probability), "chars": chars})
        result.append({"variant": variant, "source_role": role, "endpoint": api,
                       "raw_file": inputs.ref(path), "coordinate_frame": "canonical_page_raster_px",
                       "image_coordinate_transform": (raw.get("_input_coordinate_transform") or {}) if isinstance(raw, dict) else {},
                       "confidence_origin": "raw_word_probability_average_only_when_present",
                       "final_text_alignment": "not_verified", "words": parsed})
    return result


def _structured_candidates(inputs, segment, contract_path, intermediate_root):
    """Only accept actual document objects, never sections masquerading as cells."""
    result, seen = [], set()
    if intermediate_root:
        folder = Path(intermediate_root).resolve() / segment["tag"]
        for name in ("postprocess_document.json", "scheme_e_document.json", "scheme_e.json"):
            path = folder / name
            if path.exists():
                doc = inputs.read(path)
                if isinstance(doc, dict) and isinstance(doc.get("blocks"), list) and isinstance(doc.get("pages"), list):
                    result.append(("candidate_postprocess_document", path, doc))
                    seen.add(path.resolve())
    path = _resolve_contract_path(segment["orig_b_doc"], contract_path)
    if path not in seen:
        result.append(("upstream_B_document", path, inputs.read(path)))
    return result


def _supplemental_evidence(inputs, segment, contract_path, q):
    result = []
    for key in ("reread_results", "fusion_reread_results", "vertical_results"):
        if not segment.get(key):
            continue
        path = _resolve_contract_path(segment[key], contract_path)
        source = inputs.read(path)
        units = []
        for unit in source.get("units") or []:
            if int(unit["page"]) != q:
                continue
            vertical = key == "vertical_results"
            reported = (unit.get("best") or {}).get("prob") if vertical else unit.get("pr")
            units.append({"source_unit": copy.deepcopy(unit), "bbox_px": copy.deepcopy(unit.get("box_px")),
                          "center_pt": copy.deepcopy(unit.get("center_pt")),
                          "text": (unit.get("best") or {}).get("text", "") if vertical else unit.get("r_text", ""),
                          "confidence": None if vertical else unit.get("pr"),
                          "legacy_reported_probability": reported,
                          "confidence_origin": "legacy_rounded_mean_with_missing_probability_zero_default" if vertical
                          else "mean_of_present_raw_word_probability_average_or_null"})
        result.append({"source_role": key, "source_file": inputs.ref(path),
                       "image_variant": "original" if key == "vertical_results" else "P2_processed",
                       "coordinate_frames": {"box_px": "canonical_page_raster_px", "center_pt": "source_page_pt_top_left"},
                       "source_metadata": {k: copy.deepcopy(v) for k, v in source.items() if k != "units"},
                       "final_text_alignment": "not_verified", "units": units})
    return result


def _align_tables(inputs, sections, q, candidates):
    aligned, missing, used = [], [], set()
    for section in (s for s in sections if s["section"] == "table"):
        normalized = nonspace(section["text"])
        selected, ambiguity = None, False
        for stage, path, doc in candidates:
            matches = [b for b in doc["blocks"] if b.get("type") == "table" and b["page"] == q
                       and b.get("verification_status") != "rejected" and not _table_structure_errors(b["table"])
                       and nonspace(_table_text(b["table"])) == normalized and normalized]
            if len(matches) > 1:
                ambiguity = True
                break
            if len(matches) == 1:
                key = (str(path), matches[0]["id"])
                if key in used:
                    ambiguity = True
                    break
                selected = (stage, path, matches[0], key)
                break
        if selected:
            stage, path, block, key = selected
            used.add(key)
            aligned.append({"id": f"{section['id']}:table", "final_section_id": section["id"],
                            "alignment_status": "alignment_verified", "verification_method": "unique_exact_unicode_nonwhitespace_sequence",
                            "human_review_status": "unreviewed", "needs_review": True,
                            "source_stage": stage, "source_document": inputs.ref(path), "source_block_id": block["id"],
                            "source_serialization_sha256": text_sha256(_table_text(block["table"])),
                            "final_section_text_sha256": text_sha256(section["text"]),
                            "serialized_text_exact_equal": _table_text(block["table"]) == section["text"],
                            "bbox": copy.deepcopy(block.get("bbox")), "bbox_unit": block.get("bbox_unit", "pt"),
                            "confidence": None, "confidence_origin": "no_calibrated_final_probability",
                            "legacy_adapter_confidence": block.get("confidence"),
                            "legacy_confidence_origin": "legacy_intermediate_constant_not_api_probability",
                            "table": copy.deepcopy(block["table"]),
                            "cell_text_alignment": _cell_alignment(block["table"], section["text"])})
            section["table_structure_ref"] = aligned[-1]["id"]
        else:
            missing.append({"final_section_id": section["id"], "alignment_status": "not_verified", "needs_review": True,
                            "reason": "ambiguous_source_table_match" if ambiguity else "no_exact_source_cells_match_final_text"})
    return aligned, missing


def _project_binding(binding, source_hashes):
    if binding is None:
        return {"status": "test_corpus_unbound", "project_key": None, "confirmation_reference": None}
    required = {"project_key", "confirmed_source_sha256s", "confirmation_reference"}
    if not isinstance(binding, dict) or not required.issubset(binding):
        raise ValueError("Project binding needs project_key, exact confirmed_source_sha256s, confirmation_reference")
    if not binding["project_key"] or not binding["confirmation_reference"] or set(binding["confirmed_source_sha256s"]) != set(source_hashes):
        raise ValueError("Project binding is incomplete or source SHA-256 values differ; name-based binding is forbidden")
    return {"status": "explicit_source_hash_confirmation", "project_key": binding["project_key"],
            "confirmation_reference": binding["confirmation_reference"]}


def _record(core, page_rel):
    h = core["handoff"]
    return {"contract_version": CONTRACT_VERSION, "page_id": h["producer"]["prediction_page_id"],
            "page_json": page_rel, "source_id": h["source"]["source_id"],
            "source_sha256": h["source"]["original_file"]["sha256"],
            "source_file_id": h["source"]["file_id"], "source_file": h["source"]["archive_relative_path"],
            "source_page": copy.deepcopy(h["source_page"]), "project_binding": copy.deepcopy(h["project_binding"]),
            "final_text": h["final_output"]["text"], "final_text_sha256": h["final_output"]["text_sha256"],
            "seal_text": h["final_output"]["seal_text"], "sections": copy.deepcopy(h["final_output"]["sections"]),
            "tables": copy.deepcopy(h["final_output"]["tables"]),
            "unverified_final_table_sections": copy.deepcopy(h["final_output"]["unverified_table_sections"]),
            "canonical_image": copy.deepcopy(h["canonical_image"]),
            "generation_pagination": copy.deepcopy(h["generation_pagination"]),
            "needs_review": True, "review_reasons": copy.deepcopy(h["review_reasons"])}


def export_handoff(prediction_path, manifest_path, contract_path, output_dir,
                   intermediate_root=None, project_binding=None):
    """Export all prediction pages, preserving final text byte-for-byte.

    ``intermediate_root/<file_id>/postprocess_document.json`` may contain the
    actual document passed into V2's pred_pages(); only verified matching cells
    are attached to final tables. This exporter performs zero OCR calls.
    """
    inputs = _Inputs()
    prediction_path, manifest_path, contract_path = map(lambda p: Path(p).resolve(),
                                                       (prediction_path, manifest_path, contract_path))
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    (output / "pages").mkdir(exist_ok=True)
    (output / "assets").mkdir(exist_ok=True)
    manifest, prediction, contract = inputs.read(manifest_path), inputs.read(prediction_path), inputs.read(contract_path)
    materials = manifest_path.parent
    inventory = inputs.read(materials / "inventory.json")
    inventory_files = {f["file_id"]: f for f in inventory["files"]}
    if set(prediction["pages"]) != {r["page_id"] for r in manifest}:
        raise ValueError("Prediction page IDs and manifest page IDs differ")
    if contract.get("manifest_sha256") and contract["manifest_sha256"] != inputs.hash(manifest_path):
        raise ValueError("Contract manifest SHA-256 does not match current manifest")
    source_hashes = {f["sha256"] for f in inventory["files"]}
    binding = _project_binding(project_binding, source_hashes)
    package_sha = inventory["summary"]["zip_sha256"]
    created_at = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()
    base = read_json(SCHEMA_DIR / "intermediate.schema.json")
    schema = read_json(SCHEMA_DIR / "recognition_handoff.schema.json")
    base_validator = Draft202012Validator(base, format_checker=FormatChecker())
    handoff_validator = Draft202012Validator(schema, format_checker=FormatChecker())
    for path in (SCHEMA_DIR / "intermediate.schema.json", SCHEMA_DIR / "recognition_handoff.schema.json",
                 SCHEMA_DIR / "handoff_index.schema.json", SCHEMA_DIR / "corpus_record.schema.json"):
        shutil.copyfile(path, output / path.name)
    shutil.copyfile(SCHEMA_DIR / "FIELD_MAPPING.md", output / "FIELD_MAPPING.md")
    # Portable reader for a recipient who does not have this repository. Keep
    # it generated from the actual, tested implementation rather than hand
    # maintaining a second interpretation of the corpus contract.
    reader = ('"""Portable generation-side reader; import iter_handoff_pages. No OCR/network calls."""\n'
              'from __future__ import annotations\nimport copy\nimport hashlib\nimport json\n'
              'from pathlib import Path\nfrom typing import Iterator\n'
              f'CONTRACT_VERSION = {CONTRACT_VERSION!r}\n\n')
    reader += "\n\n".join(inspect.getsource(fn) for fn in
                             (read_json, sha256, text_sha256, _record, iter_handoff_pages))
    (output / "handoff_reader.py").write_text(reader, encoding="utf-8")
    segments = {}
    candidates_by_file = {}
    for segment in contract["segments"]:
        for local_page, pid in segment["page_map"].items():
            if pid in segments:
                raise ValueError(f"duplicate contract page: {pid}")
            segments[pid] = (segment, int(local_page))
        candidates_by_file[segment["tag"]] = _structured_candidates(inputs, segment, contract_path, intermediate_root)
    if set(segments) != set(prediction["pages"]):
        raise ValueError("Contract page map and prediction page IDs differ")
    entries, records, counts, review_pages, table_review = [], [], Counter(), [], []
    for row in manifest:
        pid, q = row["page_id"], int(row["page_number"])
        segment, contract_q = segments[pid]
        if q != contract_q or row["file_id"] != segment["tag"]:
            raise ValueError(f"source page mapping mismatch: {pid}")
        source = materials / row["source_path"]
        raster = materials / row["raster_path"]
        source_hash, raster_hash = inputs.hash(source), inputs.hash(raster)
        if source_hash != inventory_files[row["file_id"]]["sha256"] or raster_hash != row["raster_sha256"]:
            raise ValueError(f"source/image SHA-256 mismatch: {pid}")
        candidates = candidates_by_file[row["file_id"]]
        b_path = _resolve_contract_path(segment["orig_b_doc"], contract_path)
        bdoc = inputs.read(b_path)
        page = copy.deepcopy(next(p for p in bdoc["pages"] if p["page_number"] == q))
        final = prediction["pages"][pid]
        if "text" not in final:
            raise ValueError(f"prediction must expose its final text verbatim: {pid}")
        sections = [{"id": f"{pid}:section:{i:03d}", "section": s["section"], "text": s["text"],
                     "bbox": None, "confidence": None, "geometry_alignment_status": "not_available_in_fused_output",
                     "table_structure_ref": None,
                     "source_section_metadata": {k: copy.deepcopy(v) for k, v in s.items() if k not in {"section", "text"}}}
                    for i, s in enumerate(final["sections"], 1)]
        if "\n".join(s["text"] for s in sections) != final["text"]:
            raise ValueError(f"final text/sections disagree: {pid}")
        tables, unverified = _align_tables(inputs, sections, q, candidates)
        raw_blocks = [b for b in bdoc["blocks"] if b["page"] == q]
        raw_tables = [{"raw_block_id": b["id"], "bbox": copy.deepcopy(b.get("bbox")),
                       "bbox_unit": b.get("bbox_unit", "pt"), "confidence": None,
                       "legacy_adapter_confidence": b.get("confidence"),
                       "confidence_origin": "legacy_intermediate_constant_not_api_probability",
                       "table": copy.deepcopy(b["table"]), "final_cell_alignment": "not_verified",
                       "human_review_status": "unreviewed", "needs_review": True,
                       "structure_errors": _table_structure_errors(b["table"])}
                      for b in raw_blocks if b.get("type") == "table"]
        ext = row["source_type"].lower()
        is_office, is_pdf = ext in {".doc", ".docx"}, ext == ".pdf"
        pdf = materials / row["pdf_path"] if row.get("pdf_path") else _resolve_contract_path(segment["pdf"], contract_path)
        env_paths = [materials.parent / "test_run/runtime_packages.txt", materials / "fonts.conf", materials / "reconvert_word.py"] if is_office else []
        env_refs = [inputs.ref(p) for p in env_paths if p.exists()]
        missing_env = [str(p) for p in env_paths if not p.exists()]
        asset_id = f"page-render-{pid}"
        asset_path = f"assets/{raster_hash}{raster.suffix.lower()}"
        target = output / asset_path
        if not target.exists():
            shutil.copyfile(raster, target)
        elif sha256(target) != raster_hash:
            raise ValueError(f"existing asset content mismatch: {target}")
        # A standalone image has no physical DPI metadata. 200 here is solely
        # the existing B-document PDF embedding/coordinate basis, not a claim
        # about its unknown intrinsic resolution; extension fields retain null.
        core_dpi = row.get("raster_dpi") or page["render_dpi"]
        reasons = ["human_review_not_performed", "final_section_geometry_unavailable", "generated_bid_pagination_pending"]
        if binding["status"] == "test_corpus_unbound":
            reasons.append("test_corpus_not_bound_to_generation_project")
        if unverified:
            reasons.append("final_table_cells_not_aligned")
            table_review.append({"page_id": pid, "sections": copy.deepcopy(unverified)})
        if missing_env:
            reasons.append("office_conversion_environment_reference_missing")
        if not is_office and not is_pdf:
            reasons.append("source_image_intrinsic_dpi_unknown")
        page_rel = f"pages/{pid}.json"
        source_page = {"source_page_id": pid, "source_page_number": q,
                       "source_page_number_basis": "original_pdf_page" if is_pdf else "local_office_render_page" if is_office else "original_image_single_page",
                       "page_basis": "original_pdf" if is_pdf else "office_converted_pdf" if is_office else "original_image",
                       "conversion_environment_refs": env_refs, "missing_conversion_environment_refs": missing_env,
                       "render_pdf": inputs.ref(pdf), "render_pdf_page_number": q,
                       "canonical_page_image_asset_id": asset_id, "render_dpi": row.get("raster_dpi"),
                       "coordinate_basis_dpi": core_dpi}
        core = {"schema_version": "1.0.0", "data_label": "production", "schema_status": "candidate",
                "document": {"source_file": row["source_path"].removeprefix("source/"),
                             "source_type": "scan" if is_pdf or is_office else "image", "source_hash_sha256": source_hash,
                             "page_count": 1, "generated_at": created_at, "engine_name": "V2-candidate-offline-handoff",
                             "engine_version": CONTRACT_VERSION, "schema_version": "1.0.0", "render_dpi_default": core_dpi,
                             "notes": "Final text must be consumed using corpus.jsonl or this module's reader; core image block is source evidence. For original PNG, legacy original_dpi is only the derived-PDF coordinate basis; intrinsic DPI is unknown."},
                "coordinate_system": copy.deepcopy(bdoc["coordinate_system"]), "pages": [page],
                "blocks": [{"id": f"evidence-{pid}", "page": q, "bbox": [0, 0, page["width"], page["height"]],
                            "bbox_unit": page["unit"], "type": "image", "reading_order": 0, "text": "", "source": "rule",
                            "verification_status": "needs_review", "needs_review": True,
                            "image": {"asset_id": asset_id, "alt_text": "Canonical source page evidence; final text is in the handoff extension and corpus.jsonl"}}],
                "assets": [{"id": asset_id, "type": "scan", "path": "../" + asset_path,
                            "mime_type": mimetypes.guess_type(raster.name)[0] or "application/octet-stream",
                            "hash_sha256": raster_hash, "width_px": row["width_px"], "height_px": row["height_px"],
                            "original_dpi": core_dpi, "source_page": q}],
                "warnings": [{"code": "FINAL_TEXT_READER_REQUIRED", "message": "C线必须导入读取适配器或corpus.jsonl；仅消费核心blocks会遗漏融合文字。", "severity": "重要"},
                             {"code": "REVIEW_AND_PROJECT_BINDING_PENDING", "message": "真实测试材料尚未绑定生成项目；alignment_verified仅证明逐字符匹配，不等于人工/业务核准。", "severity": "重要"},
                             {"code": "FINAL_PAGINATION_PENDING", "message": "原材料页码与成品标书、目录、证明页码分离；成品页码待最终DOCX/PDF生成。", "severity": "重要"}],
                "needs_review": True}
        core["handoff"] = {
            "contract_version": CONTRACT_VERSION, "contract_status": "candidate_requires_generation_reader_integration",
            "purpose": "sample_test_corpus", "project_binding": copy.deepcopy(binding),
            "source_binding_policy": "exact_source_sha256_and_explicit_project_confirmation_required",
            "producer": {"route": prediction.get("version", "V2_candidate"), "prediction_file": inputs.ref(prediction_path),
                         "prediction_page_id": pid, "pipeline_contract": inputs.ref(contract_path), "manifest": inputs.ref(manifest_path)},
            "source": {"source_id": f"material-package-{package_sha[:16]}:{row['file_id']}:{source_hash[:16]}",
                       "file_id": row["file_id"], "archive_relative_path": row["source_path"].removeprefix("source/"),
                       "original_file": inputs.ref(source), "extension": ext, "package_sha256": package_sha},
            "source_page": source_page,
            "canonical_image": {"asset_id": asset_id, "path": asset_path, "path_base": "handoff_root",
                                "sha256": raster_hash, "width_px": row["width_px"], "height_px": row["height_px"],
                                "raster_dpi": row.get("raster_dpi"), "coordinate_basis_dpi": core_dpi,
                                "dpi_basis": "manifest_raster_render" if row.get("raster_dpi") else "derived_pdf_embedding_only_intrinsic_dpi_unknown"},
            "final_output": {"text": final["text"], "text_sha256": text_sha256(final["text"]),
                             "seal_text": final.get("seal") or "", "confidence": None, "sections": sections,
                             "tables": tables, "unverified_table_sections": unverified,
                             "table_structure_status": "not_applicable" if not tables and not unverified else "all_textually_aligned" if not unverified else "review_required",
                             "human_review_status": "unreviewed"},
            "raw_layout_evidence": {"intermediate_file": inputs.ref(b_path), "scope": "upstream_B_layout_not_final_approved_structure",
                                    "coordinate_frame": "source_page_pt_top_left", "tables": raw_tables,
                                    "block_ids": [b["id"] for b in raw_blocks]},
            "structured_stage_evidence": [{"source_stage": stage, "document_file": inputs.ref(path)} for stage, path, _ in candidates],
            "ocr_observations": [obs for key, variant in (("orig_scheme_a", "original"), ("p2_scheme_a", "P2_processed"))
                                 for obs in _observations(inputs, _resolve_contract_path(segment[key], contract_path), q, variant)],
            "supplemental_evidence": _supplemental_evidence(inputs, segment, contract_path, q),
            "generation_pagination": {"status": "pending_final_DOCX_PDF_pagination", "final_bid_page_number": None,
                                      "final_proof_page_number": None, "final_toc_page_number": None},
            "downstream_rules": None, "human_review_status": "unreviewed", "needs_review": True, "review_reasons": reasons,
            "limitations": ["No human review, business approval or V8 acceptance is implied by textual alignment.",
                            "Final fused sections have no calibrated confidence or precise bbox; both remain null.",
                            "Source table geometry describes source layout; no final bid layout is inferred.",
                            "Raw A probabilities belong to OCR observations, not the final fused text.",
                            "Legacy B confidence constants are retained separately, never used as API probabilities."]}
        base_validator.validate(core)
        handoff_validator.validate(core)
        write_json(output / page_rel, core)
        records.append(_record(core, page_rel))
        entries.append({"page_id": pid, "source_id": core["handoff"]["source"]["source_id"], "file_id": row["file_id"],
                        "source_page_number": q, "path": page_rel, "sha256": sha256(output / page_rel),
                        "final_text_sha256": text_sha256(final["text"]), "canonical_image_sha256": raster_hash,
                        "final_table_sections": len(tables) + len(unverified), "aligned_tables": len(tables),
                        "unverified_table_sections": len(unverified), "needs_review": True})
        review_pages.append({"page_id": pid, "reasons": reasons})
        counts.update({"pages": 1, "sections": len(sections), "final_table_sections": len(tables) + len(unverified),
                       "aligned_final_tables": len(tables), "unverified_final_table_sections": len(unverified),
                       "aligned_cells": sum(len(t["table"]["cells"]) for t in tables), "raw_B_tables": len(raw_tables),
                       "raw_B_cells": sum(len(t["table"]["cells"]) for t in raw_tables),
                       "raw_A_observations": len(core["handoff"]["ocr_observations"]),
                       "raw_A_words": sum(len(obs["words"]) for obs in core["handoff"]["ocr_observations"]),
                       "review_required_pages": 1})
        for evidence in core["handoff"]["supplemental_evidence"]:
            counts[f"{evidence['source_role']}_units"] += len(evidence["units"])
        for table in tables:
            counts[f"aligned_tables_from_{table['source_stage']}"] += 1
    corpus_path = output / "corpus.jsonl"
    corpus_path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    index = {"contract_version": CONTRACT_VERSION, "created_at": created_at,
             "status": "candidate_not_human_approved", "purpose": "sample_test_corpus", "project_binding": binding,
             "producer": {"prediction": inputs.ref(prediction_path), "manifest": inputs.ref(manifest_path),
                          "pipeline_contract": inputs.ref(contract_path), "inventory": inputs.ref(materials / "inventory.json")},
             "source_file_count": len(inventory_files), "page_count": len(entries), "pages": entries,
             "corpus": {"path": "corpus.jsonl", "sha256": sha256(corpus_path), "records": len(records)},
             "assets": {"path": "assets", "unique_images": len({e["canonical_image_sha256"] for e in entries})},
             "counts": dict(counts), "ocr_calls": 0,
             "generation_reader": {"module": "ocr_suite.export.base", "entry_point": "iter_handoff_pages",
                                   "standalone_file": "handoff_reader.py",
                                   "integration_status": "must_be_explicitly_imported_by_generation_C_line",
                                   "core_blocks_only_are_insufficient": True}}
    write_json(output / "index.json", index)
    report = validate_handoff(output / "index.json", prediction_path=prediction_path)
    report.update({"counts": dict(counts), "review_required": review_pages, "unverified_final_tables": table_review,
                   "ocr_calls": 0, "recognition_sources_modified": False, "generation_directory_writes": 0,
                   "completion_status": "export_complete_review_and_generation_integration_pending"})
    write_json(output / "validation_report.json", report)
    (output / "README.txt").write_text(
        "全量识别交接包：143页测试材料的候选V2输出；实际数量以index.json为准。\n"
        "生成侧 C 线须显式 import ocr_suite.export.base.iter_handoff_pages，或逐行读 corpus.jsonl。\n"
        "不依赖识别侧仓库的便携读取器：将本交接目录加入Python路径，from handoff_reader import iter_handoff_pages；无需jsonschema/OCR依赖。\n"
        "每条记录包含 final_text、seal_text、sections、可证表结构、图片引用及来源页码。只读核心 blocks 将只得到证据图，不能完成文字接入。\n"
        "用法：for page in iter_handoff_pages('/绝对路径/index.json'): print(page['final_text'])\n"
        "当前默认 sample_test_corpus / test_corpus_unbound；不同材料项目不得因名称相似自动绑定。正式绑定需项目确认与全部原文件 SHA-256 精确一致。\n"
        "alignment_verified 仅指唯一来源表格按 Unicode 非空白字符逐字与最终 table section 一致；表格行列合并及坐标来自真实结构，并不代表人工或业务核准。\n"
        "未对齐的最终表格仍保留完整最终文字，原 B 结构单独保留 not_verified，不可作为最终核准 cell 使用。见 validation_report.json。\n"
        "所有 final section bbox / confidence 为 null；真实 A 概率仅在 ocr_observations；B legacy confidence 单列，不能当 API 置信度。\n"
        "supplemental_evidence保留原补读、允许进入融合的补读、竖排全部本页unit与文件SHA。补读pr为存在的A词概率均值；竖排历史prob可能对未知概率补0，保留legacy原值，规范confidence=null。\n"
        "原页码保留。Office 页码以指定转换 PDF 及环境文件哈希为准。成品标书/证明/目录页码均 null，待最终 DOCX/PDF 分页。\n"
        "资产只存一次，页面核心 assets.path 相对页面 JSON，corpus canonical_image.path 相对交接根目录。\n"
        "原 PNG 的物理 DPI 未知：扩展 raster_dpi=null。核心 original_dpi 为兼容 schema 的既有派生 PDF 坐标基准，绝非原图物理 DPI。\n"
        "本包不等于完成生成侧整本验收：项目绑定、C线导入、未对齐结构与人工复核仍待处理。0 次新增 OCR。\n",
        encoding="utf-8")
    return {"output_dir": str(output), "index_path": str(output / "index.json"),
            "validation_report": str(output / "validation_report.json"), "counts": dict(counts), "valid": report["valid"]}


def iter_handoff_pages(index_path, expected_project_key=None, verify_hashes=True) -> Iterator[dict]:
    """Generation-side read adapter: delivers the actual final text and evidence.

    It never binds sources by a company/name string. Passing an expected project
    key rejects this default unbound test corpus until explicit hash-confirmed
    binding has been supplied during export.
    """
    index_path = Path(index_path).resolve()
    index, root = read_json(index_path), index_path.parent
    binding = index["project_binding"]
    if expected_project_key is not None and (binding["status"] != "explicit_source_hash_confirmation" or binding["project_key"] != expected_project_key):
        raise ValueError("Handoff is unbound or belongs to a different explicitly confirmed project")
    corpus_path = root / index["corpus"]["path"]
    if verify_hashes and sha256(corpus_path) != index["corpus"]["sha256"]:
        raise ValueError("corpus SHA-256 mismatch")
    entries = {e["page_id"]: e for e in index["pages"]}
    seen = set()
    for line in corpus_path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        pid = record["page_id"]
        if pid not in entries or pid in seen:
            raise ValueError("missing/duplicate/unexpected corpus page ID")
        seen.add(pid)
        entry = entries[pid]
        page_path = root / record["page_json"]
        if verify_hashes and sha256(page_path) != entry["sha256"]:
            raise ValueError(f"page JSON SHA-256 mismatch: {pid}")
        core = read_json(page_path)
        if record != _record(core, record["page_json"]):
            raise ValueError(f"corpus record differs from page extension: {pid}")
        if text_sha256(record["final_text"]) != entry["final_text_sha256"]:
            raise ValueError(f"final text SHA-256 mismatch: {pid}")
        asset_path = root / record["canonical_image"]["path"]
        if verify_hashes and sha256(asset_path) != record["canonical_image"]["sha256"]:
            raise ValueError(f"canonical image SHA-256 mismatch: {pid}")
        record["canonical_image_absolute_path"] = str(asset_path.resolve())
        record["page_json_absolute_path"] = str(page_path.resolve())
        # The flat corpus keeps recognition text compact. The adapter joins its
        # page evidence so C-line callers can also retain all actual coordinates
        # and raw/aggregate probabilities without opening a second file.
        record["ocr_observations"] = copy.deepcopy(core["handoff"]["ocr_observations"])
        record["supplemental_evidence"] = copy.deepcopy(core["handoff"]["supplemental_evidence"])
        record["raw_layout_evidence"] = copy.deepcopy(core["handoff"]["raw_layout_evidence"])
        yield record
    if seen != set(entries) or len(seen) != index["page_count"]:
        raise ValueError("corpus/index page coverage mismatch")


def validate_handoff(index_path, prediction_path=None):
    """Full local checks, including schema, source references and character identity."""
    index_path = Path(index_path).resolve()
    root, index, inputs = index_path.parent, read_json(index_path), _Inputs()
    validators = {name: Draft202012Validator(read_json(SCHEMA_DIR / name), format_checker=FormatChecker())
                  for name in ("intermediate.schema.json", "recognition_handoff.schema.json", "handoff_index.schema.json", "corpus_record.schema.json")}
    validators["handoff_index.schema.json"].validate(index)
    prediction = inputs.read(prediction_path or index["producer"]["prediction"]["path"])
    for ref in index["producer"].values():
        if inputs.hash(ref["path"]) != ref["sha256"]:
            raise ValueError("handoff input reference SHA-256 mismatch")
    checked = []
    for record in iter_handoff_pages(index_path):
        validators["corpus_record.schema.json"].validate(record)
        pid = record["page_id"]
        core = inputs.read(record["page_json_absolute_path"])
        validators["intermediate.schema.json"].validate(core)
        validators["recognition_handoff.schema.json"].validate(core)
        h = core["handoff"]
        for ref in [h["source"]["original_file"], h["source_page"]["render_pdf"],
                    *h["source_page"]["conversion_environment_refs"], h["raw_layout_evidence"]["intermediate_file"],
                    *(s["document_file"] for s in h["structured_stage_evidence"]),
                    *(obs["raw_file"] for obs in h["ocr_observations"]),
                    *(e["source_file"] for e in h["supplemental_evidence"])]:
            if inputs.hash(ref["path"]) != ref["sha256"]:
                raise ValueError(f"source evidence reference SHA-256 mismatch: {pid}")
        final = prediction["pages"][pid]
        if record["final_text"] != final["text"] or record["seal_text"] != (final.get("seal") or ""):
            raise ValueError(f"final prediction characters differ: {pid}")
        if [{"section": s["section"], "text": s["text"], **s["source_section_metadata"]} for s in record["sections"]] != final["sections"]:
            raise ValueError(f"final section characters differ: {pid}")
        if "\n".join(s["text"] for s in record["sections"]) != record["final_text"]:
            raise ValueError(f"section join differs: {pid}")
        q = record["source_page"]["source_page_number"]
        if q != core["pages"][0]["page_number"] or q != record["source_page"]["render_pdf_page_number"]:
            raise ValueError(f"original page number changed: {pid}")
        assert all(v is None for k, v in record["generation_pagination"].items() if k != "status")
        assert h["final_output"]["confidence"] is None
        assert all(s["bbox"] is None and s["confidence"] is None for s in record["sections"])
        assets = {a["id"]: a for a in core["assets"]}
        for block in core["blocks"]:
            assert block["page"] == q and block["image"]["asset_id"] in assets
        for asset in assets.values():
            asset_path = Path(record["page_json_absolute_path"]).parent / asset["path"]
            assert asset_path.resolve() == Path(record["canonical_image_absolute_path"])
            assert inputs.hash(asset_path) == asset["hash_sha256"]
        rawdoc = inputs.read(h["raw_layout_evidence"]["intermediate_file"]["path"])
        for table in h["raw_layout_evidence"]["tables"]:
            block = next(b for b in rawdoc["blocks"] if b["id"] == table["raw_block_id"] and b["page"] == q)
            assert table["table"] == block["table"] and table["confidence"] is None
            assert table["final_cell_alignment"] == "not_verified"
        sections = {s["id"]: s for s in record["sections"]}
        final_table_ids = {s["id"] for s in record["sections"] if s["section"] == "table"}
        aligned_ids = {t["final_section_id"] for t in record["tables"]}
        unverified_ids = {t["final_section_id"] for t in record["unverified_final_table_sections"]}
        assert not (aligned_ids & unverified_ids) and aligned_ids | unverified_ids == final_table_ids
        for table in record["tables"]:
            doc = inputs.read(table["source_document"]["path"])
            assert inputs.hash(table["source_document"]["path"]) == table["source_document"]["sha256"]
            block = next(b for b in doc["blocks"] if b["id"] == table["source_block_id"] and b["page"] == q)
            assert table["table"] == block["table"] and not _table_structure_errors(table["table"])
            assert table["bbox"] == block.get("bbox") and table["confidence"] is None
            assert table["cell_text_alignment"] == _cell_alignment(table["table"], sections[table["final_section_id"]]["text"])
            assert table["human_review_status"] == "unreviewed" and table["needs_review"]
            assert table["legacy_adapter_confidence"] == block.get("confidence")
        for obs in h["ocr_observations"]:
            source_folder = Path(obs["raw_file"]["path"]).parents[1]
            expected = next(o for o in _observations(inputs, source_folder, q, obs["variant"])
                            if o["source_role"] == obs["source_role"])
            assert obs == expected
        for evidence in h["supplemental_evidence"]:
            source = inputs.read(evidence["source_file"]["path"])
            expected = [u for u in source.get("units") or [] if int(u["page"]) == q]
            assert [u["source_unit"] for u in evidence["units"]] == expected
            for normalized, original in zip(evidence["units"], expected):
                assert normalized["bbox_px"] == original.get("box_px") and normalized["center_pt"] == original.get("center_pt")
                if evidence["source_role"] == "vertical_results":
                    assert normalized["confidence"] is None
                    assert normalized["legacy_reported_probability"] == (original.get("best") or {}).get("prob")
                else:
                    assert normalized["confidence"] == original.get("pr")
        checked.append({"page_id": pid, "schema_valid": True, "source_references_sha256_valid": True,
                        "source_page_number_preserved": True, "image_sha256_valid": True,
                        "final_text_character_equal_prediction": True, "unknown_geometry_and_probabilities_not_fabricated": True,
                        "raw_A_probabilities_equal_source": True, "supplemental_units_equal_source": True,
                        "aligned_tables": len(record["tables"]), "unverified_table_sections": len(record["unverified_final_table_sections"])})
    assert {p["page_id"] for p in checked} == set(prediction["pages"])
    return {"valid": True, "page_count": len(checked), "schema_validation": "all_pages_core_and_handoff_and_corpus_plus_index",
            "reader_final_text_equal_prediction": True, "sample_binding_default_is_unbound": index["project_binding"]["status"] == "test_corpus_unbound",
            "pages": checked}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prediction", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--contract", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--intermediate-root")
    args = parser.parse_args()
    print(json.dumps(export_handoff(args.prediction, args.manifest, args.contract, args.output,
                                    intermediate_root=args.intermediate_root), ensure_ascii=False))


if __name__ == "__main__":
    main()
