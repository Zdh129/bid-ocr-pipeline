"""Verify new unified exports against frozen R3, with real consumer negatives."""
from __future__ import annotations

import argparse
import copy
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile

from ocr_suite.export import handoff as H
from .check_handoff import run as check_source_pages

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "test_run/consolidation_20261125/export"


def normalize_run_paths(value, run_root):
    """Only a new run's own paths differ; source/input paths stay exact."""
    if isinstance(value, dict):
        return {k: normalize_run_paths(v, run_root) for k, v in value.items()}
    if isinstance(value, list):
        return [normalize_run_paths(v, run_root) for v in value]
    if isinstance(value, str) and value.startswith(str(run_root) + "/"):
        suffix = value[len(str(run_root)) + 1:]
        # The frozen ad-hoc trace and unified exporter use these two directory
        # names for the same traced stage. Content equivalence is verified below.
        for prefix in ("table_trace/", "handoff_quality_trace/"):
            if suffix.startswith(prefix):
                suffix = "<QUALITY_TRACE>/" + suffix[len(prefix):]
        return "<RUN>/" + suffix
    return value


def normalize_verified_hashes(value, mapping):
    if isinstance(value, dict):
        return {k: normalize_verified_hashes(v, mapping) for k, v in value.items()}
    if isinstance(value, list):
        return [normalize_verified_hashes(v, mapping) for v in value]
    if isinstance(value, str) and value in mapping:
        return mapping[value]
    return value


def verify_rebound_refs(old, current, old_root, current_root, hash_mapping, verified):
    """A changed provenance hash is accepted only after reading both files.

    Retained reread JSON contains its run's gate path; its fusion view also
    binds the first file's hash. Verify the dependency in that order. New trace
    locations are similarly read and compared, not blindly stripped.
    """
    pairs = [(a["source_file"], b["source_file"])
             for a, b in zip(old["supplemental_evidence"], current["supplemental_evidence"])]
    pairs += [(a["trace_evidence"], b["trace_evidence"])
              for a, b in zip(old["unresolved_table_mappings"], current["unresolved_table_mappings"])]
    for before, after in pairs:
        if before == after:
            continue
        a, b = Path(before["path"]), Path(after["path"])
        if not (a.is_relative_to(old_root) and b.is_relative_to(current_root)):
            raise AssertionError("A changed original input reference is not a run-local derived file")
        key = (str(a), str(b))
        if key in verified:
            continue
        if H._sha(a) != before["sha256"] or H._sha(b) != after["sha256"]:
            raise AssertionError("Rebound provenance hash does not match actual file bytes")
        left = normalize_verified_hashes(normalize_run_paths(H._load(a), old_root), hash_mapping)
        right = normalize_verified_hashes(normalize_run_paths(H._load(b), current_root), hash_mapping)
        if left != right:
            raise AssertionError("Rebound provenance file differs beyond verified run-local dependencies: " + str(a))
        token = "<VERIFIED_DERIVED_FILE_" + str(len(verified)) + ">"
        hash_mapping[before["sha256"]] = token
        hash_mapping[after["sha256"]] = token
        verified[key] = {"old": before, "new": after,
                         "actual_file_hashes_verified": True, "payloads_equal_after_run_path_and_proven_dependency_normalization": True}


