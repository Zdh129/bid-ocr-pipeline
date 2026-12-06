"""Source-bound document evidence and reversible presentation experiments.

The store indexes existing paid observations. It never makes OCR/network calls
and does not turn model agreement into human verification. Asset reuse saves
local indexing work only; paid cold recognition is accounted for separately.
"""
from __future__ import annotations

from collections import defaultdict
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sqlite3
import time
import unicodedata

VERSION = "evidence-store:1.2.0"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def file_sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def norm(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text or "") if not c.isspace())


def _db(store):
    folder = Path(store)
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(folder / "evidence.sqlite")
    db.row_factory = sqlite3.Row
    db.executescript("""
      CREATE TABLE IF NOT EXISTS assets(asset_key TEXT PRIMARY KEY, source_sha TEXT NOT NULL,
        profile_sha TEXT NOT NULL, signature TEXT NOT NULL, page_count INTEGER NOT NULL);
      CREATE TABLE IF NOT EXISTS pages(page_key TEXT PRIMARY KEY, asset_key TEXT NOT NULL,
        source_sha TEXT NOT NULL, original_page INTEGER NOT NULL, payload TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS nodes(node_id TEXT PRIMARY KEY, page_key TEXT NOT NULL,
        source_sha TEXT NOT NULL, original_page INTEGER NOT NULL, kind TEXT NOT NULL,
        text TEXT NOT NULL, payload TEXT NOT NULL);
      CREATE INDEX IF NOT EXISTS by_source_page ON nodes(source_sha,original_page,kind);
      CREATE TABLE IF NOT EXISTS edges(edge_id TEXT PRIMARY KEY,page_key TEXT NOT NULL,
        source_id TEXT NOT NULL,target_id TEXT NOT NULL,relation TEXT NOT NULL,payload TEXT NOT NULL);
      CREATE INDEX IF NOT EXISTS edges_by_page ON edges(page_key);
      CREATE TABLE IF NOT EXISTS projects(project_key TEXT PRIMARY KEY, hashes TEXT NOT NULL,
        confirmation TEXT NOT NULL, test_only INTEGER NOT NULL);
      CREATE TABLE IF NOT EXISTS views(node_id TEXT PRIMARY KEY, text TEXT NOT NULL, head TEXT);
      CREATE TABLE IF NOT EXISTS operations(op_id TEXT PRIMARY KEY,node_id TEXT NOT NULL,
        before_text TEXT NOT NULL,after_text TEXT NOT NULL,previous_head TEXT,payload TEXT NOT NULL,
        reverted INTEGER NOT NULL DEFAULT 0);
    """)
    return db


def _reader(index_path):
    path = Path(index_path).resolve()
    code = path.parent / "integrated_reader.py"
    declared = load(path)["reader"]
    if code.name != declared["path"] or file_sha(code) != declared["sha256"]:
        raise ValueError("Trusted handoff reader code differs from its manifest")
    spec = importlib.util.spec_from_file_location("_evidence_verified_reader_" + file_sha(code)[:12], code)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.iter_integrated_pages(path)


