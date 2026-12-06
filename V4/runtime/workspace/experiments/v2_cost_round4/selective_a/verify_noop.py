"""Independently prove all-rejected P2 experiments retained the baseline work."""
from __future__ import annotations
import json
from pathlib import Path
from ocr_suite.core import engine as E, u_gate as G
from . import adapter as A

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "test_run/v2_cost_round4/selective_a"


def run():
    cheap = A.load_cheap_mapping(ROOT / "test_run/v2_cost_round4/cheap_general/request_plan.json")
    by_newid = {r["request_id"]: r for r in cheap.values()}
    checks = []
    for mode in ("balanced", "strict_critical"):
        for cohort in ("original", "external", "holdout"):
            base = ROOT / f"test_run/consolidation_20261125/runs/{cohort}"
            old_schedule = E.read_json(base / "request_schedule.json")
            old_reports = {r["tag"]: r for r in E.read_json(base / "run_report.json")["reports"]}
            config = E.read_json(base / "worker_config.json")
            api_path = Path(config["supplemental_plan"])
            api = E.read_json(api_path)
            source_path = Path(api["source_plan"])
            if not source_path.is_absolute(): source_path = (api_path.parent/source_path).resolve()
            sources = E.read_json(source_path)["requests"]
            source_by_page = {(r["segment"], r["page"]): r for r in sources if r["kind"] == "reread"}
            report = E.read_json(OUT / f"p2_plans/{mode}/{cohort}/report.json")
            if report["accepted_page_ids"]:
                raise ValueError("No-op proof applies only when all cheap attempts fallback")
            attempted_ids = [rid for s in report["reports"] for rid in s["cheap_decision"]["attempted_general_request_ids"]]
            attempted_keys = {G.identity(by_newid[rid])[0] for rid in attempted_ids}
            new_keys = {G.identity(r)[0] for r in report["requests"]}
            old_keys = set(old_schedule["request_key_sha256s"])
            if new_keys != old_keys | attempted_keys:
                raise ValueError("Fallback plan did not retain exactly baseline plus real cheap attempts")
            for segment in report["reports"]:
                old = old_reports[segment["tag"]]["gate"]
                new = segment["new_U_gate"]
                if new["U_candidate_page_ids"] != old["U_candidate_page_ids"] or new["reasons"] != old["reasons"]:
                    raise ValueError("Unchanged P2 produced changed U gate")
            for request in report["new_reread_requests"]:
                old = source_by_page[(request["segment"], request["page"])]
                if request["units"] != old["units"] or request["metas"] != old["metas"] or request["scale"] != old["scale"]:
                    raise ValueError("Newly generated retained montage no longer matches unchanged original producer units/mapping")
            checks.append({"mode": mode, "cohort": cohort, "all_main_and_coverage_execution_views_unchanged": True,
                           "U_gate_candidates_and_block_reasons_exact_baseline": True,
                           "retained_reread_units_and_canvas_mappings_exact_original_source_plan": True,
                           "request_keys_exact_baseline_union_cheap_attempts": True,
                           "baseline_unique_keys": len(old_keys), "additional_unique_cheap_keys": len(new_keys-old_keys)})
    result = {"status": "passed", "cohort_mode_checks": checks, "no_primary_OCR_substitution_accepted": True,
              "cannot_reduce_cold_cost": True, "why_no_recognition_replay": "The executed primary A/coverage inputs, U gate and reread unit/mapping plan remain baseline; only unused cheap probes were added. Full recognition has no changed input to test for admission.", "new_API_calls": 0}
    E.write_json(OUT / "p2_noop_proof.json", result)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__": run()
