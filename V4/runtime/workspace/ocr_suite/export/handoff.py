"""Round3 source-preserving handoff and reversible quality-view extension."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import inspect
import json
from pathlib import Path


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def iter_round3_pages(index_path, expected_project_key=None, verify_hashes=True):
    """Read exact final text plus separately labelled source/quality views."""
    path = Path(index_path).resolve()
    meta, root = _load(path), path.parent
    refs = [meta[k] for k in ("integrated_index", "integrated_reader", "quality_views")]
    if verify_hashes and any(_sha(root / ref["path"]) != ref["sha256"] for ref in refs):
        raise ValueError("Round3 handoff extension or reader SHA mismatch")
    code = root / meta["integrated_reader"]["path"]
    spec = importlib.util.spec_from_file_location("_round3_verified_reader_" + _sha(code)[:12], code)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    views = _load(root / meta["quality_views"]["path"])["pages"]
    seen = set()
    for record in module.iter_integrated_pages(root / meta["integrated_index"]["path"], expected_project_key, verify_hashes):
        pid = record["page_id"]
        if pid in seen or pid not in views:
            raise ValueError("Duplicate/missing Round3 quality view")
        view = views[pid]
        if view["source_sha256"] != record["source_sha256"] or view["display_text"] != record["final_text"]:
            raise ValueError("Quality view changes source identity or final output")
        record["quality_views"] = copy.deepcopy(view)
        record["original_page_attachment"] = {
            "original_file": copy.deepcopy(record["original_source"]["file"]),
            "original_page_number": record["source_page"]["source_page_number"],
            "execution_page_number": record["execution_source_page"]["source_page_number"],
            "canonical_image": copy.deepcopy(record["canonical_image"]),
            "final_bid_page_number": None, "proof_page_number": None,
            "human_review_status": "unreviewed",
        }
        seen.add(pid)
        yield record
    if seen != set(views):
        raise ValueError("Round3 quality extension has unexpected pages")


def extend_handoff(output_dir, intermediate_root, auxiliary_by_page=None):
    """Attach logged edits without rewriting core schema, source text or tables."""
    from ocr_suite.export.integrated import iter_integrated_pages
    root = Path(output_dir).resolve()
    records = list(iter_integrated_pages(root / "integrated_index.json"))
    pages = {r["page_id"]: {
        "source_sha256": r["source_sha256"], "display_text": r["final_text"],
        "complete_text": r["final_text"], "complete_text_scope": "final_text_only_no_extra_complete_view",
        "operations": [], "human_review_status": "unreviewed",
        "provenance": {"kind": "logged_source_preserving_quality_views", "API_calls": 0},
    } for r in records}
    for file in sorted(Path(intermediate_root).glob("*/quality/quality_operations.json")):
        audit = _load(file)
        for operation in audit["certificate_operations"]:
            pid = operation["page_id"]
            if pid not in pages:
                raise ValueError("Quality edit belongs to an unknown page")
            full = operation["full_input"]
            pages[pid]["complete_text"] = "\n".join(s.get("text") or "" for s in full["sections"])
            pages[pid]["complete_text_scope"] = "input_to_certificate_cleanup_not_raw_OCR_or_human_transcript"
            pages[pid]["operations"].append(copy.deepcopy(operation))
        for operation in audit["table_operations"]:
            for pid in operation["changed_page_ids"]:
                if pid not in pages:
                    raise ValueError("Table edit belongs to an unknown page")
                pages[pid]["operations"].append(copy.deepcopy(operation))
    for pid, auxiliary in (auxiliary_by_page or {}).items():
        if pid not in pages or auxiliary["source_sha256"] != pages[pid]["source_sha256"]:
            raise ValueError("Auxiliary review belongs to another source")
        pages[pid]["auxiliary_review"] = copy.deepcopy(auxiliary)
    _write(root / "quality_views.json", {"schema": "round3-quality-views:1.0.0", "pages": pages})
    portable = ('"""Portable Round3 reader; no OCR/network calls."""\n'
                'from __future__ import annotations\nimport copy\nimport hashlib\nimport importlib.util\nimport json\nfrom pathlib import Path\n\n')
    portable += "\n\n".join(inspect.getsource(fn) for fn in (_load, _sha, iter_round3_pages))
    (root / "round3_reader.py").write_text(portable, encoding="utf-8")
    ref = lambda name: {"path": name, "sha256": _sha(root / name)}
    meta = {"contract_version": "round3-handoff:1.0.0", "page_count": len(pages),
            "integrated_index": ref("integrated_index.json"), "integrated_reader": ref("integrated_reader.py"),
            "quality_views": ref("quality_views.json"), "reader": ref("round3_reader.py"),
            "human_review_status": "unreviewed", "final_bid_pagination_status": "not_generated"}
    _write(root / "round3_index.json", meta)
    checked = list(iter_round3_pages(root / "round3_index.json"))
    report = {"valid": len(checked) == len(records), "pages": len(checked),
              "quality_changed_pages": sorted(p for p, v in pages.items() if v["operations"]),
              "final_text_seal_source_and_core_preserved": True, "network_calls": 0}
    _write(root / "round3_validation.json", report)
    return report


def export_handoff(prediction_path, manifest_path, contract_path, output_dir, intermediate_root,
                   *, source_root, source_extraction_path=None, project_binding=None, quality_mode="both"):
    from ocr_suite.export.trace import build_trace
    from ocr_suite.export.integrated import export_handoff as export_base
    out = Path(output_dir).resolve()
    trace = out.parent / (out.name + "_quality_trace")
    build_trace(prediction_path, contract_path, intermediate_root, trace, source_root, quality_mode)
    report = export_base(prediction_path, manifest_path, contract_path, out, intermediate_root,
                         source_root=source_root, source_extraction_path=source_extraction_path,
                         project_binding=project_binding, trace_root=trace)
    return {"base": report, "round3": extend_handoff(out, intermediate_root)}
