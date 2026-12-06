"""Real-cache consumer-gate regression and negative tests; no new OCR."""
from __future__ import annotations
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ocr_suite.core import engine as E, u_gate as U
from ocr_suite.core.request_cache import LedgerReceiptCache, MissingReceipt, request_identity
from ocr_suite.rules import retry as gate

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "test_run/consolidation_20261125/rules"

COHORTS = {
    "original": ("test_run/pipeline_contract.json", "test_run/supplemental_full/api/request_plan.json"),
    "external": ("test_run/v2_round2/new_materials/pipeline_contract.json", "test_run/v2_round2/new_materials/supplemental/api/request_plan.json"),
    "holdout": ("test_run/v2_round3/holdout/materials/pipeline_contract.json", "test_run/v2_round3/holdout/materials/supplemental/api/request_plan.json"),
}


def fixture(cohort):
    source_contract, plan = COHORTS[cohort]
    old = ROOT / ("test_run/v2_round3/integrated_" + cohort)
    contract = E.contract(old / "execution_contract.json")
    original = E.contract(ROOT / source_contract)
    reports = {r["tag"]: r["retry_gate"] for r in E.read_json(old / "run_report.json")["reports"]}
    return old, contract, original, ROOT / plan, U.load_request_plan(ROOT / plan), reports


class RetryGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        E.install_offline_guard()
        cls.selected = E.prepare_modules(ROOT / "repo_fixed")
        OUT.mkdir(parents=True, exist_ok=True)

    def test_all48_segments_block_old_aggregates_and_skipped_receipts(self):
        forbidden, fixtures, blocked, expected_views = set(), {}, [], {}
        for cohort in COHORTS:
            data = fixture(cohort)
            fixtures[cohort] = data
            old, contract, original, plan, requests, reports = data
            for sg in contract["segments"]:
                for name in ("reread_retained.json", "reread_fusion_retained.json"):
                    expected_views[(cohort, sg["tag"], name)] = E.read_json(old / "intermediate" / sg["tag"] / "retry_gate" / name)
            for sg in original["segments"] + contract["segments"]:
                forbidden.update(Path(sg[k]).resolve() for k in ("reread_results", "fusion_reread_results") if sg.get(k))
            skip = {r for report in reports.values() for r in report["skipped_request_ids"]}
            for req in requests:
                if req["request_id"] not in skip:
                    continue
                key, _ = request_identity(req)
                forbidden.add((ROOT / "test_run/collection/responses" / (key + ".json")).resolve())
                for field in ("canonical_raw_output", "api_raw_output"):
                    if req.get(field):
                        forbidden.add(Path(req[field]).resolve())
        old_open = Path.open
        def guarded(path, *args, **kwargs):
            mode = args[0] if args else kwargs.get("mode", "r")
            if "r" in mode and path.resolve() in forbidden:
                blocked.append(str(path))
                raise AssertionError("Old aggregate or skipped reread response opened")
            return old_open(path, *args, **kwargs)
        compared, pages, skipped = [], 0, 0
        with patch.object(Path, "open", guarded):
            for cohort, data in fixtures.items():
                old, contract, original, plan, requests, reports = data
                for sg in contract["segments"]:
                    work = OUT / "materialization" / cohort / sg["tag"]
                    staged, report = gate.apply_to_segment(sg, work, self.selected, requests,
                        state_dir=ROOT / "test_run/collection", api_plan_path=plan)
                    self.assertEqual(report, reports[sg["tag"]])
                    historical = old / "intermediate" / sg["tag"] / "retry_gate"
                    for name in ("reread_retained.json", "reread_fusion_retained.json"):
                        actual = E.read_json(work / name)
                        expected = copy.deepcopy(expected_views[(cohort, sg["tag"], name)])
                        # These fields are provenance pointers/hashes of the
                        # containing view; actual thresholds and units are exact.
                        actual.pop("_pre_response_consumer_gate", None)
                        expected.pop("_pre_response_consumer_gate", None)
                        actual.pop("_source_sha256", None)
                        expected.pop("_source_sha256", None)
                        self.assertEqual(actual, expected)
                    self.assertFalse(report["skipped_reread_receipts_opened"])
                    self.assertFalse(report["old_reread_aggregate_opened"])
                    self.assertFalse(report["selection_reads_reread_response"])
                    self.assertFalse(report["selection_reads_vertical_response"])
                    self.assertFalse(report["selection_reads_reference"])
                    self.assertEqual(report["vertical_requests_dropped"], 0)
                    self.assertEqual(report["coverage_requests_dropped"], 0)
                    compared.append(cohort + ":" + sg["tag"])
                    pages += len(sg["page_map"])
                    skipped += len(report["skipped_request_ids"])
        self.assertFalse(blocked)
        self.assertEqual(len(compared), 48)
        self.assertEqual(pages, 167)
        E.write_json(OUT / "retry_materialization.json", {
            "status": "passed", "segments": len(compared), "pages": pages,
            "compared_segments": compared, "skipped_requests": skipped,
            "forbidden_response_paths": len(forbidden), "forbidden_paths_opened": blocked,
            "gate_reports_equal_historical_R3": True,
            "retained_units_and_thresholds_exact_historical_R3": True,
            "only_differences": ["output provenance pointer", "hash of containing reread view"],
            "network_calls": 0})

    def test_missing_retained_receipt_fails(self):
        old, contract, original, plan, requests, reports = fixture("original")
        sg = contract["segments"][0]
        skip = set(reports[sg["tag"]]["skipped_request_ids"])
        target = next(r for r in requests if r.get("segment") == sg["tag"] and r["kind"] == "reread" and r["request_id"] not in skip)
        original_get = LedgerReceiptCache.get_request
        def missing(cache, request, **kwargs):
            if request["request_id"] == target["request_id"]:
                raise MissingReceipt("synthetic missing retained receipt")
            return original_get(cache, request, **kwargs)
        with patch.object(LedgerReceiptCache, "get_request", missing):
            with self.assertRaises(MissingReceipt):
                gate.apply_to_segment(sg, OUT / "missing_retained", self.selected, requests,
                    state_dir=ROOT / "test_run/collection", api_plan_path=plan)

    def test_explicit_collection_and_plan_paths_required(self):
        mock_report = {"skipped_local_pages": []}
        with patch.object(gate, "plan_segment", return_value=mock_report):
            with self.assertRaisesRegex(ValueError, "Explicit api_plan_path and state_dir"):
                gate.apply_to_segment({}, OUT / "missing_paths", self.selected)

    def test_relative_source_plan_is_resolved_against_api_plan_directory(self):
        old, contract, original, plan, requests, reports = fixture("holdout")
        sg = contract["segments"][0]
        api = E.read_json(plan)
        source = Path(api["source_plan"])
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            relative_source = folder / "crop_source.json"
            relative_source.write_bytes(source.read_bytes())
            moved = {**api, "source_plan": relative_source.name}
            moved_plan = folder / "api_plan.json"
            E.write_json(moved_plan, moved)
            _, report = gate.apply_to_segment(sg, OUT / "relative_source_plan", self.selected, requests,
                state_dir=ROOT / "test_run/collection", api_plan_path=moved_plan)
            self.assertEqual(report, reports[sg["tag"]])

    def test_modified_crop_source_plan_fails_hash_check(self):
        old, contract, original, plan, requests, reports = fixture("holdout")
        sg = contract["segments"][0]
        api = E.read_json(plan)
        source = Path(api["source_plan"])
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            broken = folder / "changed_crop_source.json"
            broken.write_bytes(source.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "Original crop/mapping plan changed"):
                gate.apply_to_segment(sg, OUT / "wrong_source_plan", self.selected, requests,
                    state_dir=ROOT / "test_run/collection", api_plan_path=plan, source_plan=broken)


if __name__ == "__main__":
    unittest.main()
