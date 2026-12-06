"""Optional P2 cheap-A planning: rebuild dependent U and montage selections.

This command never collects missing responses and never fabricates empty ones.
Whole already-paid U tasks can carry context pages, with their full page units
charged. New reread montage bytes are prepared and priced before any collection.
"""
from __future__ import annotations
import argparse
import copy
import importlib.util
import json
from pathlib import Path
from . import adapter as A, router as R
from ocr_suite.core import engine as E, u_gate as G
from ocr_suite.core.u_tasks import validate_subset_tasks
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules import retry

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "test_run/v2_cost_round4/selective_a/p2_plans"


def _jpeg_helper():
    path = ROOT / "test_run/prepare_pipeline_cache.py"
    spec = importlib.util.spec_from_file_location("_explicit_frozen_api_input_preparer", path)
    module = importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.jpeg_for_api


def choose_existing_U(sg, gate, originals, prepared, state_dir, output):
    """Choose one existing task per original partition; never borrow new bytes."""
    original = [r for r in originals if r["endpoint"] == "docparser_unlimited" and r.get("file_id", r.get("segment")) == sg["tag"]]
    prepared = [r for r in prepared if r["endpoint"] == "docparser_unlimited" and r.get("file_id", r.get("segment")) == sg["tag"]]
    need = set(gate["U_candidate_page_ids"])
    chosen = []
    for task in original:
        local_need = need & set(task["page_map"].values())
        if not local_need: continue
        options = [r for r in prepared if r.get("original_task_id", r["request_id"]) == task["request_id"] and local_need <= set(r["page_map"].values())]
        options.append(task)
        options.sort(key=lambda r: (G.price_fen(r), r["input_sha256"]))
        chosen.append(options[0])
    paid_ids = {pid for task in chosen for pid in task["page_map"].values()}
    if not need <= paid_ids:
        raise ValueError("Existing original U tasks do not cover new cheap-A gate")
    # Existing validator checks selected bytes, encoded image streams, physical
    # geometry, page mappings and a render. Context pages are explicitly paid,
    # not claimed to be gate candidates.
    validation_view = {**gate, "U_candidate_page_ids": sorted(paid_ids), "purpose": "physical_equivalence_for_whole_selected_tasks_including_paid_context"}
    _, physical = validate_subset_tasks(sg, validation_view, originals, chosen)
    cache = LedgerReceiptCache(state_dir)
    for request in chosen:
        cache.get_request(request, verify_input=True)
    G.assemble_selected_u(sg, chosen, state_dir, output)
    return chosen, {"candidate_pages": sorted(need), "paid_pages": sorted(paid_ids), "paid_non_candidate_context_pages": sorted(paid_ids-need),
                    "task_ids": [r["request_id"] for r in chosen], "billable_page_units": sum(r["page_count"] for r in chosen),
                    "cold_U_fen": sum(G.price_fen(r) for r in chosen), "physical_input_equivalence": physical,
                    "missing_new_U_API_calls": 0, "all_selected_existing_receipts_verified": True}


def build_reread_requests(sg, gate, selected, out, ledger):
    import cv2
    import opt2_scheme_a_call as C
    from baidu_ocr.postprocess import reread
    out = Path(out);out.mkdir(parents=True, exist_ok=True)
    document = E.read_json(sg["orig_b_doc"])
    units = reread.select_units(Path(sg["p2_scheme_a"]), document)
    consumer = retry.plan_segment(sg, selected, out / "consumer_gate")
    if [{k: v for k, v in u.items()} for u in units] != [r["pre_call_unit"] for r in consumer["units"]]:
        raise ValueError("New reread preselection differs between producer and consumer gate")
    skip = set(consumer["skipped_local_pages"])
    prepare_image = _jpeg_helper()
    requests = []
    for page in sorted({u["page"] for u in units}):
        if page in skip: continue
        local = [u for u in units if u["page"] == page]
        image_path = Path(sg["p2_scheme_a"]) / "renders" / f"page-{page:04d}.png"
        source_image = cv2.imread(str(image_path))
        if source_image is None: raise ValueError("New reread source raster unavailable")
        canvas, metas, scale = C.build_composite(source_image, [u["box_px"] for u in local])
        if canvas.shape[0] > 8000:
            factor = 8000/canvas.shape[0]
            canvas = cv2.resize(canvas, None, fx=factor, fy=factor)
            for meta in metas: meta["dst"] = [v*factor for v in meta["dst"]]
            scale *= factor
        rid = f"C4P2_{sg['tag']}_p{page:02d}_reread"
        canonical = out / "crops" / (rid + ".png");canonical.parent.mkdir(exist_ok=True)
        if not cv2.imwrite(str(canonical), canvas): raise ValueError("New reread PNG write failed")
        transform = prepare_image(canonical, out / "api_images" / (rid + ".jpg"), "accurate")
        request = {"request_id": rid, "file_id": sg["tag"], "segment": sg["tag"], "page": page, "kind": "reread", "endpoint": "accurate",
                   "params": E.PARAMS, **transform, "metas": metas, "scale": scale, "units": local,
                   "api_raw_output": str(out / "api_raw" / (rid + ".json")),
                   "canonical_raw_output": str(out / "canonical" / (rid + ".json")),
                   "selection_basis": "actual_new_P2_main_probability_and_existing_pre_response_dual_consumer_gate"}
        key, _ = G.identity(request)
        request["already_successful_receipt"] = key in ledger["requests"] and ledger["requests"][key]["status"] == "success"
        request["request_key_sha256"] = key
        requests.append(request)
    missing = {r["request_key_sha256"]: r for r in requests if r["request_key_sha256"] not in ledger["requests"]}
    unresolved = [r["request_key_sha256"] for r in requests if r["request_key_sha256"] in ledger["requests"] and ledger["requests"][r["request_key_sha256"]]["status"] != "success"]
    return requests, {"units": units, "new_unit_count": len(units), "whole_montage_requests_retained": len(requests),
                      "consumer_excluded_pages": consumer["skipped_local_pages"], "missing_request_keys": sorted(missing),
                      "unresolved_existing_keys": unresolved, "maximum_new_research_fen": sum(G.price_fen(r) for r in missing.values()),
                      "all_fallback_costs_kept": True}