def _nodes(record, core, asset_key, page_key, extra=None):
    """Source text/probability remain unmodified; fused sections carry no fake bbox."""
    h = core["handoff"]
    source_sha = record["source_sha256"]
    original_page = record["source_page"]["source_page_number"]
    common = {"source_sha256": source_sha, "source_file_id": record["source_file_id"],
              "page_id": record["page_id"], "source_page_number": original_page,
              "execution_page_number": record["execution_source_page"]["source_page_number"],
              "source_original_file": copy.deepcopy(record["original_source"]["file"]),
              "source_page_map": copy.deepcopy(record["source_extraction"]),
              "human_review_status": "unreviewed", "project_binding": copy.deepcopy(record["project_binding"])}
    if extra:
        for key in ("layout_text_provenance", "layout_geometry_provenance"):
            if key in extra:
                if not isinstance(extra[key], dict) or not extra[key].get("provider"):
                    raise ValueError("Mixed-layout provenance must explicitly name its provider")
                common[key] = copy.deepcopy(extra[key])
    rows = []
    def add(kind, text, slot, **fields):
        payload = {**common, "kind": kind, "text": text or "", "bbox": None,
                   "coordinate_frame": None, "confidence": None, **fields}
        node_id = "ev_" + digest({"asset": asset_key, "page": page_key, "kind": kind, "slot": slot})
        payload["node_id"] = node_id
        rows.append((node_id, page_key, source_sha, original_page, kind, text or "", canonical(payload)))
        return node_id
    for obs_index, observation in enumerate(h["ocr_observations"]):
        for index, word in enumerate(observation["words"]):
            add("ocr_word", word["text"], [obs_index, index],
                bbox=copy.deepcopy(word["bbox_px"]), coordinate_frame=observation["coordinate_frame"],
                confidence=word["confidence"], probability=copy.deepcopy(word["probability"]),
                confidence_origin=observation["confidence_origin"], chars=copy.deepcopy(word.get("chars", [])),
                variant=observation["variant"], source_role=observation["source_role"], endpoint=observation["endpoint"],
                raw_file=copy.deepcopy(observation["raw_file"]), observation_index=obs_index)
            # This is the API's observed sequence, not an asserted final reading
            # order; logical row/column ownership is represented separately.
            payload = json.loads(rows[-1][6]); payload["source_word_index"] = index
            for key in ("provider", "model", "text_provenance", "geometry_provenance"):
                if key in observation:
                    payload[key] = copy.deepcopy(observation[key])
            rows[-1] = (*rows[-1][:6], canonical(payload))
    for index, section in enumerate(record["sections"]):
        add("final_section", section["text"], index, source_section=copy.deepcopy(section),
            final_geometry_alignment="not_available", confidence_origin="unknown_fused_probability")
    add("final_seal", record["seal_text"], "final_seal", confidence_origin="unknown_fused_probability",
        meaning="Recognized visible seal text only, not authenticity certification")
    add("canonical_page_image", "", "canonical_page_image",
        bbox=[0, 0, record["canonical_image"]["width_px"], record["canonical_image"]["height_px"]],
        coordinate_frame="canonical_page_raster_px", image=copy.deepcopy(record["canonical_image"]),
        image_absolute_path=record["canonical_image_absolute_path"])
    raw_ref = h["raw_layout_evidence"]["intermediate_file"]
    if file_sha(raw_ref["path"]) != raw_ref["sha256"]:
        raise ValueError("Raw B block document changed")
    raw_doc = load(raw_ref["path"])
    for index, block in enumerate(raw_doc["blocks"]):
        if block["page"] != common["execution_page_number"]:
            continue
        add("raw_B_block", block.get("text") or "", index,
            bbox=copy.deepcopy(block.get("bbox")), coordinate_frame="source_page_pt_top_left",
            raw_block=copy.deepcopy(block), source_document=copy.deepcopy(raw_ref), block_type=block["type"],
            legacy_adapter_confidence=block.get("confidence"), confidence_origin="B_adapter_constant_not_API_probability")
    for table_index, table in enumerate(h["raw_layout_evidence"]["tables"]):
        structure = table["table"]
        table_id = "tbl_" + digest([asset_key, page_key, table["raw_block_id"]])
        add("source_table", "", table_index, source_table_id=table_id,
            source_block_id=table["raw_block_id"], dimensions={"rows": structure["n_rows"], "cols": structure["n_cols"]},
            final_cell_alignment="not_verified", source_document=copy.deepcopy(h["raw_layout_evidence"]["intermediate_file"]))
        for cell_index, cell in enumerate(structure["cells"]):
            add("source_table_cell", cell.get("text", ""), [table_index, cell_index],
                bbox=copy.deepcopy(cell.get("bbox")), coordinate_frame="source_page_pt_top_left",
                source_table_id=table_id, source_block_id=table["raw_block_id"],
                row=cell["row"], col=cell["col"], rowspan=cell.get("rowspan", 1), colspan=cell.get("colspan", 1),
                source_cell=copy.deepcopy(cell), dimensions={"rows": structure["n_rows"], "cols": structure["n_cols"]},
                final_cell_alignment="not_verified", confidence_origin="unknown_API_probability",
                legacy_adapter_confidence=table.get("legacy_adapter_confidence"))
    for table_index, table in enumerate(record.get("tables", [])):
        for cell_index, cell in enumerate(table["table"]["cells"]):
            add("aligned_final_cell", cell.get("text", ""), [table_index, cell_index],
                bbox=copy.deepcopy(cell.get("bbox")), coordinate_frame="source_page_pt_top_left",
                source_cell=copy.deepcopy(cell), row=cell["row"], col=cell["col"],
                final_section_id=table["final_section_id"], alignment_status="source_text_exact",
                source_table=copy.deepcopy({k: v for k, v in table.items() if k != "table"}))
    for table_index, table in enumerate(record.get("derived_tables", [])):
        for cell_index, cell in enumerate(table["cells"]):
            add("derived_cell", cell["final_text"], [table_index, cell_index],
                bbox=copy.deepcopy(cell["source_cell"].get("bbox")), coordinate_frame="source_page_pt_top_left",
                source_cell=copy.deepcopy(cell["source_cell"]), edits=copy.deepcopy(cell["edits"]),
                alignment_status="rule_derived_cell_overlay", derivation=copy.deepcopy(table))
    for file_index, evidence in enumerate(h["supplemental_evidence"]):
        for unit_index, unit in enumerate(evidence["units"]):
            add("supplemental_unit", unit.get("r_text") or unit.get("text") or "", [file_index, unit_index],
                bbox=copy.deepcopy(unit.get("box_px")), coordinate_frame="canonical_page_raster_px",
                reported_probability=unit.get("pr"), probability_status="reported_aggregate_not_final_probability",
                unit=copy.deepcopy(unit), source_file=copy.deepcopy(evidence["source_file"]),
                source_role=evidence["source_role"])
    if extra:
        if extra.get("source_sha256") != source_sha:
            raise ValueError("Additional views belong to another source file")
        for key in ("complete_text", "display_text"):
            if key in extra:
                add("quality_" + key, extra[key], key, confidence_origin="unknown_fused_probability",
                    view_status="caller_supplied_quality_view",
                    text_provenance=copy.deepcopy(extra.get(key + "_provenance", extra.get("provenance"))))
        for index, operation in enumerate(extra.get("operations", [])):
            add("imported_operation", "", index, operation=copy.deepcopy(operation),
                execution_status="recorded_only_not_reexecuted")
    return rows


