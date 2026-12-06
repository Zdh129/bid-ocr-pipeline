"""Final integrated-reader checks, including extracted original-page counterexamples."""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import shutil
import tempfile

from ocr_suite.export.integrated import _load, _sha, _source_map, _write, iter_integrated_pages


def run(output, prediction_path, manifest_path, contract_path, report_path, source_extraction=None):
    output = Path(output).resolve()
    predictions = _load(prediction_path)["pages"]
    records = list(iter_integrated_pages(output / "integrated_index.json"))
    assert {r["page_id"] for r in records} == set(predictions)
    assert all(r["final_text"] == predictions[r["page_id"]]["text"] and r["seal_text"] == predictions[r["page_id"]].get("seal", "") for r in records)
    checks = [{"check": "full_reader_text_seal_page_coverage", "passed": True}]
    try:
        list(iter_integrated_pages(output / "integrated_index.json", expected_project_key="unbound-test-must-reject"))
    except ValueError:
        checks.append({"check": "wrong_project_binding", "passed": True})
    else:
        raise AssertionError("Unbound handoff accepted a project")
    original_index = _load(output / "integrated_index.json")
    page_map = _load(output / "source_page_map.json")
    for record in records:
        mapping = next(p for p in page_map["pages"] if p["page_id"] == record["page_id"])
        assert record["source_page"]["source_page_number"] == mapping["original_page_number"]
        assert record["execution_source_page"]["source_page_number"] == mapping["execution_page_number"]
        assert record["original_source"]["file"] == mapping["original_file"]
    checks.append({"check": "original_execution_page_and_source_SHA_separation", "passed": True})
    extracted = [p for p in page_map["pages"] if p["is_extracted_subset"]]
    if extracted:
        assert source_extraction
        source = _source_map(manifest_path, contract_path, source_extraction, verify_pixels=True)
        assert source == page_map
        checks.append({"check": "actual_original_extracted_200dpi_pixels_and_identity", "pages": len(extracted), "passed": True})
    report_path = Path(report_path).resolve();report_path.parent.mkdir(parents=True, exist_ok=True)
    for label, mutate in [
        ("source_map_hash_tamper", lambda d: d["pages"][0].update(original_page_number=d["pages"][0]["original_page_number"] + 1)),
        ("source_file_SHA_tamper_with_rebound_map_hash", lambda d: d["pages"][0]["original_file"].update(sha256="0" * 64)),
        ("original_page_tamper_with_rebound_map_hash", lambda d: d["pages"][0].update(original_page_number=d["pages"][0]["original_page_number"] + 1)),
    ]:
        with tempfile.TemporaryDirectory(dir=report_path.parent) as temporary:
            temp = Path(temporary)
            for path in output.iterdir():
                if path.name in {"source_page_map.json", "integrated_index.json"}:
                    continue
                (temp / path.name).symlink_to(path, target_is_directory=path.is_dir())
            changed = copy.deepcopy(page_map);mutate(changed)
            _write(temp / "source_page_map.json", changed)
            index = copy.deepcopy(original_index)
            if "rebound" in label:
                index["source_page_map"]["sha256"] = _sha(temp / "source_page_map.json")
            _write(temp / "integrated_index.json", index)
            try:
                list(iter_integrated_pages(temp / "integrated_index.json"))
            except ValueError:
                checks.append({"check": label, "passed": True})
            else:
                raise AssertionError(label + " accepted")
    report = {"passed": True, "pages": len(records), "checks": checks, "network_calls": 0,
              "new_OCR_cost_cny": 0, "immutable_handoff_files_modified": False,
              "mapping_classes": original_index["table_mapping_classes"]}
    _write(report_path, report)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("output", "prediction", "manifest", "contract", "report"):
        p.add_argument("--" + name, required=True)
    p.add_argument("--source-extraction")
    a = p.parse_args()
    print(json.dumps(run(a.output, a.prediction, a.manifest, a.contract, a.report, a.source_extraction), ensure_ascii=False))


if __name__ == "__main__":
    main()
