"""Recompute consumer proofs from a caller's actual staged B/P2 inputs.

No cached page IDs or prior predictions participate in selection.  The returned
geometry view is an internal decision input, never an invented OCR observation.
This module deliberately retains a whole segment if even one vertical strip or
one potential dedup deletion remains dependent on a future vertical response.
"""
from __future__ import annotations
from contextlib import contextmanager, nullcontext
import builtins
import copy
import io
from pathlib import Path

from ocr_suite.core import engine as E, u_gate as G
from ocr_suite.core.request_cache import request_identity
from ocr_suite.rules.quality import quality_guards
from .adapter import (block_original_raw, original_empty_consumers,
                      plan_original_empty, potential_vertical_duplicate_pairs,
                      simulate_B_only_vertical)


def verify_consumer_sources(source_root=None):
    root = Path(source_root or E.SOURCE_ROOT).resolve()
    freeze = E.read_json(Path(__file__).with_name("consumer_source_freeze.json"))
    actual = {str(root / name): E.sha(root / name) for name in freeze["consumer_files"]}
    if any(actual[str(root / name)] != sha for name, sha in freeze["consumer_files"].items()):
        raise ValueError("Consumer proof implementation changed; rederive the proof")
    return actual


@contextmanager
def forbid_target_paths(paths):
    targets = {Path(p).resolve() for p in paths}
    opened, blocked = [], []
    old_open, old_io = builtins.open, io.open
    def check(file, mode):
        if not isinstance(file, (str, Path)) or not any(x in str(mode) for x in ("r", "+")):
            return
        path = Path(file).resolve()
        if path in targets:
            blocked.append(str(path))
            raise RuntimeError("Target OCR response is forbidden during consumer proof: " + str(path))
        opened.append(str(path))
    def op(file, mode="r", *args, **kwargs):
        check(file, mode);return old_open(file, mode, *args, **kwargs)
    def iop(file, mode="r", *args, **kwargs):
        check(file, mode);return old_io(file, mode, *args, **kwargs)
    builtins.open, io.open = op, iop
    try:
        yield {"target_read_attempts": blocked, "nontarget_file_reads": opened}
    finally:
        builtins.open, io.open = old_open, old_io


def late_original_pre_call_decision(pre_s6, b_doc, page_map):
    """Caller supplies freshly completed B/P2+S6 state; no original raw read."""
    sources = verify_consumer_sources()
    return {**plan_original_empty(pre_s6, b_doc, page_map), "consumer_source_sha256": sources,
            "prior_page_id_list_read": False, "requires_fresh_actual_pre_S6_state": True}