def _edges(node_rows, page_key):
    nodes = [json.loads(row[6]) for row in node_rows]
    rows, words, tables = [], defaultdict(list), {}
    def edge(source, target, relation, metadata):
        payload = {"relation": relation, "source": source, "target": target, **metadata}
        rows.append(("edge_" + digest(payload), page_key, source, target, relation, canonical(payload)))
    for node in nodes:
        edge(page_key, node["node_id"], "page_contains_evidence", {"assertion": "source-membership_only"})
        if node["kind"] == "source_table":
            tables[node["source_table_id"]] = node["node_id"]
        if node["kind"] == "ocr_word":
            words[(node["observation_index"], node["variant"], node["source_role"])].append(node)
    cells_by_row = defaultdict(list)
    for node in nodes:
        if node["kind"] == "source_table_cell":
            edge(tables[node["source_table_id"]], node["node_id"], "source_table_has_cell",
                 {"row": node["row"], "col": node["col"], "rowspan": node["rowspan"], "colspan": node["colspan"],
                  "final_fused_alignment": "not_verified"})
            cells_by_row[(node["source_table_id"], node["row"])].append(node)
    for cells in cells_by_row.values():
        cells.sort(key=lambda n: n["col"])
        for a, b in zip(cells, cells[1:]):
            edge(a["node_id"], b["node_id"], "next_source_cell_in_row", {"row": a["row"], "reading_order_status": "source_grid_order_not_final_fused_order"})
    for line in words.values():
        line.sort(key=lambda n: n["source_word_index"])
        for a, b in zip(line, line[1:]):
            edge(a["node_id"], b["node_id"], "next_API_observed_word", {"reading_order_status": "observed_sequence_only"})
    return rows


