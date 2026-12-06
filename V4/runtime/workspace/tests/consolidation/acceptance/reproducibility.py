"""Review whole-suite resume and isolated no-resume public CLI evidence."""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "test_run/consolidation_20261125/acceptance"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run():
    suite_path = ROOT / "test_run/consolidation_20261125/runs/suite_report.json"
    standalone = ROOT / "test_run/consolidation_20261125/standalone"
    report = load(standalone / "report.json")
    suite = load(suite_path)
    assert suite["status"] == "passed" and suite["page_count"] == 167
    assert all(row["recognition"] == "verified_resume" for row in suite["recognition_stages"])
    assert report["status"] == "passed" and report["public_cli_recognition_executed_not_resumed"]
    assert report["pages"] == 12 and report["local_OCR_executed_pages"] == 12
    assert report["historical_imports_explicitly_denied"] and not report["historical_code_directories_present"]
    assert report["ledger_unchanged"] and report["cold_API_list_price_CNY"] == 2.45
    actual = load(standalone / "prediction.json")["pages"]
    accepted = load(ROOT / "test_run/v2_round3/integrated_holdout/prediction.json")["pages"]
    assert actual == accepted and len(actual) == 12
    frozen = load(OUT / "input_freeze.json")
    for path, expected in frozen["files"].items():
        assert sha(path) == expected, path
    paths = [suite_path, standalone / "report.json", standalone / "suite_report.json", standalone / "prediction.json",
             ROOT / "tests/consolidation/test_standalone.py"]
    result = {"status": "passed", "frozen_utc": datetime.now(timezone.utc).isoformat(),
              "evidence_files_sha256": {str(p): sha(p) for p in paths},
              "entire167_recognition": "Actual new stable-module pipeline runs independently validated by quality_v2 and cost_v1; later whole-suite public CLI reused those results after input/code/prediction hash validation",
              "whole_suite_public_CLI": "New trace/export/local review/evidence assembly completed for167 pages; recognition entries accurately reported verified_resume",
              "isolated_public_CLI": {"pages": 12, "full_recognition_executed_not_resumed": True, "source_code_copy": "ocr_suite + frozen repo runtime rules", "historical_imports_denied": True,
                                      "all12_page_objects_exact_R3": True, "local_OCR_executed_pages": 12,
                                      "cold_API_list_price_CNY": 2.45, "new_network_OCR_calls": 0},
              "remaining_explicit_dependencies": ["frozen original runtime rule files", "prepared original materials and request/response receipts", "explicit local runtime and frozen public models"],
              "limitations": ["The isolated non-resume public CLI test covers12 pages, not all167 in that isolated invocation", "Existing receipt replay does not verify live online collection or vendor billing", "No arbitrary unprepared ZIP end-to-end input guarantee", "No additional blind reference or human gold was produced", "Temporary isolated export paths were removed after validation, so those standalone diagnostics are test evidence rather than a portable delivery package"],
              "all_prior_frozen_inputs_and_ledger_unchanged": True}
    with (OUT / "reproducibility_scope.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps({"status": result["status"], "isolated_pages": 12, "new_network_OCR_calls":0}, ensure_ascii=False))


if __name__ == "__main__":
    run()
