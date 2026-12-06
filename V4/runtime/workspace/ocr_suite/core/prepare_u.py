"""Freeze ascending-page U subset tasks from the B/A-only gate; no HTTP.

Existing task bytes are retained when all pages are needed. Partial tasks are
selected from the exact image-only P2 input, with stable PDF IDs. A prepared
plan is reused after full identity validation, never silently regenerated.
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

from ocr_suite.core import engine as E, u_gate as G
from ocr_suite.core.scheduler import source_audit
from .u_tasks import validate_subset_tasks


def prepare(source_root, contract_path, request_plan, state_dir, output_dir):
    import pymupdf as fitz
    E.install_offline_guard()
    selected = E.prepare_modules(source_root)
    source_before = source_audit(source_root)
    contract = E.contract(contract_path)
    original = G.load_request_plan(request_plan)
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    tasks, reports, images = [], [], []
    for sg in contract["segments"]:
        gate, retained = G.plan_segment(sg, selected, original, out / "gates" / sg["tag"])
        reports.append(gate)
        wanted = set(gate["U_candidate_page_ids"])
        for original_task in retained:
            pairs = [(int(index), str(local)) for index, local in original_task["response_page_map"].items()
                     if original_task["page_map"][str(local)] in wanted]
            pairs.sort()
            if not pairs:
                continue
            label = G.json_hash({"original_input_sha256": original_task["input_sha256"],
                                 "selected_source_page_ids": [original_task["page_map"][q] for _, q in pairs],
                                 "policy": "ascending_original_task_page_order_v1"})[:16]
            rid = original_task["request_id"] + "_ascending_subset_" + label
            submitted = Path(original_task["pdf_path"])
            if len(pairs) != int(original_task["page_count"]):
                submitted = out / "pdf" / (rid + ".pdf")
                submitted.parent.mkdir(exist_ok=True)
                if not submitted.exists():
                    with fitz.open(original_task["pdf_path"]) as doc:
                        doc.select([index for index, _ in pairs])
                        doc.save(submitted, garbage=0, deflate=False, no_new_id=True)
            if submitted.stat().st_size > 35 * 1024 * 1024:
                raise ValueError("Prepared U subset exceeds collector PDF cap")
            request = copy.deepcopy(original_task)
            request.update(request_id=rid, original_task_id=original_task["request_id"],
                           original_input_sha256=original_task["input_sha256"],
                           pdf_path=str(submitted), input_sha256=E.sha(submitted),
                           page_count=len(pairs), page_map={q: original_task["page_map"][q] for _, q in pairs},
                           response_page_map={str(i): int(q) for i, (_, q) in enumerate(pairs)},
                           output_raw_part=str(out / "raw" / (rid + ".json")),
                           combined_output_raw=str(out / "merged" / (sg["tag"] + ".json")),
                           byte_size=submitted.stat().st_size,
                           selection_basis="B_A_only_necessary_condition_before_U_responses",
                           subset_policy="ascending_original_task_page_order_v1")
            tasks.append(request)
        _, audit = validate_subset_tasks(sg, gate, original, tasks)
        images.extend(audit)
    unique = {G.identity(r)[0]: r for r in tasks}
    ledger = E.read_json(Path(state_dir) / "ledger.json")
    maximum_new = sum(G.price_fen(r) for k, r in unique.items() if k not in ledger["requests"])
    unresolved = [k for k in unique if k in ledger["requests"] and ledger["requests"][k]["status"] != "success"]
    liability = sum(r.get("committed_fen", 0) + r.get("reserved_fen", 0) for r in ledger["requests"].values())
    if liability + maximum_new > 5000:
        raise ValueError("Same cumulative50CNY cap would be exceeded")
    plan = {"schema": 1, "policy": "ascending_original_task_page_order_v1",
            "contract_sha256": E.sha(contract_path), "original_request_plan_sha256": E.sha(request_plan),
            "selection_reads_U_or_reference": False, "requests": tasks}
    path = out / "request_plan.json"
    if path.exists() and E.read_json(path) != plan:
        raise ValueError("An existing prepared U plan changed; use a separate experiment directory")
    E.write_json(path, plan)
    E.write_json(out / "input_equivalence.json", {"status": "passed", "pages": images, "network_calls": 0})
    report = {"status": "ready" if not unresolved else "blocked_by_existing_unresolved_receipt",
              "plan_sha256": E.sha(path), "candidate_U_pages": len(images), "tasks": len(tasks),
              "cold_U_list_price_cny": sum(G.price_fen(r) for r in unique.values()) / 100,
              "maximum_new_call_list_price_cny": maximum_new / 100,
              "prior_cumulative_maximum_liability_cny": liability / 100,
              "maximum_cumulative_liability_cny": (liability + maximum_new) / 100,
              "unresolved_existing_keys": unresolved, "all_U_input_pages_equivalent": True,
              "gate_reads_U_or_reference": False, "network_calls": 0,
              "source_files_unchanged": source_audit(source_root) == source_before,
              "reports": reports}
    if not report["source_files_unchanged"]:
        raise ValueError("Frozen V2 source changed during U preparation")
    E.write_json(out / "preparation_report.json", report)
    print(json.dumps({k: v for k, v in report.items() if k != "reports"}, ensure_ascii=False))
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("source-root", "contract", "request-plan", "state-dir", "out"):
        p.add_argument("--" + name, required=True)
    args = p.parse_args()
    prepare(args.source_root, args.contract, args.request_plan, args.state_dir, args.out)


if __name__ == "__main__":
    main()