def build_evidence_store(index_paths, out, *, processing_profile=None, extras_by_page=None, source_sha256s=None):
    """Index trusted handoffs; exact repeat skips rebuilding unchanged assets.

    Cache identity includes original SHA, declared version/config and exact
    observed evidence signatures. It is intentionally conservative across runs.
    """
    started = time.perf_counter()
    profile = processing_profile or {"recognition_version": "R2_integrated_fixed_V2",
                                     "processing_version": VERSION, "configuration": "source_preserving_v1"}
    profile_sha = digest(profile)
    groups = defaultdict(list)
    input_indexes = []
    for index_path in index_paths:
        input_indexes.append({"path": str(Path(index_path).resolve()), "sha256": file_sha(index_path)})
        for record in _reader(index_path):
            if source_sha256s is not None and record["source_sha256"] not in set(source_sha256s):
                continue
            core = load(record["page_json_absolute_path"])
            extra = (extras_by_page or {}).get(record["page_id"])
            # Only evidence content participates; source absolute paths and page
            # IDs are retained in occurrences but are not used as recognition.
            signature = digest({"source_sha": record["source_sha256"], "page": record["source_page"]["source_page_number"],
                                "image_sha": record["canonical_image"]["sha256"],
                                "core_sha": file_sha(record["page_json_absolute_path"]), "extra": extra})
            groups[record["source_sha256"]].append((record, core, signature, extra))
    db = _db(out)
    stats = {"source_files": len(groups), "pages": sum(len(x) for x in groups.values()),
             "assets_built": 0, "assets_reused": 0, "nodes_inserted": 0,
             "external_API_calls": 0, "OCR_cost_claimed_saved": False}
    try:
        for source_sha, records in groups.items():
            signature = digest(sorted((r[0]["source_page"]["source_page_number"], r[2]) for r in records))
            asset_key = "asset_" + digest({"source_sha256": source_sha, "profile_sha256": profile_sha,
                                           "prepared_evidence_signature": signature})
            existing = db.execute("SELECT * FROM assets WHERE asset_key=?", (asset_key,)).fetchone()
            if existing:
                if existing["signature"] != signature or existing["page_count"] != len(records):
                    raise ValueError("Asset version is inconsistent")
                # Do not trust a cache marker alone: verify stored page/node
                # payload hashes against separately frozen build manifest.
                pages = db.execute("SELECT payload FROM pages WHERE asset_key=?", (asset_key,)).fetchall()
                if len(pages) != len(records):
                    raise ValueError("Asset cache lacks source pages")
                for page in pages:
                    value = json.loads(page["payload"])
                    nodes = db.execute("SELECT node_id,payload FROM nodes WHERE page_key=? ORDER BY node_id", (value["page_key"],)).fetchall()
                    if digest([[n["node_id"], n["payload"]] for n in nodes]) != value["node_payloads_sha256"]:
                        raise ValueError("Cached evidence payload was changed")
                    edges = db.execute("SELECT edge_id,payload FROM edges WHERE page_key=? ORDER BY edge_id", (value["page_key"],)).fetchall()
                    if digest([[n["edge_id"], n["payload"]] for n in edges]) != value["edge_payloads_sha256"]:
                        raise ValueError("Cached source relationships were changed")
                stats["assets_reused"] += 1
                continue
            rows, all_edges = [], []
            for record, core, page_sig, extra in records:
                page_key = "page_" + digest([asset_key, record["source_page"]["source_page_number"]])
                node_rows = _nodes(record, core, asset_key, page_key, extra)
                edge_rows = _edges(node_rows, page_key)
                payload = {"page_key": page_key, "page_id": record["page_id"], "asset_key": asset_key,
                           "source_sha256": source_sha, "original_page": record["source_page"]["source_page_number"],
                           "execution_page": record["execution_source_page"]["source_page_number"],
                           "source_file": copy.deepcopy(record["original_source"]["file"]),
                           "canonical_image": copy.deepcopy(record["canonical_image"]),
                           "canonical_image_absolute_path": record["canonical_image_absolute_path"],
                           "source_page_map": copy.deepcopy(record["source_extraction"]), "source_signature": page_sig,
                           "node_payloads_sha256": digest([[r[0], r[6]] for r in sorted(node_rows, key=lambda x: x[0])]),
                           "edge_payloads_sha256": digest([[r[0], r[5]] for r in sorted(edge_rows, key=lambda x: x[0])])}
                db.execute("INSERT INTO pages VALUES(?,?,?,?,?)", (page_key, asset_key, source_sha, payload["original_page"], canonical(payload)))
                rows.extend(node_rows)
                all_edges.extend(edge_rows)
            db.executemany("INSERT INTO nodes VALUES(?,?,?,?,?,?,?)", rows)
            db.executemany("INSERT INTO edges VALUES(?,?,?,?,?,?)", all_edges)
            db.execute("INSERT INTO assets VALUES(?,?,?,?,?)", (asset_key, source_sha, profile_sha, signature, len(records)))
            stats["assets_built"] += 1
            stats["nodes_inserted"] += len(rows)
        db.commit()
        stats["total_asset_versions"] = db.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
        stats["total_nodes"] = db.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
        stats["total_edges"] = db.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
    finally:
        db.close()
    stats.update(elapsed_seconds=time.perf_counter() - started, store_version=VERSION,
                 profile_sha256=profile_sha, processing_profile=profile, input_indexes=input_indexes,
                 cost_scope="Local indexing only; all source OCR/parser calls were already paid or quota-backed and remain cold recognition costs")
    Path(out, "last_build.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    return stats


def bind_project(store, project_key, source_sha256s, confirmation_reference, *, test_only=True):
    """Explicit test/production scope registry; never infer binding by name."""
    if not project_key or not confirmation_reference or not source_sha256s:
        raise ValueError("Project binding requires a key, exact hashes and confirmation reference")
    hashes = sorted(set(source_sha256s))
    db = _db(store)
    try:
        known = {r[0] for r in db.execute("SELECT DISTINCT source_sha FROM assets")}
        if not set(hashes) <= known:
            raise ValueError("Binding includes an unknown source SHA")
        value = (canonical(hashes), confirmation_reference, int(test_only))
        existing = db.execute("SELECT hashes,confirmation,test_only FROM projects WHERE project_key=?", (project_key,)).fetchone()
        if existing and tuple(existing) != value:
            raise ValueError("Existing project binding cannot be silently replaced")
        db.execute("INSERT OR IGNORE INTO projects VALUES(?,?,?,?)", (project_key, *value))
        db.commit()
    finally:
        db.close()


def _page_nodes(db, task):
    binding = db.execute("SELECT * FROM projects WHERE project_key=?", (task.get("project_key"),)).fetchone()
    if not binding:
        return None, "project_unbound"
    if task.get("source_sha256") not in json.loads(binding["hashes"]):
        return None, "project_source_mismatch"
    assets = db.execute("SELECT asset_key FROM assets WHERE source_sha=?", (task["source_sha256"],)).fetchall()
    requested = task.get("asset_key")
    if requested and requested not in {r[0] for r in assets}:
        return None, "wrong_asset_version"
    if not requested and len(assets) != 1:
        return None, "multiple_asset_versions_require_selection"
    asset_key = requested or assets[0][0]
    pages = db.execute("SELECT payload FROM pages WHERE asset_key=? AND original_page=?", (asset_key, task.get("source_page_number"))).fetchall()
    if len(pages) != 1:
        return None, "source_page_missing_or_ambiguous"
    page = json.loads(pages[0][0])
    rows = db.execute("SELECT node_id,payload FROM nodes WHERE page_key=? ORDER BY node_id", (page["page_key"],)).fetchall()
    if digest([[r["node_id"], r["payload"]] for r in rows]) != page["node_payloads_sha256"]:
        raise ValueError("Evidence page/node payload integrity failed")
    if not rows:
        return None, "source_page_missing"
    return [json.loads(r["payload"]) for r in rows], None


def _line_groups(nodes):
    groups = defaultdict(list)
    for node in nodes:
        if node["kind"] == "ocr_word":
            groups[(node["observation_index"], node["variant"], node["source_role"])].append(node)
    for words in groups.values():
        lines = []
        for word in sorted(words, key=lambda w: (w["bbox"][1], w["bbox"][0])):
            box = word["bbox"]
            for line in lines:
                a = line[0]["bbox"]
                if min(a[3], box[3]) - max(a[1], box[1]) >= .5 * min(a[3]-a[1], box[3]-box[1]):
                    line.append(word)
                    break
            else:
                lines.append([word])
        for line in lines:
            yield sorted(line, key=lambda w: w["bbox"][0])


def query_tasks(store, tasks):
    """Return observed source-bound candidates or explicit gaps/conflicts.

    OCR text and line/cell grouping are evidence, not human approval. A task
    response never means certificate authenticity or business compliance.
    """
    db = _db(store)
    results = []
    try:
        for task in tasks:
            if task.get("scopes"):
                results.append(query_unique_field(store, task))
                continue
            base = {"task_id": task["task_id"], "project_key": task.get("project_key"),
                    "source_sha256": task.get("source_sha256"), "source_page_number": task.get("source_page_number"),
                    "semantic_role": task.get("semantic_role"), "required": bool(task.get("required")),
                    "query_spec": copy.deepcopy(task),
                    "human_review_status": "unreviewed", "external_API_calls": 0}
            nodes, reason = _page_nodes(db, task)
            candidates = []
            if reason:
                results.append({**base, "status": "gap", "gap_reason": reason, "candidates": []})
                continue
            if task["kind"] in {"label_value", "text_anchor"}:
                for line in _line_groups(nodes):
                    text = " ".join(n["text"] for n in line)
                    anchor = task.get("label_pattern", task.get("anchor_pattern"))
                    if not re.search(anchor, text):
                        continue
                    if task["kind"] == "label_value":
                        match = re.search(anchor, text)
                        value = re.search(task["value_pattern"], text[match.end():])
                        if not value:
                            continue
                        value = value.group()
                    else:
                        value = text
                    boxes = [n["bbox"] for n in line]
                    candidates.append({"value": value, "evidence_ids": [n["node_id"] for n in line],
                                       "observed_line": text, "source_kind": "ocr_line",
                                       "bbox": [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)],
                                       "coordinate_frame": "canonical_page_raster_px", "confidence": None,
                                       "source_variant": line[0]["variant"], "probability_semantics": "individual_word_values_preserved_in_nodes; no invented final probability"})
            elif task["kind"] == "table_row":
                tables = defaultdict(list)
                for node in nodes:
                    if node["kind"] == "source_table_cell":
                        tables[node["source_table_id"]].append(node)
                anchor = task["row_anchor"]
                for table_id, cells in tables.items():
                    matching_rows = {n["row"] for n in cells if n["col"] == anchor["column"] and norm(n["text"]) == norm(anchor["exact"])}
                    for row in matching_rows:
                        selected = [n for n in cells if n["row"] == row and n["col"] in task["required_columns"]]
                        if {n["col"] for n in selected} != set(task["required_columns"]):
                            continue
                        selected.sort(key=lambda n: n["col"])
                        candidates.append({"value": {str(n["col"]): n["text"] for n in selected},
                                           "evidence_ids": [n["node_id"] for n in selected],
                                           "source_kind": "raw_source_table_row", "source_table_id": table_id,
                                           "row": row, "cells": [{"node_id": n["node_id"], "row": n["row"], "col": n["col"], "bbox": n["bbox"]} for n in selected],
                                           "coordinate_frame": "source_page_pt_top_left", "confidence": None,
                                           "final_fused_cell_alignment": "not_verified"})
            else:
                raise ValueError("Unsupported evidence task kind")
            values = defaultdict(list)
            for candidate in candidates:
                values[canonical(candidate["value"] if isinstance(candidate["value"], dict) else norm(candidate["value"]))].append(candidate)
            status = "gap" if not values else "conflict" if len(values) > 1 else "observed_candidate"
            result = {**base, "status": status, "candidates": candidates,
                      "corroboration": "same_value_across_observed_input_variants" if len(candidates)>1 and len(values)==1 else "none",
                      "independent_model_or_human_confirmation": False}
            if status == "gap":
                result["gap_reason"] = "requested_value_not_observed"
            if status == "observed_candidate":
                result["value"] = candidates[0]["value"]
                result["evidence_ids"] = sorted({x for c in candidates for x in c["evidence_ids"]})
            results.append(result)
    finally:
        db.close()
    return {"tasks": results, "external_API_calls": 0,
            "scope": "Demand query over existing full OCR evidence; not a measured reduction of first-run OCR requests"}


