"""Reconcile frozen request plans and cumulative ledger without calling APIs.

The ledger records modeled list-price reservations/commitments, not a vendor
invoice. Cold workflow prices and this experiment's new paid requests are
reported independently; cached replay is never reported as free cold OCR.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
R3 = ROOT / "test_run/v2_round3"
PRICES_FEN = {"accurate": 4, "general": 1, "docparser_standard": 5, "docparser_unlimited": 2}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def identity(row):
    body = {"input_sha256": row["input_sha256"], "endpoint": row["endpoint"],
            "params": {str(k): str(v) for k, v in row.get("params", {}).items()}}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def units(row):
    return int(row["page_count"]) if row["kind"] == "docparser" else 1


def fen(row):
    return PRICES_FEN[row["endpoint"]] * units(row)


def cost(rows):
    unique = {}
    for row in rows:
        key = identity(row)
        if key in unique:
            assert fen(unique[key]) == fen(row)
        unique.setdefault(key, row)
    endpoints = defaultdict(lambda: {"requests": 0, "units": 0, "fee_fen": 0})
    for row in unique.values():
        e = endpoints[row["endpoint"]]
        e["requests"] += 1; e["units"] += units(row); e["fee_fen"] += fen(row)
    return {"logical_requests": len(rows), "unique_request_keys": len(unique),
            "without_global_exact_cache_fen": sum(fen(r) for r in rows),
            "with_global_exact_cache_fen": sum(fen(r) for r in unique.values()),
            "endpoints": dict(endpoints), "unique_keys": sorted(unique)}


def audit(output, runs_root):
    runs_root = Path(runs_root).resolve()
    frozen = load(ROOT / "test_run/consolidation_20261125/acceptance/input_freeze.json")
    for path, expected in frozen["files"].items():
        assert sha(path) == expected, path
    accepted_cost = load(R3 / "acceptance/cost_audit_v1.json")
    submitted = {}
    identity_comparisons = 0
    from ocr_suite.core.request_cache import request_identity
    ledger_path = ROOT / "test_run/collection/ledger.json"
    ledger_sha = sha(ledger_path)
    ledger = load(ledger_path)
    requests = ledger["requests"]
    committed = sum(r.get("committed_fen", 0) for r in requests.values())
    reserved = sum(r.get("reserved_fen", 0) for r in requests.values())
    assert committed == 3865 and reserved == 1 and ledger["cap_fen"] == 5000
    for key, row in requests.items():
        assert row["key"] == key
        if row["status"] == "unknown_interrupted":
            # Preserve the earlier uncertain attempt reservation as a separate
            # attempt record; it is not a second successful cache identity.
            assert key == identity(row) + ":interrupted_attempt_1"
        else:
            assert key == identity(row)
        assert row["cost_fen"] == PRICES_FEN[row["endpoint"]] * row["units"]
        if row["status"] == "success":
            assert row["committed_fen"] == row["cost_fen"] and row["reserved_fen"] == 0
    result = {"status": "passed", "frozen_utc": datetime.now(timezone.utc).isoformat(),
              "scorer_sha256": sha(__file__), "ledger_sha256": ledger_sha,
              "prices_fen": PRICES_FEN, "ledger": {
                  "cap_fen": ledger["cap_fen"], "committed_fen": committed, "unresolved_reserved_fen": reserved,
                  "maximum_exposure_fen": committed + reserved, "remaining_cap_fen": ledger["cap_fen"] - committed - reserved,
                  "statuses": dict(Counter(r["status"] for r in requests.values()))}, "cohorts": {},
              "account_invoice_verified": False, "new_OCR_calls_by_audit": 0,
              "scope": "Frozen public list-price model; excludes local electricity/hardware/labor and free/prepaid offsets; does not claim account invoice or production sample mix."}
    final_all, baseline_all, source_sets = [], [], {}
    for name in ("original", "external", "holdout"):
        directory = runs_root / name
        config, report, schedule = (load(directory / filename) for filename in ("worker_config.json", "run_report.json", "request_schedule.json"))
        for path, digest in report["input_sha256"].items():
            assert sha(path) == digest
        base = load(config["request_plan"])["requests"]
        supplemental = load(config["supplemental_plan"])["requests"]
        subset = load(config["u_plan"])["requests"]
        ids = set(schedule["request_ids"])
        byid = {r["request_id"]: r for r in base + supplemental + subset}
        selected = [byid[rid] for rid in schedule["request_ids"]]
        assert len(ids) == len(selected)
        calculated, baseline = cost(selected), cost(base + supplemental)
        accepted_schedule = load(R3 / f"integrated_{name}/request_schedule.json")
        assert schedule["request_key_sha256s"] == accepted_schedule["request_key_sha256s"]
        assert set(schedule["request_ids"]) == set(accepted_schedule["request_ids"])
        for request in base + supplemental + subset:
            actual_key, _ = request_identity(request)
            assert actual_key == identity(request)
            identity_comparisons += 1
            path = Path(request.get("image_path") or request.get("pdf_path") or "")
            assert path.is_file(), f"Missing exact submitted bytes:{path}"
            submitted.setdefault(str(path.resolve()), sha(path))
            assert submitted[str(path.resolve())] == request["input_sha256"], str(path)
        for key in calculated["unique_keys"]:
            assert requests[key]["status"] == "success"
        assert calculated == accepted_cost["cohorts"][name]["candidate"]
        assert report["external_OCR_calls"] == 0
        assert calculated["unique_keys"] == schedule["request_key_sha256s"]
        assert calculated["unique_request_keys"] == schedule["unique_request_keys"]
        assert calculated["with_global_exact_cache_fen"] == round(schedule["cold_list_price_cny"] * 100)
        assert calculated["without_global_exact_cache_fen"] == round(schedule["cold_no_global_cache_cny"] * 100)
        assert {k: v["fee_fen"] for k,v in calculated["endpoints"].items()} == {k: v["fee_fen"] for k,v in schedule["endpoint_costs"].items()}
        manifest_path = Path(load(config["contract"])["manifest_path"])
        manifest = load(manifest_path)
        count = len(manifest)
        def source_path(row):
            path = Path(row["source_path"])
            return path if path.is_absolute() else manifest_path.parent / path
        source_sets[name] = {sha(source_path(r)) for r in manifest}
        for r in manifest:
            if r.get("source_sha256"):
                assert sha(source_path(r)) == r["source_sha256"]
        row = {"pages": count, "baseline": baseline, "candidate": calculated,
               "saving_fen_same_no_global_cache_scope": baseline["without_global_exact_cache_fen"] - calculated["without_global_exact_cache_fen"],
               "candidate_cny_per1000_pages_no_global_cache": calculated["without_global_exact_cache_fen"] * 10 / count,
               "baseline_cny_per1000_pages_no_global_cache": baseline["without_global_exact_cache_fen"] * 10 / count,
               "actual_new_OCR_calls_for_candidate_replay": report["external_OCR_calls"],
               "schedule_sha256": sha(directory / "request_schedule.json")}
        if name == "holdout":
            paidkeys = baseline["unique_keys"]
            assert all(requests[k]["status"] == "success" for k in paidkeys)
            row["new_baseline_collection"] = {
                "successful_unique_keys": len(paidkeys),
                "committed_fen": sum(requests[k]["committed_fen"] for k in paidkeys),
                "cost_fen": sum(requests[k]["cost_fen"] for k in paidkeys),
                "unresolved_fen": sum(requests[k]["reserved_fen"] for k in paidkeys)}
            assert row["new_baseline_collection"]["committed_fen"] == 265
        result["cohorts"][name] = row
        baseline_all.extend(base + supplemental); final_all.extend(selected)
    result["all167"] = {"baseline": cost(baseline_all), "candidate": cost(final_all)}
    result["source_disjointness"] = {"new_unique_source_files": len(source_sets["holdout"]),
                                    "new_vs_original_source_sha_overlap": len(source_sets["holdout"] & source_sets["original"]),
                                    "new_vs_external_source_sha_overlap": len(source_sets["holdout"] & source_sets["external"])}
    assert result["source_disjointness"]["new_unique_source_files"] == 12
    assert result["source_disjointness"]["new_vs_original_source_sha_overlap"] == 0
    assert result["source_disjointness"]["new_vs_external_source_sha_overlap"] == 0
    result["all167_request_identity_keys_exact_accepted_r3"] = result["all167"]["candidate"] == accepted_cost["all167"]["candidate"]
    assert result["all167_request_identity_keys_exact_accepted_r3"]
    result["submitted_byte_files_verified"] = len(submitted)
    result["request_identity_comparisons_with_stable_package"] = identity_comparisons
    result["submitted_byte_manifest"] = submitted
    result["ledger_delta_fen"] = 0
    result["new_paid_OCR_calls_this_consolidation"] = 0
    for path, expected in frozen["files"].items():
        assert sha(path) == expected, path
    assert sha(ledger_path) == ledger_sha
    output = Path(output);output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps({"status": result["status"], "ledger": result["ledger"], "cohorts": {
        k: {"baseline_cny_no_global": v["baseline"]["without_global_exact_cache_fen"] / 100,
            "candidate_cny_no_global": v["candidate"]["without_global_exact_cache_fen"] / 100,
            "candidate_cny_global": v["candidate"]["with_global_exact_cache_fen"] / 100} for k,v in result["cohorts"].items()},
                      "source_disjointness": result["source_disjointness"]}, ensure_ascii=False))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__);parser.add_argument("--out", required=True)
    parser.add_argument("--runs-root", required=True)
    args = parser.parse_args()
    audit(args.out, args.runs_root)
