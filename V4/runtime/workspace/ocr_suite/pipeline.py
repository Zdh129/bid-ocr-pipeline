"""Round3 composition runner: quality edits require separate source-image acceptance.

Prepared requests and successful receipts are prerequisites. This command never
authenticates, collects OCR or edits frozen recognition source files. New prepared
task PDFs must use the same separately budgeted collector as prior experiments.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

from ocr_suite.core import engine as E, u_gate as G
from ocr_suite.core.scheduler import source_audit
from ocr_suite.core.u_tasks import validate_subset_tasks

ROOT = Path(__file__).resolve().parent.parent


def run_segment(config, tag):
    E.install_offline_guard()
    selected = E.prepare_modules(config["source_root"])
    sg = next(s for s in E.contract(config["contract"])["segments"] if s["tag"] == tag)
    work = Path(config["out"]) / "intermediate" / tag
    original = G.load_request_plan(config["request_plan"])
    gate, tasks = G.plan_segment(sg, selected, original, work)
    input_audit = []
    if config.get("u_plan"):
        tasks, input_audit = validate_subset_tasks(sg, gate, original, G.load_request_plan(config["u_plan"]))
    partial = work / "u_selected_verified_receipts.json"
    paid = G.assemble_selected_u(sg, tasks, config["state_dir"], partial)
    staged = {**sg, "p2_u_raw": str(partial)}
    retry_report = None
    if config.get("retry_mode", "full") in {"verified", "bounded"}:
        if config["retry_mode"] == "bounded":
            from ocr_suite.rules.noop_reread import apply_to_segment
        else:
            from ocr_suite.rules.retry import apply_to_segment
        staged, retry_report = apply_to_segment(
            staged, work / "retry_gate", selected,
            G.load_request_plan(config["supplemental_plan"]),
            state_dir=config["state_dir"], api_plan_path=config["supplemental_plan"])
    errors = E.validate_segment(staged)
    if errors:
        raise ValueError(str(errors))
    with G.scheduled_fill(gate, paid) as calls:
        baseline_c, base_log = E.make_scheme_e(staged, selected, work)
    if config.get("geometry_cache_root"):
        source = Path(config["geometry_cache_root"]) / tag / "lines"
        if source.is_dir() and not (work / "lines").exists():
            shutil.copytree(source, work / "lines")
    from ocr_suite.rules.quality import quality_guards
    mode = config.get("quality_mode", "none")
    with quality_guards(work / "quality", certificate=mode in {"certificate", "both"},
                        table=mode in {"table", "both"}, page_map=sg["page_map"]) as quality_audit:
        pred, log = E.run_v2(baseline_c, staged, selected, work)
    if set(pred) != set(sg["page_map"]):
        raise ValueError("Missing or unexpected local prediction pages")
    pages = {sg["page_map"][p]: {**value, "text": "\n".join(s.get("text") or "" for s in value["sections"])}
             for p, value in pred.items()}
    E.write_json(work / "candidate_prediction.json", {"pages": pages})
    E.write_json(work / "execution_log.json", {"scheme_e": base_log, "V2": log})
    E.write_json(work / "execution_segment.json", staged)
    report = {"tag": tag, "pages": len(pages), "gate": gate,
              "retained_U_task_ids": [r["request_id"] for r in tasks],
              "U_paid_page_count": sum(int(r["page_count"]) for r in tasks),
              "U_input_equivalence": input_audit,
              "fill_gate_calls": calls,
              "dropped_request_ids": retry_report["skipped_request_ids"] if retry_report else [],
              "retry_gate": retry_report, "quality_operations": quality_audit,
              "external_OCR_calls": 0, "route_reads_reference": False}
    if config.get("compare_prediction"):
        frozen = E.read_json(config["compare_prediction"])["pages"]
        report["differing_page_ids"] = [p for p, value in pages.items() if value != frozen[p]]
        report["final_page_objects_equal"] = not report["differing_page_ids"]
        triggered = set(quality_audit["triggered_page_ids"])
        unexplained = set(report["differing_page_ids"]) - triggered
        report["untriggered_pages_equal"] = not unexplained
        report["quality_triggered_page_ids"] = sorted(triggered)
        if unexplained:
            raise ValueError(f"Unexplained change on a non-triggered page: {sorted(unexplained)}")
    if config.get("compare_intermediate"):
        expected = E.read_json(Path(config["compare_intermediate"]) / tag / "baseline_c.json")
        report["baseline_C_equal"] = baseline_c == expected
        if not report["baseline_C_equal"]:
            raise ValueError(f"Baseline C changed:{tag}")
    E.write_json(work / "equivalence.json", report)


def schedule(config, reports):
    base = G.load_request_plan(config["request_plan"])
    supplemental = G.load_request_plan(config["supplemental_plan"])
    u_tasks = G.load_request_plan(config["u_plan"]) if config.get("u_plan") else base
    retained = {rid for r in reports for rid in r["retained_U_task_ids"]}
    dropped = {rid for r in reports for rid in r["dropped_request_ids"]}
    selected = [r for r in base + supplemental
                if r["endpoint"] != "docparser_unlimited" and r["request_id"] not in dropped]
    selected += [r for r in u_tasks if r["request_id"] in retained]
    if len({r["request_id"] for r in selected}) != len(selected):
        raise ValueError("Combined request IDs collide")
    unique = {}
    for request in selected:
        key, _ = G.identity(request)
        if key in unique and G.price_fen(request) != G.price_fen(unique[key]):
            raise ValueError("Same request key has inconsistent billable units")
        unique.setdefault(key, request)
    categories = defaultdict(lambda: {"requests": 0, "fee_units": 0, "fee_fen": 0})
    for request in unique.values():
        row = categories[request["endpoint"]]
        row["requests"] += 1
        row["fee_units"] += int(request["page_count"]) if request["kind"] == "docparser" else 1
        row["fee_fen"] += G.price_fen(request)
    return {"logical_requests": len(selected), "unique_request_keys": len(unique),
            "request_ids": [r["request_id"] for r in selected],
            "request_key_sha256s": sorted(unique), "dropped_request_ids": sorted(dropped),
            "cold_list_price_cny": sum(G.price_fen(r) for r in unique.values()) / 100,
            "cold_no_global_cache_cny": sum(G.price_fen(r) for r in selected) / 100,
            "endpoint_costs": dict(categories),
            "cost_scope": "Full selected-page cold workflow at frozen API prices, no free/prepaid offsets; no account invoice queried.",
            "collection_order": ["main_A_and_standard_B", "coverage_and_original_vertical", "pre_U_gate_then_selected_U", "pre_reread_gate_then_retained_reread"],
            "stage_request_ids": {
                "main_A_and_standard_B": [r["request_id"] for r in selected if r["kind"] not in {"coverage", "coverage_retry", "reread", "vertical"} and r["endpoint"] != "docparser_unlimited"],
                "coverage_and_original_vertical": [r["request_id"] for r in selected if r["kind"] in {"coverage", "coverage_retry", "vertical"}],
                "selected_U": [r["request_id"] for r in selected if r["endpoint"] == "docparser_unlimited"],
                "retained_reread": [r["request_id"] for r in selected if r["kind"] == "reread"]},
            "U_candidate_pages": sum(len(r["gate"]["U_candidate_page_ids"]) for r in reports),
            "U_paid_pages": sum(r["U_paid_page_count"] for r in reports),
            "U_tasks": len(retained), "external_OCR_calls": 0}


def run(args):
    started = time.monotonic()
    fields = ("source_root", "contract", "request_plan", "supplemental_plan", "u_plan", "state_dir", "out",
              "geometry_cache_root", "compare_prediction", "compare_intermediate")
    config = {name: str(Path(getattr(args, name)).resolve()) for name in fields if getattr(args, name, None)}
    config["retry_mode"] = args.retry_mode
    config["quality_mode"] = args.quality_mode
    out = Path(config["out"])
    out.mkdir(parents=True, exist_ok=True)
    source_before = source_audit(config["source_root"])
    package = Path(__file__).resolve().parent
    code_paths = [Path(__file__).resolve()]
    code_paths += list((package / "core").glob("*.py"))
    code_paths += list((package / "rules").glob("*.py"))
    code_before = {str(p): E.sha(p) for p in code_paths}
    pinned = {config[k]: E.sha(config[k]) for k in ("contract", "request_plan", "supplemental_plan", "u_plan", "compare_prediction") if config.get(k)}
    contract = E.contract(config["contract"])
    tags = [s["tag"] for s in contract["segments"]]
    page_ids = [pid for sg in contract["segments"] for pid in sg["page_map"].values()]
    if len(page_ids) != len(set(page_ids)) or len(tags) != len(set(tags)):
        raise ValueError("Duplicate page or segment identities")
    config_path = out / "worker_config.json"
    E.write_json(config_path, config)
    def one(tag):
        log_path = out / (tag + ".log")
        with log_path.open("w", encoding="utf-8") as log:
            result = subprocess.run([sys.executable, "-B", "-m", "ocr_suite.pipeline", "_segment", "--config", str(config_path), "--tag", tag],
                                    cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError(f"Segment failed, see:{log_path}")
        return E.read_json(out / "intermediate" / tag / "equivalence.json")
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        reports = list(pool.map(one, tags))
    if source_audit(config["source_root"]) != source_before:
        raise ValueError("Frozen V2 rules changed during composition")
    if any(E.sha(p) != digest for p, digest in {**code_before, **pinned}.items()):
        raise ValueError("Composition code or pinned inputs changed during run")
    pages = {}
    for sg in contract["segments"]:
        pages.update(E.read_json(out / "intermediate" / sg["tag"] / "candidate_prediction.json")["pages"])
    if set(pages) != set(page_ids):
        raise ValueError("Combined page set differs from contract")
    execution_contract = E.read_json(config["contract"])
    execution_contract["segments"] = [E.read_json(out / "intermediate" / tag / "execution_segment.json") for tag in tags]
    execution_contract["derived_from_source_contract_sha256"] = E.sha(config["contract"])
    execution_contract["execution_policy"] = {"quality_mode": config["quality_mode"], "retry_mode": config["retry_mode"], "U_policy": "prepared_subset" if config.get("u_plan") else "original_full_tasks"}
    E.write_json(out / "execution_contract.json", execution_contract)
    prediction = {"version": "OCR_suite_1.1", "pages": pages, "reference_read": False,
                  "network_calls": 0, "contract_sha256": E.sha(out / "execution_contract.json"),
                  "source_contract_sha256": E.sha(config["contract"])}
    E.write_json(out / "prediction.json", prediction)
    demand = schedule(config, reports)
    E.write_json(out / "request_schedule.json", demand)
    report = {"status": "passed", "page_count": len(pages), "segments": len(tags),
              "final_page_objects_equal": all(r.get("final_page_objects_equal") is True for r in reports) if config.get("compare_prediction") else None,
              "baseline_C_equal": all(r.get("baseline_C_equal") is True for r in reports) if config.get("compare_intermediate") else None,
              "untriggered_pages_equal": all(r.get("untriggered_pages_equal", True) for r in reports),
              "quality_triggered_page_ids": sorted({p for r in reports for p in r["quality_operations"]["triggered_page_ids"]}),
              "source_files_unchanged": True, "external_OCR_calls": 0,
              "prediction_sha256": E.sha(out / "prediction.json"),
              "execution_contract_sha256": E.sha(out / "execution_contract.json"),
              "code_sha256": code_before, "input_sha256": pinned,
              "quality_mode": config["quality_mode"], "retry_mode": config["retry_mode"], "U_policy": "prepared_subset" if config.get("u_plan") else "original_full_tasks",
              "cold_list_price_cny": demand["cold_list_price_cny"],
              "elapsed_sec": round(time.monotonic() - started, 3), "reports": reports}
    E.write_json(out / "run_report.json", report)
    print(json.dumps({k: v for k, v in report.items() if k not in {"reports", "code_sha256", "input_sha256"}}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("run")
    for name in ("source-root", "contract", "request-plan", "supplemental-plan", "state-dir", "out"):
        p.add_argument("--" + name, required=True)
    for name in ("u-plan", "geometry-cache-root", "compare-prediction", "compare-intermediate"):
        p.add_argument("--" + name)
    p.add_argument("--retry-mode", choices=["full", "verified", "bounded"], default="bounded")
    p.add_argument("--quality-mode", choices=["none", "certificate", "table", "both"], default="both")
    p.add_argument("--workers", type=int, choices=[1, 2, 3, 4], default=3)
    internal = sub.add_parser("_segment")
    internal.add_argument("--config", required=True)
    internal.add_argument("--tag", required=True)
    args = parser.parse_args()
    if args.command == "_segment":
        run_segment(E.read_json(args.config), args.tag)
    else:
        run(args)


if __name__ == "__main__":
    main()