def query_unique_field(store, task):
    """Correlate explicitly scoped candidates; incompatible values stay visible.

    Entity/role must be declared before querying. The function never infers that
    a tender-recommended brand is a bidder's manufacturer. Missing required
    scopes do not silently become confirmation of another version's value.
    """
    if not task.get("entity_id") or not task.get("semantic_role") or not task.get("scopes"):
        raise ValueError("Unique-field aggregation requires explicit entity, role and source scopes")
    queries = []
    for index, scope in enumerate(task["scopes"]):
        if scope.get("entity_id", task["entity_id"]) != task["entity_id"] or scope.get("semantic_role", task["semantic_role"]) != task["semantic_role"]:
            raise ValueError("Do not combine evidence from different entities or semantic roles")
        if not scope.get("source_sha256") or not scope.get("source_page_number"):
            raise ValueError("Each source scope requires exact source SHA and original page")
        query = {k: copy.deepcopy(v) for k, v in task.items() if k not in {"scopes", "require_all_scopes"}}
        query.update({k: copy.deepcopy(scope[k]) for k in ("source_sha256", "source_page_number", "asset_key") if k in scope})
        query["task_id"] = task["task_id"] + ":scope:" + str(index)
        queries.append(query)
    local = query_tasks(store, queries)["tasks"]
    candidates, distinct = [], defaultdict(list)
    for scope_index, result in enumerate(local):
        for candidate in result["candidates"]:
            value = copy.deepcopy(candidate)
            value.update(source_sha256=result["source_sha256"], source_page_number=result["source_page_number"],
                         project_key=result["project_key"], scope_index=scope_index,
                         entity_id=task["entity_id"], semantic_role=task["semantic_role"])
            key = canonical(value["value"] if isinstance(value["value"], dict) else norm(value["value"]))
            candidates.append(value)
            distinct[key].append(value)
    missing = [i for i, r in enumerate(local) if r["status"] == "gap"]
    status = "conflict" if len(distinct) > 1 else "gap" if not distinct or (missing and task.get("require_all_scopes", True)) else "observed_candidate"
    result = {"task_id": task["task_id"], "entity_id": task["entity_id"], "semantic_role": task["semantic_role"],
              "project_key": task["project_key"], "source_scope": copy.deepcopy(task["scopes"]),
              "required": bool(task.get("required")), "status": status, "candidates": candidates,
              "distinct_candidate_values": len(distinct), "missing_scope_indices": missing,
              "human_review_status": "unreviewed", "independent_model_or_human_confirmation": False,
              "external_API_calls": 0}
    result["query_spec"] = copy.deepcopy(task)
    if status == "conflict":
        result["conflict_reason"] = "mutually_incompatible_observed_values_for_declared_unique_field"
    elif status == "gap":
        result["gap_reason"] = "required_source_scope_missing_or_value_not_observed"
    else:
        result["value"] = candidates[0]["value"]
        result["evidence_ids"] = sorted({eid for c in candidates for eid in c["evidence_ids"]})
    return result


