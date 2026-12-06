"""Freeze previously accepted observations before consolidated candidates exist."""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "test_run/consolidation_20261125/acceptance"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_new(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)


def freeze():
    r2, r3 = ROOT / "test_run/v2_round2", ROOT / "test_run/v2_round3"
    paths = set()
    old = ROOT / "test_run/scores/reviewed_20261124_utf8_corrected_v2.freeze.json"
    paths.add(old); old_meta = load(old)
    for path, expected in {**old_meta["references"], **old_meta["selections"]}.items():
        assert sha(path) == expected
        paths.add(Path(path))
    paths.add(ROOT / "repo_fixed/src/baidu_ocr/score.py")
    paths.add(ROOT / "test_run/score_reviewed_samples.py")
    for path in [r2 / "fullpage_reference/reference_frozen.json", r2 / "context_holdout/keyfields_reference_freeze.json",
                 r2 / "context_holdout/keyfields_model_silver_frozen.json", r3 / "blind_reference/reference_frozen.json",
                 r3 / "acceptance/v2/scores.json", r3 / "acceptance/cost_audit_v1.json",
                 r3 / "delivery/summary.json", r2 / "delivery/summary.json", r3 / "experiment_registry.json",
                 r3 / "integration/report.json", r3 / "integration/composition_checks.json",
                 r3 / "local_models/summary.json", ROOT / "test_run/collection/ledger.json",
                 ROOT / "v2_candidate/source_manifest.json"]:
        paths.add(path)
    for item in load(r2 / "fullpage_reference/reference_frozen.json")["references"]:
        path = r2 / "fullpage_reference" / item["path"]
        assert sha(path) == item["sha256"]; paths.add(path)
    for item in load(r3 / "blind_reference/reference_frozen.json")["files"]:
        assert sha(item["path"]) == item["sha256"]; paths.add(Path(item["path"]))
    source_manifest = load(ROOT / "v2_candidate/source_manifest.json")
    for relative, expected in source_manifest["source_sha256"].items():
        path = ROOT / "repo_fixed" / relative
        assert sha(path) == expected; paths.add(path)
    base_paths = {"original": ROOT / "test_run/predictions/V2.1.json",
                  "external": r2 / "new_materials/baseline/V2.1.json",
                  "holdout": r3 / "holdout/materials/baseline/V2.1.json"}
    for name in ("original", "external", "holdout"):
        folder = r3 / ("integrated_" + name)
        for file in ("prediction.json", "worker_config.json", "run_report.json", "request_schedule.json", "execution_contract.json"):
            paths.add(folder / file)
        config = load(folder / "worker_config.json")
        for key in ("contract", "request_plan", "supplemental_plan", "u_plan"):
            paths.add(Path(config[key]))
        manifest = Path(load(config["contract"])["manifest_path"])
        paths.add(manifest)
        paths.add(base_paths[name])
    result = {"protocol": "consolidation_behavior_preserving_acceptance_v1",
              "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
              "freeze_script_sha256": sha(__file__), "human_gold_pages": 0,
              "candidate_output_roots_already_present": {
                  name: (ROOT / "test_run/consolidation_20261125/runs" / name / "prediction.json").exists()
                  for name in ("original", "external", "holdout")},
              "accepted_source_manifest_files": len(source_manifest["source_sha256"]),
              "files": {str(path.resolve()): sha(path) for path in sorted(paths)},
              "requirement": "All frozen prior inputs must remain byte-identical; new167 page objects and request identities must reproduce accepted R3."}
    write_new(OUT / "input_freeze.json", result)
    admission = {
        "main": ["exact submitted bytes+endpoint+all OCR options receipt cache", "B/P2-A pre-U gate", "ascending prepared U subset preserving context", "two-consumer reread gate", "certificate B/E reversible protection retaining C/D", "proven source-cell sequence guard", "source-bound handoff with original/execution pages separate", "47 exact table mappings and4 derived overlays,11 unresolved preserved", "evidence graph/versioned assets/reversible views", "source-page attachment references", "generated-value reverse audit"],
        "auxiliary": ["lightweight local index and disagreement queue with no automatic main-text replacement", "source-SHA fixed review sampling"],
        "optional": ["task-fields-only local screening then whole-request closure; full_text_complete=false", "high-resolution local reviewer", "hard-bounded complete local VL; successful-page quality is conditional on completion"],
        "not_admitted_as_full_text_default": ["reverse U order: intermediate baseline_C differences", "native extraction: partial evidence without full independent seal coverage", "single first-pass A: measured quality regression", "B geometry+local text: fresh holdout regression", "full local VL:4/6 completed2 timed out or hard-stopped, high latency and10GB RSS"],
        "known_quality_issues": ["F09 EPSILON versus BPSILON is shared prior OCR defect; no source-specific correction", "N08 real HD-R532/HD-A500-2 conflict must be retained"],
        "acceptance_limitations": ["Old37/19,development3,fresh2 scored scopes remain separate", "No new blind reference or human gold in consolidation", "JSON consumer validation does not constitute complete DOCX/PDF V8 acceptance", "Prices are frozen test tariffs, not current invoice; local compute and human review unknown"],
    }
    write_new(OUT / "admission_review.json", admission)
    print(json.dumps({"status": "frozen", "files": len(paths), "candidate_output_roots_already_present": result["candidate_output_roots_already_present"]}, ensure_ascii=False))


if __name__ == "__main__":
    freeze()
