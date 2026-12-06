"""Package the consolidated code and all167 portable recognition pages."""
from __future__ import annotations
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import zipfile

from ocr_suite.core import engine as E
from ocr_suite.core.scheduler import source_audit

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "test_run/consolidation_20261125"
RUN = BASE / "runs"
OUT = ROOT / "outputs/ocr_consolidated_20261125"


def allowed(path):
    return path.is_file() and not any(p in {".git", "__pycache__", "node_modules"} for p in path.parts) and path.name != ".env" and path.suffix not in {".pyc", ".pem", ".key"}


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    reports = {
        "suite": E.read_json(RUN / "suite_report.json"),
        "acceptance": E.read_json(BASE / "acceptance/summary.json"),
        "standalone": E.read_json(BASE / "standalone/report.json"),
        "integration": E.read_json(BASE / "integration/checks_report.json"),
        "export": E.read_json(BASE / "export/new_export_acceptance.json"),
        "generation_schema": E.read_json(BASE / "export/generation_schema_validation.json"),
    }
    source = source_audit(ROOT / "repo_fixed")
    assert reports["suite"]["status"] == reports["acceptance"]["status"] == reports["standalone"]["status"] == reports["integration"]["status"] == "passed"
    package = ROOT / "ocr_suite"
    expected_code = E.read_json(RUN / "suite_index.json")["code_sha256"]
    assert all(E.sha(package / p) == sha for p, sha in expected_code.items())
    old_ledger = E.read_json(BASE / "acceptance/input_freeze.json")
    summary = {"name": "多轮整合识别套件1.0", "date": "2026-11-25", "status": "passed",
               "default_entry": "python -m ocr_suite run --config configs/ocr_suite_167.json --output <fresh_output>",
               "pages": 167, "source_files": 48, "new_API_calls": 0,
               "API_cold_list_price_CNY": 34.15, "local_compute_and_human_cost_CNY": None,
               "full_outputs_equal_accepted_R3": True, "human_gold_pages": 0, "new_blind_test": False,
               "original_rule_source_manifest": source,
               "execution_scope": E.read_json(BASE / "acceptance/reproducibility_scope.json"),
               "quality_and_cost": reports["acceptance"],
               "known_issues": ["EPSILON/BPSILON existing model typo", "N08 two source model values conflict"],
               "uncompleted_business_acceptance": ["explicit source-hash business project binding", "human critical-field approval", "final generated DOCX/PDF and V8 acceptance"],
               "external_data_dependencies": "Prepared source materials, requests/receipts and explicit optional local model/runtime. Arbitrary ZIP online collection is not a verified capability."}
    E.write_json(BASE / "delivery/summary.json", summary)
    selected = set()
    suffixes = {".py", ".json", ".md", ".txt", ".toml", ".yaml", ".yml"}
    for folder in ("ocr_suite", "configs", "repo_fixed", "tests/consolidation"):
        selected.update(p for p in (ROOT / folder).rglob("*") if allowed(p) and p.suffix in suffixes)
    for path in (ROOT / "pyproject.toml", ROOT / "tests/__init__.py", ROOT / "test_run/score.py"):
        if allowed(path): selected.add(path)
    for folder in ("acceptance", "rules", "export", "integration", "standalone"):
        selected.update(p for p in (BASE / folder).rglob("*") if allowed(p) and p.suffix in {".json", ".md", ".log"})
    selected.add(BASE / "delivery/summary.json")
    selected.update(p for p in RUN.glob("*.json") if allowed(p))
    for name in ("original", "external", "holdout"):
        selected.update(RUN / name / p for p in ("run_report.json", "request_schedule.json", "worker_config.json", "prediction.json", "execution_contract.json"))
    selected = sorted(p for p in selected if allowed(p))
    manifest = {str(p.relative_to(ROOT)): E.sha(p) for p in selected}
    manifest_path = BASE / "delivery/code_input_manifest.json"
    E.write_json(manifest_path, {"files": manifest, "original_rule_files_verified": source["verified_files"], "model_weights_included": False, "credential_files_included": False})
    code_zip = OUT / "多轮整合_代码与验收_20261125.zip"
    with zipfile.ZipFile(code_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for p in selected + [manifest_path]:
            archive.write(p, str(p.relative_to(ROOT)))
    with zipfile.ZipFile(code_zip) as archive:
        assert archive.testzip() is None
        assert all(hashlib.sha256(archive.read(p)).hexdigest() == sha for p, sha in manifest.items())
        assert not any(p.startswith(("v2_candidate/", "v2_integrated/", "v2_next/", "experiments/")) for p in archive.namelist())
    data_files = set(p for p in RUN.glob("*") if allowed(p) and p.suffix in {".json", ".jsonl", ".py"})
    for name in ("original", "external", "holdout"):
        data_files.update(p for p in (RUN / name / "handoff").rglob("*") if allowed(p))
    data_files.update(p for p in (RUN / "evidence_store").glob("*") if allowed(p))
    data_zip = OUT / "多轮整合_167页完整交接包_20261125.zip"
    with zipfile.ZipFile(data_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for p in sorted(data_files):
            archive.write(p, str(p.relative_to(RUN)))
        archive.writestr("PORTABILITY.txt", "统一入口: from suite_reader import iter_pages; iter_pages('suite_index.json')。167页文字、结构、规范化原图及便携读取器随包提供。原PDF、原始API回执绝对路径保留为追溯引用，跨机器全量原证据复核需另同步源文件/缓存。模型参照回归，人工金标0；业务项目未绑定、所有输出待核准，最终标书/证明页码未生成。\n")
    with tempfile.TemporaryDirectory(prefix="ocr_suite167_portable_") as temp:
        temp = Path(temp)
        with zipfile.ZipFile(data_zip) as archive:
            assert archive.testzip() is None
            archive.extractall(temp)
        spec = importlib.util.spec_from_file_location("_portable_whole_suite", temp / "suite_reader.py")
        module = importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        records = list(module.iter_pages(temp / "suite_index.json"))
        predictions = {}
        for cohort in ("original", "external", "holdout"):
            predictions.update(E.read_json(RUN / cohort / "prediction.json")["pages"])
        assert len(records) == len(predictions) == 167
        assert all(r["final_text"] == predictions[r["page_id"]]["text"] and r["seal_text"] == predictions[r["page_id"]].get("seal", "") for r in records)
        assert len({r["source_sha256"] for r in records}) == 48
    artifacts = {"status": "passed", "portable_extracted_readback_pages": 167,
                 "portable_final_text_and_seal_exact": True, "code_archive_manifest_verified": True,
                 "old_adapter_or_experiment_code_in_archive": False,
                 "artifacts": [{"path": str(p), "sha256": E.sha(p), "bytes": p.stat().st_size} for p in (code_zip, data_zip)]}
    E.write_json(BASE / "delivery/artifacts.json", artifacts)
    print(json.dumps(artifacts, ensure_ascii=False))


if __name__ == "__main__":
    run()