def attachment_reference(store, task):
    db = _db(store)
    try:
        _, error = _page_nodes(db, task)
        if error:
            return {"status": "gap", "reason": error}
        if task.get("asset_key"):
            rows = db.execute("SELECT payload FROM pages WHERE source_sha=? AND original_page=? AND asset_key=?",
                              (task["source_sha256"], task["source_page_number"], task["asset_key"])).fetchall()
        else:
            rows = db.execute("SELECT payload FROM pages WHERE source_sha=? AND original_page=?",
                              (task["source_sha256"], task["source_page_number"])).fetchall()
        if len(rows) != 1:
            return {"status": "gap", "reason": "multiple_asset_versions_require_explicit_selection"}
        page = json.loads(rows[0][0])
        return {"status": "observed_source_reference", "original_file": page["source_file"],
                "original_page_number": page["original_page"], "execution_page_number": page["execution_page"],
                "canonical_image": page["canonical_image"], "final_bid_page_number": None,
                "meaning": "Original visible page reference, no authenticity certification or stamp reconstruction"}
    finally:
        db.close()


def read_evidence(store, project_key, evidence_ids):
    """Resolve citations with project scope and source-page integrity checks."""
    db = _db(store)
    try:
        binding = db.execute("SELECT hashes FROM projects WHERE project_key=?", (project_key,)).fetchone()
        if binding is None:
            raise ValueError("Project is not explicitly bound")
        allowed, result, verified_pages = set(json.loads(binding[0])), [], set()
        for node_id in evidence_ids:
            row = db.execute("SELECT * FROM nodes WHERE node_id=?", (node_id,)).fetchone()
            if row is None or row["source_sha"] not in allowed:
                raise ValueError("Evidence missing or bound to another project")
            if row["page_key"] not in verified_pages:
                page = db.execute("SELECT asset_key FROM pages WHERE page_key=?", (row["page_key"],)).fetchone()
                _, error = _page_nodes(db, {"project_key": project_key, "source_sha256": row["source_sha"],
                                          "source_page_number": row["original_page"], "asset_key": page[0]})
                if error:
                    raise ValueError(error)
                verified_pages.add(row["page_key"])
            result.append(json.loads(row["payload"]))
        return result
    finally:
        db.close()


