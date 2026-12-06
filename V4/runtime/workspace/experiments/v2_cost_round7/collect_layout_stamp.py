"""Bounded ten-sheet native-layout seal research on the shared CNY60 ledger.

This does not certify recall or replace any production/portable result.
Only `collect` performs authorized paid submissions; no automatic resubmission.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import fcntl
import json
from pathlib import Path
import sys
import pymupdf as fitz

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from test_run.collect_baidu import Ledger, Collector, CollectionError, API_ROOT, atomic_json, checked_plan, request_identity, sha, charge_fen

OUT = ROOT / "test_run/v2_cost_round7/layout_stamp_B_v1"


class BoundedCollector(Collector):
    def post(self, endpoint, suffix, body):
        access_token = self.tokens.get()
        self.limiter.wait(endpoint)
        if self.stop.is_set() and not suffix.endswith("/query"):
            raise CollectionError("Batch stopped before a new paid POST; no automatic resubmission")
        try:
            response = self.session().post(API_ROOT + suffix, params={"access_token": access_token}, data=body,
                headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=self.http_timeout)
            response.raise_for_status()
            return response.json()
        except Exception as exc:
            # Avoid exception URLs, credentials and response text in logs.
            code = getattr(getattr(exc, "response", None), "status_code", None)
            raise CollectionError("HTTP result unconfirmed:" + type(exc).__name__ + (f" HTTP{code}" if code else "")) from None


def prepare(blueprints: Path):
    if (OUT / "plan.json").exists():
        raise ValueError("Use the existing frozen plan; never replace a submitted plan")
    blue = json.loads(blueprints.read_text())
    params = next(r["params"] for r in json.loads((ROOT / "test_run/request_plan.json").read_text())["requests"] if r["endpoint"] == "docparser_standard")
    rows = []
    for i, source in enumerate(blue["sheets"], 1):
        path = Path(source["pdf_path"]).resolve()
        assert path.is_relative_to(ROOT / "test_run/v2_cost_round7/mlx_layout_v1"), "Input must be the frozen local-layout native crop experiment"
        assert sha(path) == source["pdf_sha256"]
        with fitz.open(path) as doc:
            assert len(doc) == 1 and doc[0].rotation == 0
        rid = f"R7_LAYOUT_NATIVE_STAMP_MOSAIC_{i:03d}"
        rows.append({"request_id": rid, "file_id": rid, "page_id": rid,
            "kind": "docparser", "endpoint": "docparser_standard", "page_count": 1,
            "pdf_path": str(path), "input_sha256": source["pdf_sha256"],
            "page_map": {"1": rid}, "response_page_map": {"0": 1}, "params": params,
            "output_raw_part": str(OUT / "raw" / (rid + ".json")),
            "combined_output_raw": str(OUT / "combined" / (rid + ".json")),
            "layout_sheet_ref": source,
            "page_map_scope": "synthetic_canvas_only; source pages require separately hashed ROI inverse mapping"})
    assert len(rows) == 10 and sum(charge_fen(r)[0] for r in rows) == 50
    plan = {"schema": "r7-native-layout-seal-research-physical-plan:1.0", "requests": rows,
        "blueprint_ref": {"path": str(blueprints.resolve()), "sha256": sha(blueprints)},
        "new_maximum_CNY": "0.50", "recall_or_complete_quality_established": False,
        "all_unrecognized_pages_remain_unknown": True, "automatic_replacement_enabled": False,
        "collector_sha256": sha(__file__), "base_collector_sha256": sha(ROOT / "test_run/collect_baidu.py")}
    atomic_json(OUT / "plan.json", plan)
    checked_plan(OUT / "plan.json")
    atomic_json(OUT / "authorization.json", {"authorized": True, "plan_sha256": sha(OUT / "plan.json"),
        "user_scope": "多路线并行测试，最后进行最优方法整合；追加至60上限；继续严格：逐页不退步，关键字段、印章和表格都必须过关",
        "hard_cap_cny": 60, "this_bounded_batch_maximum_CNY": "0.50",
        "destination": "aip.baidubce.com", "same_previously_authorized167_source_materials": True,
        "scope": "Research only; source-native stamp crops, no full-task recall guarantee or automatic promotion"})
    print(json.dumps({"prepared_physical_requests": len(rows), "maximum_new_CNY": "0.50", "new_API_calls": 0}))


def collect():
    plan_path = OUT / "plan.json"
    plan = json.loads(plan_path.read_text())
    auth = json.loads((OUT / "authorization.json").read_text())
    assert auth["authorized"] and auth["hard_cap_cny"] == 60 and auth["plan_sha256"] == sha(plan_path)
    assert plan["collector_sha256"] == sha(__file__)
    assert plan["base_collector_sha256"] == sha(ROOT / "test_run/collect_baidu.py")
    assert sha(plan["blueprint_ref"]["path"]) == plan["blueprint_ref"]["sha256"]
    requests = checked_plan(plan_path)
    assert len(requests) == 10 and all(r["endpoint"] == "docparser_standard" and r["kind"] == "docparser" and r["page_count"] == 1 for r in requests)
    assert sum(charge_fen(r)[0] for r in requests) == 50
    assert len({request_identity(r)[0] for r in requests}) == 10
    for r in requests:
        assert r["params"] == {"detect_seal": "True", "recognize_seal": "True"}
        with fitz.open(r["pdf_path"]) as doc:
            assert len(doc) == 1 and doc[0].rotation == 0
    state = ROOT / "test_run/collection"
    assert (state / "ledger.json").is_file(), "No new accounting state permitted"
    with (state / "collector.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ledger = Ledger(state, 6000)
        old_records = json.loads(json.dumps(ledger.data["requests"]))
        before = ledger.totals()
        client = BoundedCollector(ledger, poll_seconds=2, poll_timeout=240, http_timeout=90)
        # Resolve the whole batch before any call; old unknown attempts never resubmit.
        for request in requests:
            key, identity = request_identity(request)
            old = ledger.get(key)
            if old and old["status"] != "success":
                raise ValueError("Existing non-success attempt retained; no automatic retry")
            if old:
                rec = client.load_receipt(key, identity)
                if not rec or rec["payload_sha256"] != old["response_sha256"]:
                    raise ValueError("Existing success must match the immutable ledger response SHA")
        with ledger.lock:
            new_fen = sum(charge_fen(r)[0] for r in requests if ledger.get(request_identity(r)[0]) is None)
            liability_fen = sum(r.get("committed_fen", 0) + r.get("reserved_fen", 0) for r in ledger.data["requests"].values())
            assert liability_fen + new_fen <= 6000, "Whole batch must fit before any submission"
        results = []

        def one(request):
            key, identity = request_identity(request)
            try:
                old = ledger.get(key)
                if old:
                    receipt = client.load_receipt(key, identity)
                    client.materialize(request, receipt)
                    return {"request_id": request["request_id"], "physical_key": key, "status": "immutable_existing_success_reuse"}
                result = client.process(request)
                result["physical_key"] = key
                if result["status"] != "success":
                    client.stop.set()
                return result
            except Exception as exc:
                client.stop.set()
                return {"request_id": request["request_id"], "physical_key": key, "status": "unexpected_worker_error", "error_type": type(exc).__name__}

        pool = ThreadPoolExecutor(max_workers=2)
        futures = []
        accounted = set()
        loop_error = None
        try:
            futures = [pool.submit(one, r) for r in requests]
            for future in as_completed(futures):
                if future.cancelled():
                    continue
                try:
                    result = future.result()
                except Exception as exc:
                    result = {"status": "unexpected_future_error", "error_type": type(exc).__name__}
                results.append(result)
                accounted.add(future)
                atomic_json(OUT / "collection.json", {"results": results, "shared_budget": ledger.totals(),
                    "batch_maximum_CNY": "0.50", "automatic_promotion": False})
                if result["status"] not in {"success", "immutable_existing_success_reuse"}:
                    client.stop.set()
                    for pending in futures:
                        if not pending.running():
                            pending.cancel()
        except Exception as exc:
            client.stop.set()
            loop_error = type(exc).__name__
        finally:
            if loop_error or client.stop.is_set():
                client.stop.set()
                for pending in futures:
                    if not pending.running():
                        pending.cancel()
            pool.shutdown(wait=True, cancel_futures=True)
        # Preserve all completed in-flight outcomes, including after a loop/write failure.
        for future in futures:
            if future.cancelled() or future in accounted:
                continue
            try:
                results.append(future.result())
            except Exception as exc:
                results.append({"status": "unexpected_future_error", "error_type": type(exc).__name__})
        assert all(ledger.data["requests"][k] == v for k, v in old_records.items()), "Old ledger records must remain immutable"
        atomic_json(OUT / "completion.json", {"status": "complete" if not loop_error and len(results) == 10 and all(r["status"] in {"success", "immutable_existing_success_reuse"} for r in results) else "stopped_without_automatic_retry",
            "before_budget": before, "after_budget": ledger.totals(), "results": results,
            "old_ledger_records_unchanged": True, "automatic_promotion": False, "loop_error_type": loop_error,
            "all167_quality_established": False, "provider_invoice_verified": False})
        print(json.dumps({"completed_attempts": len(results), "shared_budget": ledger.totals()}, ensure_ascii=False))
        if loop_error or len(results) != 10 or any(r["status"] not in {"success", "immutable_existing_success_reuse"} for r in results):
            raise RuntimeError("Stopped without resubmission")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["prepare", "collect"])
    p.add_argument("--blueprints", type=Path)
    args = p.parse_args()
    if args.action == "prepare":
        if args.blueprints is None:
            p.error("--blueprints required for prepare")
        prepare(args.blueprints)
    else:
        collect()
