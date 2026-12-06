"""Integrated handoff: final text, observed table lineage and original-page provenance.

Core/raw execution page numbers are retained. Original PDF source pages are
exposed separately by the portable integrated reader and a hash-bound sidecar.
"""
from __future__ import annotations

import argparse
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
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _ref(path):
    return {"path": str(Path(path).resolve()), "sha256": _sha(path)}


def _resolved(value, base):
    path = Path(value)
    return path.resolve() if path.is_absolute() else (Path(base) / path).resolve()


def _source_map(manifest_path, contract_path, source_extraction_path=None, verify_pixels=True):
    """Freeze exact original-file/page -> extracted execution-page identity."""
    manifest_path, contract_path = Path(manifest_path).resolve(), Path(contract_path).resolve()
    manifest, contract = _load(manifest_path), _load(contract_path)
    inventory_path = manifest_path.parent / "inventory.json"
    inventory = _load(inventory_path)
    files = {f["file_id"]: f for f in inventory["files"]}
    contract_pages = {pid: (s, int(q)) for s in contract["segments"] for q, pid in s["page_map"].items()}
    if set(contract_pages) != {r["page_id"] for r in manifest} or len(contract_pages) != len(manifest):
        raise ValueError("Manifest/contract source-page coverage mismatch")
    extraction = _load(source_extraction_path) if source_extraction_path else None
    if any("original_page_number" in row for row in manifest) and extraction is None:
        raise ValueError("Extracted local pages require the original source-extraction evidence")
    extracted_rows = {p["page_id"]: p for p in extraction["pages"]} if extraction else {}
    if extraction and (extraction["manifest_sha256"] != _sha(manifest_path)
                       or set(extracted_rows) != set(contract_pages)):
        raise ValueError("Source-extraction evidence is not bound to this complete manifest")
    hashes, entries = {}, []
    def known_sha(path):
        path = Path(path).resolve()
        if path not in hashes:
            hashes[path] = _sha(path)
        return hashes[path]
    for row in manifest:
        pid = row["page_id"]
        sg, q = contract_pages[pid]
        if row["file_id"] != sg["tag"] or int(row["page_number"]) != q:
            raise ValueError("Internal execution page differs from the contract")
        source = _resolved(row["source_path"], manifest_path.parent)
        pdf = _resolved(row.get("pdf_path") or sg["pdf"], manifest_path.parent)
        source_sha, pdf_sha = known_sha(source), known_sha(pdf)
        if source_sha != files[row["file_id"]]["sha256"]:
            raise ValueError("Original source file does not match its inventory")
        if row.get("source_sha256") and row["source_sha256"] != source_sha:
            raise ValueError("Original source SHA differs from manifest")
        original = int(row.get("original_page_number", q))
        if original < 1:
            raise ValueError("Invalid original page number")
        basis = "original_pdf_page" if source.suffix.lower() == ".pdf" else "office_converted_pdf_page" if source.suffix.lower() in {".doc", ".docx"} else "original_image_single_page"
        proof = None
        if extraction:
            er = extracted_rows[pid]
            if (_resolved(er["source_path"], manifest_path.parent) != source
                    or er["source_sha256"] != source_sha
                    or int(er["source_page_number"]) != original
                    or _resolved(er["derived_pdf"], manifest_path.parent) != pdf
                    or er["derived_pdf_sha256"] != pdf_sha
                    or int(er["derived_page_number"]) != q
                    or er["source_selection_id"] != row["source_selection_id"]
                    or er.get("same_200dpi_pixels") is not True
                    or er.get("same_page_rect") is not True):
                raise ValueError("Source extraction page identity is inconsistent")
            if verify_pixels:
                import pymupdf
                with pymupdf.open(source) as original_pdf, pymupdf.open(pdf) as execution_pdf:
                    if original > len(original_pdf) or q > len(execution_pdf):
                        raise ValueError("Source extraction page outside PDF")
                    a, b = original_pdf[original - 1], execution_pdf[q - 1]
                    if (tuple(a.rect) != tuple(b.rect) or a.rotation != b.rotation
                            or a.get_pixmap(dpi=200, alpha=False).samples != b.get_pixmap(dpi=200, alpha=False).samples):
                        raise ValueError("Original/extracted page pixels or geometry differ")
            proof = copy.deepcopy(er)
        entry = {"page_id": pid, "file_id": row["file_id"],
                 "original_file": {"path": str(source), "sha256": source_sha},
                 "original_page_number": original, "original_page_number_basis": basis,
                 "execution_page_number": q,
                 "render_pdf": {"path": str(pdf), "sha256": pdf_sha},
                 "render_pdf_page_number": q,
                 "is_extracted_subset": "original_page_number" in row,
                 "source_selection_id": row.get("source_selection_id"),
                 "source_extraction_page_evidence": proof,
                 "source_pixels_verified": True if extraction and verify_pixels else None,
                 "office_pagination_notice": "Source page refers to the recorded conversion PDF, not immutable Word pagination" if basis == "office_converted_pdf_page" else None}
        entries.append(entry)
    return {"schema": "original-source-page-map:1.0.0", "manifest": _ref(manifest_path),
            "contract": _ref(contract_path), "inventory": _ref(inventory_path),
            "source_extraction": _ref(source_extraction_path) if source_extraction_path else None,
            "package_identity_semantics": inventory["summary"].get("zip_sha256_field_semantics", "Original archive SHA-256"),
            "pages": entries, "network_calls": 0}