def page_graph(store, task):
    """A source page's explicit memberships, grid edges and observed sequences."""
    db = _db(store)
    try:
        nodes, error = _page_nodes(db, task)
        if error:
            return {"status": "gap", "reason": error}
        sample = db.execute("SELECT page_key FROM nodes WHERE node_id=?", (nodes[0]["node_id"],)).fetchone()
        page = json.loads(db.execute("SELECT payload FROM pages WHERE page_key=?", (sample[0],)).fetchone()[0])
        edges = db.execute("SELECT edge_id,payload FROM edges WHERE page_key=? ORDER BY edge_id", (sample[0],)).fetchall()
        if digest([[row["edge_id"], row["payload"]] for row in edges]) != page["edge_payloads_sha256"]:
            raise ValueError("Source relationship payload integrity failed")
        return {"status": "source_graph", "page": page, "nodes": nodes,
                "edges": [json.loads(row["payload"]) for row in edges], "human_review_status": "unreviewed"}
    finally:
        db.close()


def audit_generated_values(store, tasks_result, generated):
    expected = {t["task_id"]: t for t in tasks_result["tasks"]}
    rows = defaultdict(list)
    for item in generated:
        rows[item["task_id"]].append(item)
    findings = []
    db = _db(store)
    try:
        for task_id, task in expected.items():
            if not task.get("query_spec"):
                findings.append({"task_id": task_id, "code": "query_provenance_missing"})
                continue
            fresh = query_tasks(store, [task["query_spec"]])["tasks"][0]
            if any(canonical(task.get(key)) != canonical(fresh.get(key)) for key in ("status", "value", "evidence_ids", "source_sha256", "source_page_number", "source_scope", "semantic_role", "project_key")):
                findings.append({"task_id": task_id, "code": "query_result_differs_from_current_source_evidence"})
                continue
            supplied = rows.get(task_id, [])
            if not supplied:
                if task["required"]:
                    findings.append({"task_id": task_id, "code": "missing_required_value" if task["status"] == "observed_candidate" else "required_evidence_gap"})
                continue
            if len(supplied) != 1:
                findings.append({"task_id": task_id, "code": "duplicate_generated_value"})
                continue
            value = supplied[0]
            if task["status"] != "observed_candidate":
                findings.append({"task_id": task_id, "code": "unresolved_value_written"})
                continue
            if value.get("project_key") != task.get("project_key"):
                findings.append({"task_id": task_id, "code": "wrong_project"})
            scopes = task.get("source_scope") or [{"source_sha256": task["source_sha256"], "source_page_number": task["source_page_number"]}]
            matching_sources = [s for s in scopes if s["source_sha256"] == value.get("source_sha256")]
            if not matching_sources:
                findings.append({"task_id": task_id, "code": "wrong_source"})
            elif not any(s["source_page_number"] == value.get("source_page_number") for s in matching_sources):
                findings.append({"task_id": task_id, "code": "wrong_source_page"})
            if canonical(value.get("value")) != canonical(task["value"]):
                findings.append({"task_id": task_id, "code": "wrong_value"})
            ids = value.get("evidence_ids") or []
            if not ids or not set(ids) <= set(task["evidence_ids"]):
                findings.append({"task_id": task_id, "code": "evidence_not_bound_to_task"})
            if not any(set(c["evidence_ids"]) <= set(ids) for c in task["candidates"]):
                findings.append({"task_id": task_id, "code": "incomplete_value_evidence"})
            for node_id in ids:
                node = db.execute("SELECT source_sha,original_page FROM nodes WHERE node_id=?", (node_id,)).fetchone()
                if node is None:
                    findings.append({"task_id": task_id, "code": "unknown_evidence"})
                elif node[0] != value.get("source_sha256") or node[1] != value.get("source_page_number"):
                    findings.append({"task_id": task_id, "code": "evidence_source_mismatch"})
        findings.extend({"task_id": k, "code": "unexpected_generated_task"} for k in rows if k not in expected)
    finally:
        db.close()
    return {"valid": not findings, "findings": findings, "audit_scope": "Values and source citations compared with observed task evidence, not human content approval", "external_API_calls": 0}


