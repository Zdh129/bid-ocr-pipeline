"""Whole-page no-op proof with the actual first F1 target and frozen SIM_T."""
from __future__ import annotations
import math
from pathlib import Path
from ocr_suite.core import engine as E, u_gate as G
from ocr_suite.rules import retry
from .noop_materialize import materialize_decision

PROTOCOL = {
    "name": "confidence_bound_v3", "modes": ["confidence_bound_v3"],
    "extends": "confidence_bound_v2 without modifying it",
    "P2_average_probability_min": .951, "P2_average_probability_max": 1.0,
    "maximum_legitimate_reread_average_probability": 1.0,
    "frozen_similarity_threshold": .66, "R_b_minimum_gain": .05,
    "new_branches": ["no actual F1 target", "actual first target best-window ratio below frozen SIM_T", "actual first target already equals P2 and bounded R-b is impossible"],
    "first_target": "F1_possible_block_ids retains original document order, exactly as frozen R.apply list[0]",
    "page_induction": "Every unit on an omitted page must leave the before-reread state unchanged, and none can be used by S6. Otherwise retain the whole montage and every unit.",
    "frozen_reread_module_sha256": "40f11604def052559d76ec7da4dbbbeccc58cb8a23f4197f9a2aebcf6c6b3199",
    "target_response_or_reference_read": False,
    "probability_contract": "Bounded-probability branch supports only finite declared Baidu average probabilities in [0,1]; ratio branch is independent of future result or confidence.",
    "admission": "Full167 object replay still required before default admission",
}


def decide_unit(unit, consumer, pre_blocks, *, norm, best_window):
    row = {"unit_id": unit["id"], "page": unit["page"], "P2_text": unit["a_text"], "P2_pa": unit.get("pa"),
           "safe_to_skip_experimental": False, "safe_to_skip_under_contract": False}
    if consumer["S6_possible_strip_boxes"]:
        return {**row, "reasons": ["possible_S6_consumer_must_be_retained"]}
    targets = consumer["F1_possible_block_ids"]
    if not targets:
        return {**row, "safe_to_skip_experimental": True, "safe_to_skip_under_contract": True,
                "reasons": ["no_F1_target_and_no_S6_consumer"]}
    target = pre_blocks[targets[0]]
    i, j, ratio = best_window(target["text"], unit["a_text"])
    substring = target["text"][i:j]
    row.update(F1_target_block_id=target["id"], F1_target_count=len(targets), F1_target_selection="actual_first_in_document_order",
               B_matched_substring=substring, B_match_ratio=ratio, B_norm_equals_P2_norm=norm(substring)==norm(unit["a_text"]))
    if ratio < PROTOCOL["frozen_similarity_threshold"]:
        return {**row, "safe_to_skip_experimental": True, "safe_to_skip_under_contract": True,
                "reasons": ["first_F1_best_window_below_frozen_SIM_T_and_no_S6"],
                "proof": "R.apply continues before inspecting r,pr whenever ratio<SIM_T; whole-page induction preserves this text/window state."}
    pa = unit.get("pa")
    if type(pa) not in (int, float) or not math.isfinite(pa) or not .951 <= pa <= 1.0:
        return {**row, "reasons": ["not_in_frozen_v2_probability_bound_range"]}
    if not row["B_norm_equals_P2_norm"]:
        return {**row, "reasons": ["R_a_may_adopt_different_source_text"]}
    required = pa + PROTOCOL["R_b_minimum_gain"]
    if not required > 1.0:
        return {**row, "reasons": ["R_b_could_still_be_adopted"]}
    return {**row, "safe_to_skip_experimental": True, "safe_to_skip_under_contract": True,
            "required_R_b_probability": required, "maximum_valid_reread_probability": 1.0,
            "reasons": ["first_F1_window_equals_P2_and_R_b_above_one_and_no_S6"],
            "proof": "If norm(r)==norm(a)==norm(s), original early continue precedes R-a. R-b requires valid pr>1, impossible under the stated provider contract."}


