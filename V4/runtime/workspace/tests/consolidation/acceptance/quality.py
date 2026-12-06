"""Independent frozen-input acceptance. No OCR/network or reference writes.

Full-page scoring delegates to the original score.py, never removes disagreeing
regions from predictions, and excludes every incomplete reference scope.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import socket
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
OLD = ROOT / "test_run/reference"
R2 = ROOT / "test_run/v2_round2"
R3 = ROOT / "test_run/v2_round3"
OFFICIAL = ROOT / "repo_fixed/src/baidu_ocr/score.py"
COUNTS = ("ref_chars", "pred_chars", "matches", "deletions", "substitutions", "insertions")
COHORTS = {
    "original": {"baseline": ROOT / "test_run/predictions/V2.1.json", "manifest": ROOT / "test_materials/page_manifest.json",
                 "baseline_sha": "53667d2985dfe8cdbcb9de942c8c03393b6c75e445d4a6d72e09be117ede8ecf"},
    "external": {"baseline": R2 / "new_materials/baseline/V2.1.json", "manifest": R2 / "new_materials/page_manifest.json",
                 "baseline_sha": "97a8ba55e0ab76e7990db07769da66fb12fffd72422fff94df2ef67a32b3f543"},
    "holdout": {"baseline": R3 / "holdout/materials/baseline/V2.1.json", "manifest": R3 / "holdout/materials/page_manifest.json",
                "baseline_sha": "b043e329128c79d5bd8c4e4ec2f03c43440375eda5dcc4f61817ca6564cd506f"},
}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)


def imported(path, label):
    spec = importlib.util.spec_from_file_location(label, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def aggregate(rows):
    out = {k: sum(row[k] for row in rows) for k in COUNTS}
    assert out["matches"] + out["deletions"] + out["substitutions"] == out["ref_chars"]
    assert out["matches"] + out["substitutions"] + out["insertions"] == out["pred_chars"]
    n = out["ref_chars"]
    return {**out, "pages": len(rows), "readout": out["matches"] / n if n else None,
            "CER": sum(out[k] for k in ("deletions", "substitutions", "insertions")) / n if n else None}


def contains_value(haystack, value):
    # Same R2 critical-value normalization; do not merge identifiers by removing
    # outside whitespace before applying ASCII boundary checks.
    value = "".join(c for c in unicodedata.normalize("NFKC", value) if not c.isspace())
    assert value
    pattern = r"\s*".join(re.escape(c) for c in value)
    if value[0].isascii() and value[0].isalnum():
        pattern = r"(?<![0-9A-Za-z])" + pattern
    if value[-1].isascii() and value[-1].isalnum():
        pattern += r"(?![0-9A-Za-z])"
    return re.search(pattern, unicodedata.normalize("NFKC", haystack)) is not None


def needles(field):
    if field["status"] == "multiple_visible_values":
        return [v["value"] for v in field["visible_values"]]
    value = field["value"]
    if isinstance(value, str):
        return [value]
    if set(value) == {"start_date", "end_date"}:
        return ["{}年{}月{}日".format(*value[k].split("-")) for k in ("start_date", "end_date")]
    if set(value) == {"parameter_name", "parallel", "series", "adjustable"}:
        return [value["parameter_name"], value["parallel"], value["series"], "可调"]
    raise ValueError("Unsupported structured keyfield: no automatic guess")


def score_keyfields(references, pages, reviewed, manifest, *, fresh):
    details = []
    source_map = {r.get("source_selection_id"): pid for pid, r in manifest.items()}
    for reference in references["pages"]:
        pid = reference["page_id"] if fresh else source_map[reference["external_page_id"]]
        if fresh:
            assert reference["source_raster_sha256"] == manifest[pid]["raster_sha256"]
        else:
            assert reference["source_sha256"] == manifest[pid]["source_sha256"]
            assert reference["source_page_number"] == manifest[pid]["original_page_number"]
        text = reviewed.prediction_text(pages[pid], "all_visible_text")
        for index, field in enumerate(reference["fields"], 1):
            expected = needles(field) if fresh else [field["expected_value"]]
            matches = [contains_value(text, value) for value in expected]
            details.append({"page_id": pid, "field_id": field.get("field_id", f"{reference['external_page_id']}_K{index:02d}"),
                            "label": field.get("label", field.get("field_name")), "expected_values": expected,
                            "individual_value_presence": matches, "all_values_present": all(matches),
                            "multiple_source_values_require_conflict": field.get("status") == "multiple_visible_values",
                            "reference_uncertainty": field.get("unicode_or_case_uncertainty")})
    return {"metric": "same_page_strict_critical_value_presence_only", "fields": len(details),
            "matched": sum(r["all_values_present"] for r in details),
            "key_value_pairing_accuracy": None, "table_cell_accuracy": None,
            "semantic_conflict_handling_accuracy": None,
            "without_preflagged_typographic_uncertainty": {
                "fields": sum(not r["reference_uncertainty"] for r in details),
                "matched": sum(r["all_values_present"] for r in details if not r["reference_uncertainty"])},
            "details": details, "limitation": "Presence does not prove field association or conflict abstention; N08 must retain both visible models and request resolution."}


def source_check(reference, manifest_path, manifest):
    source = manifest[reference["page_id"]]
    assert reference["source_raster_sha256"] == source["raster_sha256"]
    path = Path(source["raster_path"])
    if not path.is_absolute():
        path = manifest_path.parent / path
    assert digest(path) == source["raster_sha256"]


def run(output, runs_root):
    def denied(*args, **kwargs):
        raise RuntimeError("Independent acceptance is offline")
    socket.create_connection = denied
    socket.socket.connect = denied
    output = Path(output)
    runs_root = Path(runs_root).resolve()
    consolidation_freeze = load(ROOT / "test_run/consolidation_20261125/acceptance/input_freeze.json")
    for path, expected in consolidation_freeze["files"].items():
        assert digest(path) == expected, path
    assert not output.exists(), "Use a new output directory for each immutable run"
    fresh_freeze = R3 / "blind_reference/reference_frozen.json"
    assert digest(fresh_freeze) == "ebbbb77d9f2fe2b1a4a11dc30815e9f8239f74d7b323ce9e6893dcc65c30eba0"
    r3freeze = load(fresh_freeze)
    for item in r3freeze["files"]:
        assert digest(item["path"]) == item["sha256"], item["path"]
    old_freeze = load(ROOT / "test_run/scores/reviewed_20261124_utf8_corrected_v2.freeze.json")
    for path, expected in {**old_freeze["references"], **old_freeze["selections"]}.items():
        assert digest(path) == expected, path
    assert digest(OFFICIAL) == old_freeze["official_score_module"]["sha256"]
    r2freeze = load(R2 / "fullpage_reference/reference_frozen.json")
    for item in r2freeze["references"]:
        assert digest(R2 / "fullpage_reference" / item["path"]) == item["sha256"]
    keyr2_path = R2 / "context_holdout/keyfields_model_silver_frozen.json"
    assert digest(keyr2_path) == load(R2 / "context_holdout/keyfields_reference_freeze.json")["sha256"]
    frozen_inputs = {"frozen_at_utc": datetime.now(timezone.utc).isoformat(), "scorer_sha256": digest(__file__),
                     "official_score_sha256": digest(OFFICIAL), "human_gold_pages": 0,
                     "reference_freeze_sha256": {str(fresh_freeze): digest(fresh_freeze)}, "predictions": {}}
    for name, cohort in COHORTS.items():
        assert digest(cohort["baseline"]) == cohort["baseline_sha"]
        cohort["accepted_r3"] = R3 / f"integrated_{name}/prediction.json"
        cohort["candidate"] = runs_root / name / "prediction.json"
        frozen_inputs["predictions"][name] = {label: {"path": str(cohort[label]), "sha256": digest(cohort[label])}
                                                   for label in ("baseline", "accepted_r3", "candidate")}
    write_new(output / "input_freeze.json", frozen_inputs)
    official = imported(OFFICIAL, "original_frozen_score")
    reviewed = imported(ROOT / "test_run/score_reviewed_samples.py", "reviewed_scope_rules")
    result = {"truth_kind": "independent_model_visual_silver", "human_gold_pages": 0, "network_calls": 0,
              "normalization": "Original score.py NFKC, ignore whitespace, preserve punctuation and reading order",
              "aggregation": "Sum M,D,S,I then divide by total reference characters; no average of page percentages",
              "scope_warning": "Prior model silver regression scopes only. Consolidation creates no new independent blind evidence and cannot establish167-page accuracy.",
              "cohorts": {}, "per_page_regressions": []}
    old_selected = set()
    for path in old_freeze["selections"]:
        s = load(path)
        old_selected.update(s.get("selected_page_ids", [])); old_selected.update(s.get("original_easy_full_silver", []))
    references_old = [load(path) for path in old_freeze["references"] if Path(path).stem in old_selected]
    references_r2 = [load(R2 / "fullpage_reference" / x["path"]) for x in r2freeze["references"]]
    references_r3 = [load(x["path"]) for x in r3freeze["files"] if x["filename"].startswith("N")]
    for name, cohort in COHORTS.items():
        print("Scoring", name, flush=True)
        manifest = {r["page_id"]: r for r in load(cohort["manifest"])}
        preds = {label: load(cohort[label])["pages"] for label in ("baseline", "accepted_r3", "candidate")}
        assert all(set(p) == set(manifest) for p in preds.values())
        references = {"original": references_old, "external": references_r2, "holdout": references_r3}[name]
        scopes = ("body_and_tables", "all_visible_text") if name == "original" else ("body_and_tables",)
        scored = {scope: {label: [] for label in preds} for scope in scopes}
        excluded = []
        for reference in references:
            source_check(reference, cohort["manifest"], manifest)
            pid = reference["page_id"]
            for scope in scopes:
                if name == "original":
                    target, reason = reviewed.scope_reference(reference, scope)
                else:
                    target = reference["reference_text"] if reference.get("complete_for_scope") is True else None
                    reason = None if target is not None else "incomplete_body_table_scope_not_scored"
                if target is None:
                    excluded.append({"page_id": pid, "scope": scope, "reason": reason});continue
                for label, pages in preds.items():
                    score = official.score_text(reviewed.prediction_text(pages[pid], scope), target, section=scope)
                    scored[scope][label].append({"page_id": pid, **score})
        cohort_result = {"sample_role": {"original": "old_sample_regression", "external": "development_sample_reused_for_regression", "holdout": "prior_round_fresh_source_holdout_reused_for_regression"}[name],
                         "dataset_pages": len(manifest), "excluded_reference_scopes": excluded,
                         "aggregate": {scope: {label: aggregate(rows) for label, rows in entries.items()} for scope, entries in scored.items()},
                         "per_page": scored,
                         "changed_page_ids": sorted(pid for pid in preds["baseline"] if preds["baseline"][pid] != preds["candidate"][pid]),
                         "different_from_accepted_r3": sorted(pid for pid in preds["accepted_r3"] if preds["accepted_r3"][pid] != preds["candidate"][pid]),
                         "seal_differences_from_accepted_r3": sorted(pid for pid in preds["accepted_r3"] if preds["accepted_r3"][pid].get("seal", "") != preds["candidate"][pid].get("seal", ""))}
        for scope, entries in scored.items():
            before = {r["page_id"]: r for r in entries["baseline"]}
            for row in entries["candidate"]:
                if row["edit_distance"] > before[row["page_id"]]["edit_distance"]:
                    result["per_page_regressions"].append({"cohort": name, "scope": scope, "page_id": row["page_id"],
                                                         "baseline_errors": before[row["page_id"]]["edit_distance"], "candidate_errors": row["edit_distance"]})
        if name in {"external", "holdout"}:
            krefs = load(keyr2_path) if name == "external" else load(R3 / "blind_reference/keyfields_silver_frozen.json")
            cohort_result["keyfields"] = {label: score_keyfields(krefs, pages, reviewed, manifest, fresh=name == "holdout") for label, pages in preds.items()}
        result["cohorts"][name] = cohort_result
    for name, labels in frozen_inputs["predictions"].items():
        for label, record in labels.items():
            assert digest(record["path"]) == record["sha256"]
    for path, expected in consolidation_freeze["files"].items():
        assert digest(path) == expected, path
    result["all167_page_objects_exact_accepted_r3"] = all(not c["different_from_accepted_r3"] for c in result["cohorts"].values())
    result["all167_seal_text_exact_accepted_r3"] = all(not c["seal_differences_from_accepted_r3"] for c in result["cohorts"].values())
    result["new_blind_reference_created"] = False
    result["status"] = "consolidation_equivalent_no_measured_CER_regression" if not result["per_page_regressions"] and result["all167_page_objects_exact_accepted_r3"] else "difference_requires_review"
    result["limitations"] = ["Human gold pages remain0.", "Four old143 changed pages are outside the37 complete body/table references.",
                             "N08/F208 incomplete reference excluded from full-page scoring.", "N08 contains two real conflicting model values; text retention is not semantic resolution.",
                             "R2 3 pages are development examples; R3 original fresh2 complete pages are reused here for regression, with no new blind evidence in consolidation."]
    write_new(output / "scores.json", result)
    print(json.dumps({"status": result["status"], "cohorts": {k: v["aggregate"] for k,v in result["cohorts"].items()}}, ensure_ascii=False), flush=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--runs-root", required=True)
    args = parser.parse_args()
    run(args.out, args.runs_root)