def apply_operation(store, node_id, new_text, reason, expected_text_sha256):
    """A reversible proposed presentation edit; immutable source nodes survive."""
    db = _db(store)
    try:
        source = db.execute("SELECT text FROM nodes WHERE node_id=?", (node_id,)).fetchone()
        if source is None:
            raise ValueError("Unknown source node")
        view = db.execute("SELECT text,head FROM views WHERE node_id=?", (node_id,)).fetchone()
        before, previous = (view["text"], view["head"]) if view else (source["text"], None)
        if hashlib.sha256(before.encode()).hexdigest() != expected_text_sha256:
            raise ValueError("Presentation edit precondition failed")
        payload = {"node_id": node_id, "before_text": before, "after_text": new_text, "reason": reason,
                   "previous_head": previous, "status": "proposed_not_human_approved", "source_text_unchanged": True}
        payload["sequence"] = db.execute("SELECT COUNT(*) FROM operations").fetchone()[0] + 1
        op_id = "op_" + digest(payload)
        db.execute("INSERT INTO operations VALUES(?,?,?,?,?,?,0)", (op_id, node_id, before, new_text, previous, canonical(payload)))
        db.execute("INSERT OR REPLACE INTO views VALUES(?,?,?)", (node_id, new_text, op_id))
        db.commit()
        return {"op_id": op_id, **payload}
    finally:
        db.close()


def rollback_operation(store, op_id):
    db = _db(store)
    try:
        op = db.execute("SELECT * FROM operations WHERE op_id=?", (op_id,)).fetchone()
        if not op or op["reverted"]:
            raise ValueError("Operation missing or already rolled back")
        payload = json.loads(op["payload"])
        if ("op_" + digest(payload) != op_id or payload["node_id"] != op["node_id"]
                or payload["before_text"] != op["before_text"] or payload["after_text"] != op["after_text"]
                or payload["previous_head"] != op["previous_head"]):
            raise ValueError("Operation journal payload changed")
        view = db.execute("SELECT * FROM views WHERE node_id=?", (op["node_id"],)).fetchone()
        if not view or view["head"] != op_id or view["text"] != op["after_text"]:
            raise ValueError("Rollback must follow the current operation head")
        db.execute("UPDATE views SET text=?,head=? WHERE node_id=?", (op["before_text"], op["previous_head"], op["node_id"]))
        db.execute("UPDATE operations SET reverted=1 WHERE op_id=?", (op_id,))
        db.commit()
        return {"rolled_back": True, "node_id": op["node_id"], "restored_text": op["before_text"], "source_text_unchanged": True}
    finally:
        db.close()
