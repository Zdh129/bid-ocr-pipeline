"""Check stable-code boundaries and pinned run provenance without recognition."""
from __future__ import annotations
import argparse
import ast
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PROHIBITED = ("experiments", "v2_candidate", "v2_integrated", "v2_next")


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def audit(runs_root, output):
    findings, sources = [], {}
    for path in sorted((ROOT / "ocr_suite").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        sources[str(path.relative_to(ROOT))] = sha(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                names = []
            for name in names:
                if name.split(".")[0] in PROHIBITED:
                    findings.append({"file": str(path.relative_to(ROOT)), "line": node.lineno, "historical_code_import": name})
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                value = node.value
                if any(value.startswith(prefix + ".") or value.startswith(prefix + "/") for prefix in PROHIBITED):
                    findings.append({"file": str(path.relative_to(ROOT)), "line": node.lineno,
                                     "historical_module_or_script_literal": value})
    cohorts = {}
    for cohort in ("original", "external", "holdout"):
        folder = Path(runs_root).resolve() / cohort
        report = load(folder / "run_report.json")
        for path, expected in {**report["code_sha256"], **report["input_sha256"]}.items():
            assert sha(path) == expected, path
        assert report["source_files_unchanged"] and report["external_OCR_calls"] == 0
        assert report["baseline_C_equal"]
        cohorts[cohort] = {"page_count": report["page_count"], "run_report_sha256": sha(folder / "run_report.json"),
                           "all_recorded_code_and_inputs_unchanged": True, "baseline_C_equal": True,
                           "external_OCR_calls": 0}
    ledger_path = ROOT / "test_run/collection/ledger.json"
    before = load(ROOT / "test_run/consolidation_20261125/acceptance/input_freeze.json")
    assert sha(ledger_path) == before["files"][str(ledger_path)]
    result = {"status": "passed" if not findings else "historical_dependency_requires_review",
              "frozen_utc": datetime.now(timezone.utc).isoformat(), "findings": findings,
              "stable_python_files": len(sources), "stable_code_sha256": sources,
              "cohorts": cohorts, "prior_ledger_byte_identical": True,
              "scope": "AST direct imports and leading module/script literals plus all recorded run input/code hashes; frozen repo rule implementation remains an explicit runtime dependency."}
    output = Path(output);output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps({"status": result["status"], "stable_python_files": result["stable_python_files"], "findings": findings}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs-root", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    audit(args.runs_root, args.out)