def plan_cohort(cohort, mode):
    E.install_offline_guard()
    selected = E.prepare_modules(ROOT / "repo_fixed")
    base = ROOT / f"test_run/consolidation_20261125/runs/{cohort}"
    config = E.read_json(base / "worker_config.json")
    contract = E.contract(config["contract"])
    originals = G.load_request_plan(config["request_plan"])
    supplements = G.load_request_plan(config["supplemental_plan"])
    prepared_U = G.load_request_plan(config["u_plan"])
    cheap_map = A.load_cheap_mapping(ROOT / "test_run/v2_cost_round4/cheap_general/request_plan.json")
    ledger = E.read_json(Path(config["state_dir"]) / "ledger.json")
    start_sha = E.sha(Path(config["state_dir"]) / "ledger.json")
    out = OUT / mode / cohort
    if (out / "report.json").exists(): raise ValueError("P2 planning output already finalized")
    out.mkdir(parents=True, exist_ok=True)
    reports, new_requests, selected_tasks = [], [], []
    retained_non_U = [r for r in originals + supplements if r["endpoint"] != "docparser_unlimited" and r["kind"] != "reread"]
    remove, extra = set(), []
    for sg in contract["segments"]:
        work = out / sg["tag"]
        staged, decision = A.stage_segment(sg, originals + supplements, cheap_map, config["state_dir"], work / "cheap_p2", which="p2_scheme_a", mode=mode)
        E.write_json(work / "cheap_decision.json", decision)
        new_gate, _ = G.plan_segment(staged, selected, originals, work / "pre_U")
        u_path = work / "verified_selected_U.json"
        tasks, ureport = choose_existing_U(staged, new_gate, originals, prepared_U, config["state_dir"], u_path)
        staged = {**staged, "p2_u_raw": str(u_path)}
        requests, reread = build_reread_requests(staged, new_gate, selected, work / "reread", ledger)
        new_requests.extend(requests);selected_tasks.extend(tasks)
        remove.update(decision["dropped_main_request_ids"] + decision["dropped_coverage_request_ids"])
        reverse = {r["request_id"]: r for r in cheap_map.values()}
        extra.extend(reverse[rid] for rid in decision["attempted_general_request_ids"])
        # A planning view must fail actual execution until new montage receipts
        # have been mapped against these newly selected units. Old aggregates
        # are not a valid substitute even if some raster request keys match.
        pending = {**staged, "supplemental_complete": False,
                   "reread_results": str(work / "reread/new_results_pending.json"),
                   "fusion_reread_results": str(work / "reread/new_fusion_pending.json")}
        E.write_json(work / "execution_segment_before_reread_collection.json", pending)
        report = {"tag": sg["tag"], "cheap_decision": decision, "new_U_gate": new_gate, "selected_U": ureport,
                  "new_reread": reread, "recognition_executed": False}
        E.write_json(work / "plan_report.json", report);reports.append(report)
    all_selected = [r for r in retained_non_U if r["request_id"] not in remove] + extra + selected_tasks + new_requests
    unique = {G.identity(r)[0]: r for r in all_selected}
    missing = {G.identity(r)[0]: r for r in new_requests if G.identity(r)[0] not in ledger["requests"]}
    result = {"status": "planned_only_requires_independent_full_recognition_replay", "cohort": cohort, "mode": mode,
              "accepted_page_ids": sorted(p for r in reports for p in r["cheap_decision"]["accepted_page_ids"]),
              "requests": all_selected, "new_reread_requests": new_requests, "reports": reports,
              "cold_API_list_price_CNY": sum(G.price_fen(r) for r in unique.values())/100,
              "maximum_new_missing_reread_price_CNY": sum(G.price_fen(r) for r in missing.values())/100,
              "paid_context_U_page_units": sum(r["page_count"] for r in selected_tasks),
              "ledger_unchanged": E.sha(Path(config["state_dir"]) / "ledger.json") == start_sha,
              "new_API_calls": 0, "prediction_or_quality_improvement_claim": False,
              "cost_scope": "Replanned cheap attempts, fallback high A, no-gap coverage, selected whole paid U, reselected reread montages, untouched standard B/original A/vertical. Not yet an admitted route."}
    E.write_json(out / "report.json", result)
    print(json.dumps({k: v for k, v in result.items() if k not in {"requests", "new_reread_requests", "reports"}}, ensure_ascii=False))


if __name__ == "__main__":
    p = argparse.ArgumentParser();p.add_argument("--cohort", choices=["original", "external", "holdout"], required=True)
    p.add_argument("--mode", choices=list(R.THRESHOLDS), default="balanced");a = p.parse_args();plan_cohort(a.cohort, a.mode)
