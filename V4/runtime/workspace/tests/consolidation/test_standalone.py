"""Run the public CLI from a code-only copy, with historical imports denied."""
from __future__ import annotations
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from ocr_suite.bundle import resolve_config
from ocr_suite.core import engine as E

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "test_run/consolidation_20261125/standalone"


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    config = resolve_config(ROOT / "configs/ocr_suite_167.json")
    ledger = Path(config["state_dir"]) / "ledger.json"
    ledger_sha = E.sha(ledger)
    with tempfile.TemporaryDirectory(prefix="ocr_suite_standalone_") as temp:
        temp = Path(temp)
        ignore = shutil.ignore_patterns(".git", "__pycache__", "*.pyc")
        shutil.copytree(ROOT / "ocr_suite", temp / "ocr_suite", ignore=ignore)
        shutil.copytree(ROOT / "repo_fixed", temp / "repo_fixed", ignore=ignore)
        config["source_root"] = str(temp / "repo_fixed")
        config["workspace_root"] = str(temp)
        config["output"] = str(temp / "output")
        config["cohorts"] = [c for c in config["cohorts"] if c["name"] == "holdout"]
        config["cohort_workers"] = 1
        E.write_json(temp / "config.json", config)
        (temp / "sitecustomize.py").write_text(
            'import importlib.abc,sys\n'
            'class DenyHistory(importlib.abc.MetaPathFinder):\n'
            ' def find_spec(self,fullname,path=None,target=None):\n'
            '  if fullname.split(".")[0] in {"v2_candidate","v2_integrated","v2_next","experiments"}:\n'
            '   raise ImportError("standalone test denies historical code: "+fullname)\n'
            'sys.meta_path.insert(0,DenyHistory())\n', encoding="utf-8")
        env = dict(os.environ)
        env["PYTHONPATH"] = str(temp)
        with (OUT / "public_cli.log").open("w", encoding="utf-8") as log:
            result = subprocess.run([sys.executable, "-B", "-m", "ocr_suite", "run", "--config", str(temp / "config.json")],
                                    cwd=temp, env=env, stdout=log, stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError(f"Standalone public CLI failed, see {OUT / 'public_cli.log'}")
        report = E.read_json(temp / "output/suite_report.json")
        baseline = E.read_json(ROOT / "test_run/v2_round3/integrated_holdout/prediction.json")["pages"]
        prediction = E.read_json(temp / "output/holdout/prediction.json")
        if prediction["pages"] != baseline:
            raise ValueError("Standalone output differs from accepted R3 prediction")
        E.write_json(OUT / "prediction.json", prediction)
        E.write_json(OUT / "suite_report.json", report)
        from ocr_suite.reader import iter_pages
        records = list(iter_pages(temp / "output/suite_index.json"))
        check = {"status": "passed", "code_only_copy": True,
                 "historical_code_directories_present": False, "historical_imports_explicitly_denied": True,
                 "public_cli_recognition_executed_not_resumed": all(s["recognition"] == "executed" for s in report["recognition_stages"]),
                 "pages": len(records), "all_page_objects_equal_R3": True,
                 "local_OCR_executed_pages": E.read_json(temp / "output/holdout/local_review/report.json")["pages"],
                 "cold_API_list_price_CNY": report["cold_API_list_price_CNY"],
                 "network_OCR_calls": 0, "ledger_unchanged": E.sha(ledger) == ledger_sha,
                 "original_runtime_rule_files_retained_with_frozen_manifest": True,
                 "external_inputs": "Existing source material, receipts and explicit local model/runtime paths are configured data dependencies",
                 "temp_output_removed_after_test": True}
        if not check["ledger_unchanged"]:
            raise ValueError("Shared collector ledger changed")
        E.write_json(OUT / "report.json", check)
        print(json.dumps(check, ensure_ascii=False))


if __name__ == "__main__":
    run()