def run(run_root):
    checks, comparisons = [], []
    root = Path(run_root).resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    def ok(name, condition):
        if not condition:
            raise AssertionError(name)
        checks.append({"name": name, "passed": True})
    def rejects(name, fn):
        try:
            fn()
        except ValueError:
            checks.append({"name": name, "passed": True})
        else:
            raise AssertionError(name)
    manifests = {"original": ROOT / "test_materials/page_manifest.json",
                 "external": ROOT / "test_run/v2_round2/new_materials/page_manifest.json",
                 "holdout": ROOT / "test_run/v2_round3/holdout/materials/page_manifest.json"}
    compare_fields = ["page_id", "source_sha256", "source_file_id", "source_file",
                      "source_page", "execution_source_page", "original_source", "source_extraction",
                      "final_text", "sections", "seal_text", "tables", "derived_tables",
                      "unresolved_table_mappings", "canonical_image", "ocr_observations", "supplemental_evidence"]
    total = 0
    for cohort in ("original", "external", "holdout"):
        new = root / cohort
        frozen = ROOT / ("test_run/v2_round3/integrated_" + cohort)
        current = {r["page_id"]: r for r in H.iter_round3_pages(new / "handoff/round3_index.json")}
        old = {r["page_id"]: r for r in H.iter_round3_pages(frozen / "handoff/round3_index.json")}
        ok(cohort + "_page_identity_exact_R3", set(current) == set(old))
        differences, hash_mapping, verified = [], {}, {}
        for pid, record in current.items():
            verify_rebound_refs(old[pid], record, frozen, new, hash_mapping, verified)
        for pid, record in current.items():
            for field in compare_fields:
                expected = normalize_verified_hashes(normalize_run_paths(old[pid].get(field), frozen), hash_mapping)
                actual = normalize_verified_hashes(normalize_run_paths(record.get(field), new), hash_mapping)
                if expected != actual:
                    differences.append({"page_id": pid, "field": field})
        comparisons.append({"cohort": cohort, "pages": len(current), "differences": differences,
                            "run_local_rebound_reference_pairs_verified": list(verified.values())})
        ok(cohort + "_all_source_text_cells_geometry_pages_exact_R3", not differences)
        report = check_source_pages(new / "handoff", new / "prediction.json", manifests[cohort],
                                    new / "execution_contract.json", OUT / (cohort + "_source_page_negatives.json"),
                                    None if cohort == "original" else manifests[cohort].parent / "source_extraction.json")
        ok(cohort + "_source_page_and_binding_negative_checks", report["passed"])
        total += len(current)
    ok("all167_pages_preserved", total == 167)
    original = root / "holdout/handoff"
    # Physical relocation excludes package source code and original API/source
    # files; the portable reader must still read its complete stored output.
    with tempfile.TemporaryDirectory(dir=OUT, prefix="portable_") as temporary:
        target = Path(temporary) / "handoff"
        shutil.copytree(original, target, ignore=shutil.ignore_patterns("__pycache__"))
        code = target / "round3_reader.py"
        spec = importlib.util.spec_from_file_location("_relocated_suite_portable_reader", code)
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        relocated = list(module.iter_round3_pages(target / "round3_index.json"))
        expected = H._load(root / "holdout/prediction.json")["pages"]
        ok("physically_relocated_standard_library_reader12_exact_text", len(relocated) == 12 and all(r["final_text"] == expected[r["page_id"]]["text"] for r in relocated))
        index = H._load(target / "round3_index.json")
        views_original = H._load(target / "quality_views.json")
        changed = copy.deepcopy(views_original)
        next(iter(changed["pages"].values()))["display_text"] += "unobserved tamper"
        H._write(target / "quality_views.json", changed)
        rejects("portable_changed_quality_hash_rejected", lambda: list(module.iter_round3_pages(target / "round3_index.json")))
        index["quality_views"]["sha256"] = H._sha(target / "quality_views.json")
        H._write(target / "round3_index.json", index)
        rejects("portable_tampered_display_with_rebound_hash_rejected", lambda: list(module.iter_round3_pages(target / "round3_index.json")))
        changed = copy.deepcopy(views_original)
        next(iter(changed["pages"].values()))["source_sha256"] = "0" * 64
        H._write(target / "quality_views.json", changed)
        index["quality_views"]["sha256"] = H._sha(target / "quality_views.json")
        H._write(target / "round3_index.json", index)
        rejects("portable_cross_source_view_with_rebound_hash_rejected", lambda: list(module.iter_round3_pages(target / "round3_index.json")))
    report = {"status": "passed", "pages": total, "checks": checks, "comparisons": comparisons,
              "source_and_execution_pages_separate": True, "R3_frozen_inputs_modified": False,
              "API_calls": 0, "scope": "Consolidation equivalence, consumer integrity and portable output; no new recognition accuracy claim"}
    H._write(OUT / "new_export_acceptance.json", report)
    print(json.dumps({k: v for k, v in report.items() if k not in {"checks", "comparisons"}}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", default=str(ROOT / "test_run/consolidation_20261125/runs"))
    run(parser.parse_args().run_root)