def iter_integrated_pages(index_path, expected_project_key=None, verify_hashes=True):
    """Portable consumer: separate original material pages from execution pages."""
    path = Path(index_path).resolve()
    if path.name == "index.json":
        path = path.parent / "integrated_index.json"
    integrated, root = _load(path), path.parent
    base_path, source_map_path = root / integrated["base_handoff"]["path"], root / integrated["source_page_map"]["path"]
    if verify_hashes and (_sha(base_path) != integrated["base_handoff"]["sha256"]
                          or _sha(source_map_path) != integrated["source_page_map"]["sha256"]):
        raise ValueError("Integrated handoff/source-page-map SHA mismatch")
    mapping = _load(source_map_path)
    entries = {r["page_id"]: r for r in mapping["pages"]}
    if len(entries) != len(mapping["pages"]):
        raise ValueError("Duplicate original source-page mapping")
    reader_path = root / integrated["table_reader"]["path"]
    if verify_hashes and _sha(reader_path) != integrated["table_reader"]["sha256"]:
        raise ValueError("Integrated table-reader code SHA mismatch")
    spec = importlib.util.spec_from_file_location("_verified_table_lineage_reader", reader_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    seen = set()
    for record in module.iter_handoff_pages(base_path, expected_project_key, verify_hashes):
        pid = record["page_id"]
        if pid not in entries or pid in seen:
            raise ValueError("Missing/duplicate source-page mapping")
        seen.add(pid)
        source = entries[pid]
        if source["is_extracted_subset"]:
            evidence = source.get("source_extraction_page_evidence") or {}
            if (evidence.get("source_path") != source["original_file"]["path"]
                    or evidence.get("source_sha256") != source["original_file"]["sha256"]
                    or evidence.get("source_page_number") != source["original_page_number"]
                    or evidence.get("derived_pdf") != source["render_pdf"]["path"]
                    or evidence.get("derived_pdf_sha256") != source["render_pdf"]["sha256"]
                    or evidence.get("derived_page_number") != source["execution_page_number"]
                    or source.get("source_pixels_verified") is not True):
                raise ValueError("Original source-page identity differs from extraction evidence")
        elif source["original_page_number"] != source["execution_page_number"]:
            raise ValueError("A changed original page number lacks extraction evidence")
        if record["source_file_id"] != source["file_id"] or record["source_page"]["source_page_number"] != source["execution_page_number"]:
            raise ValueError("Source-page map is bound to a different execution page")
        core = _load(record["page_json_absolute_path"])
        if (core["handoff"]["source"]["original_file"] != source["original_file"]
                or core["handoff"]["source_page"]["render_pdf"] != source["render_pdf"]
                or core["pages"][0]["page_number"] != source["execution_page_number"]):
            raise ValueError("Original source/execution identity differs from the verified page")
        record["execution_source_page"] = copy.deepcopy(record["source_page"])
        record["source_page"] = {**copy.deepcopy(record["source_page"]),
            "source_page_number": source["original_page_number"],
            "source_page_number_basis": source["original_page_number_basis"],
            "execution_page_number": source["execution_page_number"],
            "render_pdf_page_number": source["render_pdf_page_number"],
            "is_extracted_subset": source["is_extracted_subset"]}
        record["original_source"] = {"file": copy.deepcopy(source["original_file"]),
                                     "page_number": source["original_page_number"],
                                     "page_number_basis": source["original_page_number_basis"]}
        record["source_extraction"] = copy.deepcopy(source)
        yield record
    if seen != set(entries) or len(seen) != integrated["page_count"]:
        raise ValueError("Integrated source-page map has missing/additional pages")


def _export_input_view(manifest_path, contract_path, output):
    """Normalize source-type metadata in a derived view, preserving frozen inputs."""
    from ocr_suite.core import engine as E
    manifest_path = Path(manifest_path).resolve()
    rows = _load(manifest_path)
    if all(row["source_type"] == Path(row["source_path"]).suffix.lower() for row in rows):
        return manifest_path, Path(contract_path).resolve()
    view = output / "export_input_view";view.mkdir(exist_ok=True)
    rows = copy.deepcopy(rows)
    for row in rows:
        for key in ("source_path", "pdf_path", "raster_path"):
            if row.get(key):
                row[key] = str(_resolved(row[key], manifest_path.parent))
        row["source_type"] = Path(row["source_path"]).suffix.lower()
    manifest_view = view / "page_manifest.json"
    _write(manifest_view, rows)
    _write(view / "inventory.json", _load(manifest_path.parent / "inventory.json"))
    contract = E.contract(contract_path)
    contract.pop("_path", None)
    contract["manifest_path"], contract["manifest_sha256"] = str(manifest_view), _sha(manifest_view)
    _write(view / "pipeline_contract.json", contract)
    _write(view / "view_provenance.json", {"original_manifest": _ref(manifest_path), "original_contract": _ref(contract_path),
        "changes": "source_type canonical suffix metadata and absolute paths only; page numbers/content/source files unchanged", "network_calls": 0})
    return manifest_view, view / "pipeline_contract.json"


def export_handoff(prediction_path, manifest_path, contract_path, output_dir, intermediate_root,
                   *, source_root, trace_root=None, source_extraction_path=None, project_binding=None):
    from ocr_suite.export.base import export_handoff as base_export
    from ocr_suite.export.trace import build_trace
    from ocr_suite.export.lineage import apply
    output = Path(output_dir).resolve();output.mkdir(parents=True, exist_ok=True)
    before = {str(Path(p).resolve()): _sha(p) for p in [prediction_path, manifest_path, contract_path]}
    source_map = _source_map(manifest_path, contract_path, source_extraction_path, verify_pixels=True)
    manifest_view, contract_view = _export_input_view(manifest_path, contract_path, output)
    base_report = base_export(prediction_path, manifest_view, contract_view, output,
                              intermediate_root=intermediate_root, project_binding=project_binding)
    trace_root = Path(trace_root).resolve() if trace_root else output.parent / (output.name + "_trace_" + _sha(contract_path)[:8] + "_" + _sha(prediction_path)[:8])
    if not (trace_root / "index.json").exists():
        build_trace(prediction_path, contract_path, intermediate_root, trace_root, source_root)
    else:
        trace_index, trace_config = _load(trace_root / "index.json"), _load(trace_root / "config.json")
        if (trace_index["contract"]["sha256"] != _sha(contract_path)
                or Path(trace_config["intermediate_root"]).resolve() != Path(intermediate_root).resolve()):
            raise ValueError("Table trace is bound to a different execution contract or intermediate root")
    lineage_report = apply(prediction_path, contract_path, intermediate_root, output, trace_root=trace_root)
    _write(output / "source_page_map.json", source_map)
    portable = ('"""Portable integrated reader: preserves original and execution page identities. No OCR/network."""\n'
                'from __future__ import annotations\nimport copy\nimport hashlib\nimport importlib.util\nimport json\nfrom pathlib import Path\n\n')
    portable += "\n\n".join(inspect.getsource(fn) for fn in (_load, _sha, iter_integrated_pages))
    (output / "integrated_reader.py").write_text(portable, encoding="utf-8")
    integrated = {"contract_version": "integrated-handoff:1.0.0", "page_count": len(source_map["pages"]),
                  "base_handoff": {"path": "index.json", "sha256": _sha(output / "index.json")},
                  "source_page_map": {"path": "source_page_map.json", "sha256": _sha(output / "source_page_map.json")},
                  "table_reader": {"path": "table_lineage_reader.py", "sha256": _sha(output / "table_lineage_reader.py")},
                  "reader": {"path": "integrated_reader.py", "sha256": _sha(output / "integrated_reader.py")},
                  "table_mapping_classes": lineage_report["mapping_classes"],
                  "source_extraction_evidence_bound": source_extraction_path is not None,
                  "human_review_status": "unreviewed", "project_binding_status": "see_base_handoff"}
    _write(output / "integrated_index.json", integrated)
    records = list(iter_integrated_pages(output / "integrated_index.json"))
    prediction = _load(prediction_path)["pages"]
    if set(prediction) != {r["page_id"] for r in records} or any(r["final_text"] != prediction[r["page_id"]]["text"] or r["seal_text"] != prediction[r["page_id"]].get("seal", "") for r in records):
        raise ValueError("Integrated reader changed final text/seal/page coverage")
    if before != {p: _sha(p) for p in before}:
        raise ValueError("Frozen input changed during integrated export")
    report = {"valid": True, "page_count": len(records), "final_text_and_seal_exact_prediction": True,
              "base_validation_passed": base_report["valid"], "lineage_validation_passed": lineage_report["valid"],
              "mapping_classes": lineage_report["mapping_classes"], "source_page_map_bound": True,
              "original_and_execution_page_numbers_separate": True,
              "extracted_subset_pages": sum(r["source_extraction"]["is_extracted_subset"] for r in records),
              "source_extraction_pixel_checks": sum(r["source_extraction"]["source_pixels_verified"] is True for r in records),
              "core_and_raw_page_numbers_unchanged": True, "input_hashes_unchanged": True,
              "network_calls": 0, "new_OCR_cost_cny": 0,
              "index": _ref(output / "integrated_index.json")}
    _write(output / "integrated_validation.json", report)
    with (output / "README.txt").open("a", encoding="utf-8") as f:
        f.write("\n整合读取入口：from integrated_reader import iter_integrated_pages；传入integrated_index.json。\n"
                "该读取器返回原文件SHA及真实来源页码source_page/original_source，并另保留execution_source_page；核心及原始证据的页码仍是执行PDF局部页，不能将其直接用于原材料引用。\n"
                "table_lineage来源ID、derived_tables规则派生文字覆盖层及unresolved_table_mappings分别返回；原样严格匹配与规则派生不混计。所有项仍待人工/业务核准。\n"
                "source_page_map.json与integrated_index.json绑定；目录材料的package_sha256只是清单身份，应查看source_page_map.package_identity_semantics。\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("prediction", "manifest", "contract", "output", "intermediate-root", "source-root"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--trace-root")
    parser.add_argument("--source-extraction")
    a = parser.parse_args()
    print(json.dumps(export_handoff(a.prediction, a.manifest, a.contract, a.output, a.intermediate_root,
                                    source_root=a.source_root, trace_root=a.trace_root,
                                    source_extraction_path=a.source_extraction), ensure_ascii=False))


if __name__ == "__main__":
    main()
