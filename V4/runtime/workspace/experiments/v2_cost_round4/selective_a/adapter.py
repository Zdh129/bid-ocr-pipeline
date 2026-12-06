"""Root-runner adapter around the unchanged preregistered cheap-A decision."""
from __future__ import annotations
from pathlib import Path
from . import router as R


def load_cheap_mapping(plan_path):
    from ocr_suite.core.u_gate import load_request_plan
    requests = load_request_plan(plan_path)
    result = {}
    for request in requests:
        old = request.get("original_request_id")
        if old:
            if old in result:
                raise ValueError("Multiple cheap alternatives for one original request")
            result[old] = request
    return result


def stage_segment(segment, full_requests, cheap_by_original_request_id, state_dir, output_dir, *, which="orig_scheme_a", mode="balanced"):
    """full_requests should include original base AND supplemental API plans."""
    changed, report = R.stage_segment(segment, full_requests, cheap_by_original_request_id, state_dir, output_dir, which=which, mode=mode)
    accepted = {d["old_request_id"] for d in report["decisions"] if d["accept_general_without_high_A"]}
    attempted = {d["old_request_id"] for d in report["decisions"] if d["cheap_attempted"]}
    accepted_pages = {int(r["page"]) for r in full_requests if r["request_id"] in accepted}
    dropped_coverage = [r["request_id"] for r in full_requests if r.get("file_id", r.get("segment")) == segment["tag"]
                        and r["kind"] in {"coverage", "coverage_retry"} and r.get("page") in accepted_pages and f"_{which}_" in r["request_id"]]
    report.update({"dropped_main_request_ids": sorted(accepted), "dropped_coverage_request_ids": sorted(dropped_coverage),
                   "attempted_general_request_ids": [cheap_by_original_request_id[r]["request_id"] for r in sorted(attempted)],
                   "fallback_accurate_request_ids": sorted(attempted-accepted),
                   "logical_main_saving_fen_before_global_cache": 4*len(accepted)-len(attempted),
                   "selection_implementation_sha256": R.sha(Path(R.__file__)),
                   "requires_full_actual_request_identity_cost_recompute": True})
    return changed, report
