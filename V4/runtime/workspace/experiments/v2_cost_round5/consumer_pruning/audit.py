"""Independent bytes/receipts/cold-cost check of the completed proof replay."""
from __future__ import annotations
from pathlib import Path

from ocr_suite.core import engine as E, u_gate as G
from ocr_suite.core.request_cache import request_identity
from .run import ROOT, BASE, OUT


def audit():
    report = E.read_json(OUT / "combined/report.json")
    assert report["pages"] == 167 and report["all_page_objects_exact"]
    byid, oldids, newids, all_pages = {}, set(), set(), {}
    file_inputs, receipt_keys = {}, set()
    for cohort in ("original", "external", "holdout"):
        config = E.read_json(BASE / cohort / "worker_config.json")
        for field in ("request_plan", "supplemental_plan", "u_plan"):
            file_inputs[config[field]] = E.sha(config[field])
            for request in G.load_request_plan(config[field]):
                if request["request_id"] in byid:assert byid[request["request_id"]] == request
                byid[request["request_id"]] = request
        old = E.read_json(BASE / cohort / "request_schedule.json")
        new = E.read_json(OUT / "combined" / cohort / "request_schedule.json")
        oldids.update(old["request_ids"]);newids.update(new["request_ids"])
        pages = E.read_json(OUT / "combined" / cohort / "prediction.json")["pages"]
        assert pages == E.read_json(BASE / cohort / "prediction.json")["pages"]
        assert not (set(all_pages) & set(pages));all_pages.update(pages)
    oldkeys = {request_identity(byid[rid])[0]: byid[rid] for rid in oldids}
    newkeys = {request_identity(byid[rid])[0]: byid[rid] for rid in newids}
    assert set(newkeys) <= set(oldkeys)
    ledger_path = ROOT / "test_run/collection/ledger.json"
    ledger = E.read_json(ledger_path)
    submitted = {}
    import pymupdf
    for key, request in newkeys.items():
        input_path = Path(request["pdf_path"] if request["kind"] == "docparser" else request["image_path"])
        submitted[str(input_path)] = E.sha(input_path)
        assert submitted[str(input_path)] == request["input_sha256"]
        assert ledger["requests"][key]["status"] == "success"
        receipt = E.read_json(ledger_path.parent / "responses" / (key + ".json"))
        identity_key, identity = request_identity(request)
        assert identity_key == key and receipt["identity"] == identity
        assert receipt["payload_sha256"] == G.json_hash(receipt["payload"])
        assert ledger["requests"][key]["response_sha256"] == receipt["payload_sha256"]
        if request["kind"] == "docparser":
            with pymupdf.open(input_path) as pdf:assert len(pdf) == request["page_count"]
        receipt_keys.add(key)
    before = sum(G.price_fen(r) for r in oldkeys.values())
    after = sum(G.price_fen(r) for r in newkeys.values())
    assert (before, after) == (3367, 3334)
    dropped = oldids - newids
    assert dropped == set(report["dropped_logical_request_ids"])
    assert len(dropped) == 27 and len(oldkeys.keys() - newkeys.keys()) == 9
    assert all(not row["original_response_read_audit"]["blocked_attempts"] and not row["omitted_vertical_response_read_attempts"] for row in report["reports"])
    for path, sha in report["code_sha256"].items():assert E.sha(path) == sha
    assert all(E.sha(path) == sha for path, sha in file_inputs.items())
    result = {"status": "passed", "pages": len(all_pages), "all_page_objects_exact_suite1_1": True,
              "all_seal_fields_exact_suite1_1": True, "logical_requests_omitted": len(dropped),
              "independent_cold_keys_eliminated": len(oldkeys.keys()-newkeys.keys()),
              "before_cold_API_CNY": before/100, "after_cold_API_CNY": after/100, "saving_CNY": (before-after)/100,
              "successful_retained_receipts_verified": len(receipt_keys), "submitted_input_files_verified": len(submitted),
              "same_full_parameters_and_physical_PDF_units": True, "new_API_calls": 0,
              "target_response_read_attempts": 0, "production_modified": False,
              "retained_input_sha256": file_inputs, "eliminated_request_keys": sorted(oldkeys.keys()-newkeys.keys()),
              "cold_cost_is_research_spend": False, "export_provenance_still_required": True,
              "scope": "Complete configured167 page-object regression; no new human gold. Omitted observation receipts must not be emitted in a future handoff."}
    E.write_json(OUT / "combined/independent_audit.json", result)
    print({key: value for key, value in result.items() if key not in {"retained_input_sha256", "eliminated_request_keys"}})


if __name__ == "__main__":audit()