def plan_segment(segment, selected, output_dir, *, mode="confidence_bound_v3", consumer_format=False):
    if mode != "confidence_bound_v3": raise ValueError("Unsupported v3 proof mode")
    from baidu_ocr.postprocess import reread as R
    if E.sha(R.__file__) != PROTOCOL["frozen_reread_module_sha256"] or (R.AVG_T, R.MIN_T, R.SIM_T) != (.90, .60, .66):
        raise ValueError("Frozen R implementation/thresholds changed; v3 proof invalid")
    out = Path(output_dir);out.mkdir(parents=True, exist_ok=True)
    existing = retry.plan_segment(segment, selected, out / "existing_gate")
    pre = retry.before_reread(segment, selected, out / "pre_reread")
    if G.json_hash(pre) != existing["pre_reread_document_sha256"]:
        raise ValueError("Before-reread state is not pure/reproducible")
    doc = E.read_json(segment["orig_b_doc"])
    units = R.select_units(Path(segment["p2_scheme_a"]), doc)
    by_consumer = {r["unit_id"]: r for r in existing["units"]}
    blocks = {b["id"]: b for b in pre["blocks"]}
    rows = [decide_unit(u, by_consumer[u["id"]], blocks, norm=R.norm, best_window=R.best_window) for u in units]
    by_page = {}
    for row in rows: by_page.setdefault(row["page"], []).append(row)
    old = set(existing["skipped_local_pages"])
    new = sorted(p for p, local in by_page.items() if p not in old and all(r["safe_to_skip_under_contract"] for r in local))
    report = {"protocol": PROTOCOL, "mode": mode, "tag": segment["tag"], "implementation_sha256": E.sha(__file__),
              "units": rows, "pre_response_units": units, "existing_nonconsumer_skipped_pages": sorted(old),
              "new_consensus_skipped_pages": new, "new_consensus_skipped_page_ids": [segment["page_map"][str(p)] for p in new],
              "selection_reads_reread_or_vertical_response": False, "selection_reads_prediction_or_reference": False,
              "all_new_decisions_before_materialization": True, "B_input_sha256": E.sha(segment["orig_b_doc"]),
              "pre_reread_document_sha256": G.json_hash(pre), "P2_A_summary_sha256": E.sha(Path(segment["p2_scheme_a"])/"call_summary.json"),
              "new_API_calls": 0}
    E.write_json(out / "decision_before_reading_reread_responses.json", report)
    if consumer_format:
        decisions = {r["unit_id"]: r for r in rows}
        adapted = {**existing, "units": [{**r, "semantic_v3_decision": decisions[r["unit_id"]]} for r in existing["units"]],
                   "skipped_local_pages": sorted(old | set(new)),
                   "skipped_page_ids": [segment["page_map"][str(p)] for p in sorted(old | set(new))],
                   "confidence_bound_v3": report}
        E.write_json(out / "pre_response_gate.json", adapted)
        return adapted
    return report


def stage_segment(segment, full_requests, state_dir, output_dir, *, mode="confidence_bound_v3", api_plan_path):
    relevant = [r for r in full_requests if r.get("segment", r.get("file_id")) == segment["tag"] and r["kind"] == "reread"]
    if any(r["endpoint"] != "accurate" or str(r.get("params", {}).get("probability", "")).lower() != "true" for r in relevant):
        raise ValueError("V3 bounded-probability proof requires declared accurate probabilities")
    report = plan_segment(segment, E.SOURCE_ROOT / "V2/路线代码", output_dir, mode=mode)
    return materialize_decision(segment, full_requests, state_dir, output_dir, report, api_plan_path=api_plan_path)


def apply_to_segment(segment, output_dir, selected, requests, *, state_dir, api_plan_path):
    """Default1.1 consumer proof; materialize only retained real receipts."""
    relevant = [r for r in requests if r.get("segment", r.get("file_id")) == segment["tag"] and r["kind"] == "reread"]
    if any(r["endpoint"] != "accurate" or str(r.get("params", {}).get("probability", "")).lower() != "true" for r in relevant):
        raise ValueError("Bounded no-op proof requires declared accurate probabilities")
    report = plan_segment(segment, selected, output_dir)
    staged, report = materialize_decision(segment, requests, state_dir, output_dir, report, api_plan_path=api_plan_path)
    report["skipped_request_ids"] = report["all_dropped_reread_ids"]
    report["production_policy"] = "bounded_noop:1.0"
    E.write_json(Path(output_dir) / "applied_gate.json", report)
    return staged, report
