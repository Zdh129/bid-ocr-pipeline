"""Exercise the consolidated bundle reader, query CLI and task-mode API."""
from __future__ import annotations
import copy
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from ocr_suite import reader
from ocr_suite.core import engine as E, u_gate as G
from ocr_suite.evidence import api
from ocr_suite.demand import select_local_pages, select_request_closure

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "test_run/consolidation_20261125/runs"
OUT = ROOT / "test_run/consolidation_20261125/integration"


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    checks = []
    def check(name, value):
        if not value:
            raise AssertionError(name)
        checks.append({"name": name, "passed": True})
    def rejects(name, fn):
        try:
            fn()
        except ValueError:
            checks.append({"name": name, "passed": True})
        else:
            raise AssertionError(name)
    index = RUN / "suite_index.json"
    records = list(reader.iter_pages(index))
    check("public_reader_all167_unique_original_pages", len(records) == len({r["page_id"] for r in records}) == 167)
    check("public_reader_source_attachment_has_no_final_bid_page", all(r["original_page_attachment"]["final_bid_page_number"] is None for r in records))
    rejects("unbound_bundle_rejects_business_project", lambda: list(reader.iter_pages(index, "never_confirmed_business_project")))
    original_load = reader._load
    def changed(path):
        value = original_load(path)
        if Path(path) == index:
            value = copy.deepcopy(value);value["cohorts"][0]["reader"]["path"] = "../outside.py"
        return value
    with patch.object(reader, "_load", changed):
        rejects("global_reader_rejects_path_escape", lambda: list(reader.iter_pages(index, verify_hashes=False)))
    def changed_hash(path):
        value = original_load(path)
        if Path(path) == index:
            value = copy.deepcopy(value);value["cohorts"][0]["reader"]["sha256"] = "0" * 64
        return value
    with patch.object(reader, "_load", changed_hash):
        rejects("global_reader_rejects_changed_cohort_code_hash", lambda: list(reader.iter_pages(index)))
    code_root = ROOT / "ocr_suite"
    code = E.read_json(index)["code_sha256"]
    check("released_package_matches_executed_bundle_code", all(E.sha(code_root / p) == sha for p, sha in code.items()))
    # Query a separate test-only store, leaving the deliverable store unbound.
    protocol = E.read_json(ROOT / "test_run/v2_round3/evidence/tasks_protocol_frozen.json")
    tasks = protocol["tasks"]
    hashes = {t["source_sha256"] for t in tasks}
    profile = E.read_json(RUN / "evidence_build.json")["first_import"]["processing_profile"]
    paths = [RUN / name / "handoff/integrated_index.json" for name in ("original", "external", "holdout")]
    extras = {r["page_id"]: r["quality_views"] for r in records}
    store = OUT / "query_fixture_store"
    build = api.build_evidence_store(paths, store, processing_profile=profile, extras_by_page=extras, source_sha256s=hashes)
    api.bind_project(store, "fixture_JS_test_only", hashes, "Consolidated test source hashes only, no business approval", test_only=True)
    E.write_json(OUT / "query_tasks.json", {"tasks": tasks})
    result = subprocess.run([sys.executable, "-B", "-m", "ocr_suite", "query", "--store", str(store), "--tasks", str(OUT / "query_tasks.json")],
                            cwd=ROOT, capture_output=True, text=True, check=True)
    queried = json.loads(result.stdout)
    E.write_json(OUT / "query_cli_results.json", queried)
    check("public_query_CLI_four_candidates_one_explicit_gap", [t["status"] for t in queried["tasks"]] == ["observed_candidate"] * 4 + ["gap"])
    positive = [t for t in queried["tasks"] if t["status"] == "observed_candidate"]
    generated = [{k: copy.deepcopy(t[k]) for k in ("task_id", "project_key", "source_sha256", "source_page_number", "value", "evidence_ids")} for t in positive]
    valid = api.audit_generated_values(store, {"tasks": positive}, generated)
    altered = copy.deepcopy(generated);altered[0]["value"] = "unsupported_changed_value"
    invalid = api.audit_generated_values(store, {"tasks": positive}, altered)
    check("consolidated_source_consumer_reverse_audit", valid["valid"] and not invalid["valid"])
    E.write_json(OUT / "generated_consumer_reverse_audit.json", {"actual": valid, "changed": invalid})
    # Task-mode screening uses actual newly executed local observations only.
    manifest = E.read_json(ROOT / "test_run/v2_round3/holdout/materials/page_manifest.json")
    observed = E.read_json(RUN / "holdout/local_review/observations.json")
    tasks = [{"task_id": "environment_certificate_validity", "required_patterns": ["环境管理", "认证证书"]},
             {"task_id": "vacuum_pump_confirmation", "required_patterns": ["确认", "真空泵"]},
             {"task_id": "glass_pressure_brochure_model", "required_patterns": ["玻璃瓶", "耐内压"]}]
    selection = select_local_pages(manifest, observed, tasks)
    config = E.read_json(RUN / "resolved_config.json")
    cohort = next(c for c in config["cohorts"] if c["name"] == "holdout")
    requests = sum((G.load_request_plan(cohort[key]) for key in ("request_plan", "supplemental_plan", "u_plan")), [])
    retained = E.read_json(RUN / "holdout/request_schedule.json")["request_ids"]
    plan = select_request_closure(manifest, selection["selected_page_ids"], requests, retained)
    check("optional_task_mode_selects_three_and_prices_real_closure", len(selection["selected_page_ids"]) == 3 and plan["cold_API_list_price_cny"] == .65)
    check("task_mode_does_not_claim_full_text_acceptance", not selection["full_text_complete"] and not selection["automatic_complete_bid_acceptance"])
    before = {r["page_id"]: [b["txt"] for b in r["blocks"]] for r in E.read_json(ROOT / "test_run/v2_round3/local_models/new_holdout/default_cpu/observations.json")}
    after = {r["page_id"]: [b["txt"] for b in r["blocks"]] for r in observed}
    check("new_local_OCR_frozen_configuration_text_equal_prior12", before == after)
    E.write_json(OUT / "task_mode.json", {"stage": "regression_of_existing_task_fixture_not_new_blind_evaluation", "selection": selection, "request_closure": plan,
                                          "screened_pages": 12, "new_API_calls": 0,
                                          "scope_warning": "Task fields differ from full12-page text; local compute, misses and fallback costs are not zero or independently certified"})
    report = {"status": "passed", "checks_passed": len(checks), "checks": checks, "source_query_store": build,
              "new_API_calls": 0, "business_project_confirmed": False, "human_gold_pages": 0}
    E.write_json(OUT / "checks_report.json", report)
    print(json.dumps({k: v for k, v in report.items() if k not in {"checks", "source_query_store"}}, ensure_ascii=False))


if __name__ == "__main__":
    run()