def vertical_pre_call_decision(segment, selected, work_dir, *, gate, paid,
                               requests=(), state_dir=None, forbidden_paths=(),
                               original_omitted_pages=()):
    """Return a staged segment and proof, without target vertical observations.

    `segment` must already use the caller's actual P2/coverage/U/reread inputs.
    `gate` and `paid` are the caller's physically verified current U selection;
    no old U tasks are chosen here.  Call this before packing/submitting vertical
    requests. Additional packed receipt paths can be supplied in forbidden_paths.
    """
    sources = verify_consumer_sources()
    from baidu_ocr.postprocess import vertical_margin as V
    import dedup
    work = Path(work_dir).resolve();work.mkdir(parents=True, exist_ok=True)
    doc = E.read_json(segment["orig_b_doc"])
    units = V.detect(doc, Path(segment["render_dir"]))
    geometry = work / "geometry_only_not_OCR.json"
    E.write_json(geometry, {"units": [{**unit, "reads": {}, "best": None} for unit in units],
                            "_purpose": "fresh source geometry only; not a successful OCR result"})
    staged = {**segment, "vertical_results": str(geometry)}
    vertical_requests = [r for r in requests if r.get("segment", r.get("file_id")) == segment["tag"] and r["kind"] == "vertical"]
    targets = {Path(segment["vertical_results"]).resolve(), *(Path(p).resolve() for p in forbidden_paths)}
    for request in vertical_requests:
        if state_dir:
            targets.add((Path(state_dir) / "responses" / (request_identity(request)[0] + ".json")).resolve())
        for key in ("api_raw_output", "canonical_raw_output"):
            if request.get(key):targets.add(Path(request[key]).resolve())
    capture = {};old_apply = V.apply
    def observing(document, result_units, log, marker_text=False):
        # Keep the actual apply implementation available during simulation.
        V.apply = old_apply
        try:
            capture.update(simulate_B_only_vertical(document, result_units))
            capture["pre_vertical_document_sha256"] = G.json_hash(document)
        finally:
            V.apply = observing
        return old_apply(document, result_units, log, marker_text=marker_text)
    original_phase = {"name": "vertical_decision_with_only_retained_original", "dropped": set(original_omitted_pages)}
    raw_context = block_original_raw(segment["orig_scheme_a"], original_phase)
    fresh_original = None
    dedup_rows = [];dedup_calls = 0;old_dedup = dedup.dedup
    def observe_dedup(pred, result_units):
        nonlocal dedup_calls
        dedup_calls += 1
        candidates = set(capture.get("all_B_inside_local_pages", []))
        for q, page in pred.items():
            if int(q) not in candidates:continue
            dedup_rows.append({"local_page": int(q), "page_id": segment["page_map"][str(q)],
                               "possible_dedup_deletion_pairs": potential_vertical_duplicate_pairs(page),
                               "actual_pre_dedup_page_sha256": G.json_hash(page)})
        E.write_json(work / "fresh_pre_dedup_decision.json", {"pages": dedup_rows,
                                                               "selection_reads_target_response": False})
        return old_dedup(pred, result_units)
    with forbid_target_paths(targets) as read_audit, raw_context:
        V.apply = observing
        try:
            with G.scheduled_fill(gate, paid):c, _ = E.make_scheme_e(staged, selected, work)
        finally:
            V.apply = old_apply
        all_strips_known = bool(units) and len(capture.get("strips", [])) == len(units) and all(
            not row["OCR_text_needed_by_vertical_margin"] for row in capture["strips"])
        if all_strips_known:
            # Derive any original-A omission before the first original raw read.
            # The whole-segment B-only result above makes this pre-S6 state
            # independent of every possible vertical OCR outcome.
            original_phase["name"] = "planning"
            pre_s6, _ = E.run_stack(c, staged, selected, work, staged["p2_scheme_a"])
            fresh_original = late_original_pre_call_decision(pre_s6, doc, segment["page_map"])
            proven_original = set(fresh_original["dropped_local_pages"])
            if not set(original_omitted_pages) <= proven_original:
                raise ValueError("Caller original-A omissions are not proven in the actual staged state")
            original_phase.update(name="vertical_decision_with_only_retained_original", dropped=proven_original)
            dedup.dedup = observe_dedup
            try:
                with original_empty_consumers(segment["orig_scheme_a"], proven_original), quality_guards(work / "quality", certificate=True, table=True, page_map=segment["page_map"]):
                    E.run_v2(c, staged, selected, work)
            finally:
                dedup.dedup = old_dedup
    eligible = all_strips_known and dedup_calls == 1 and len(dedup_rows) == len({u["page"] for u in units}) and all(
        not row["possible_dedup_deletion_pairs"] for row in dedup_rows)
    report = {"protocol": "fresh_vertical_two_consumer_noop:1.0", "tag": segment["tag"],
              "selection_reads_target_response": False, "selection_reads_reference_or_prediction": False,
              "cached_page_lists_read": False, "source_detection_recomputed": True,
              "whole_segment_policy": "Any unknown strip or possible dedup pair retains all vertical requests",
              "all_vertical_margin_strips_B_only": all_strips_known, "dedup_observer_calls": dedup_calls,
              "strip_consumer_proof": capture, "dedup_pages": dedup_rows,
              "fresh_original_empty_decision_before_original_reads": fresh_original,
              "safe_to_omit_all_vertical_OCR": eligible,
              "dropped_request_ids": [r["request_id"] for r in vertical_requests] if eligible else [],
              "dropped_local_pages": sorted({u["page"] for u in units}) if eligible else [],
              "geometry_view_is_OCR_receipt": False, "retained_upstream_inputs_still_billed": True,
              "consumer_source_sha256": sources, "read_audit": read_audit,
              "B_document_sha256": E.sha(segment["orig_b_doc"]),
              "P2_summary_sha256": E.sha(Path(segment["p2_scheme_a"]) / "call_summary.json"),
              "U_input_sha256": E.sha(segment["p2_u_raw"]), "reread_input_sha256": E.sha(segment["reread_results"]),
              "new_API_calls": 0}
    verify_consumer_sources()
    E.write_json(work / "fresh_consumer_decision.json", report)
    return (staged if eligible else segment), report
