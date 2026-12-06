"""Observe stable table IDs through the unmodified V2 rule functions offline.

The marker is inert metadata. Stripping it must reproduce every page object.
No reference text, new OCR response, source edit, or probabilistic match is used.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

from ocr_suite.core import engine as E
from ocr_suite.export.base import nonspace, _table_text, _table_structure_errors

MARKER = "__observed_source_table_id"
ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def strip(value):
    if isinstance(value, dict):
        return {k: strip(v) for k, v in value.items() if k != MARKER}
    if isinstance(value, list):
        return [strip(v) for v in value]
    return value


def snapshot(pred):
    result = {}
    for p, pg in pred.items():
        for i, s in enumerate(pg["sections"]):
            if s.get(MARKER):
                key = s[MARKER]
                if key in result:
                    raise ValueError("A table marker was duplicated")
                result[key] = {"local_page": int(p), "section_index": i,
                               "section": s["section"], "text": s["text"]}
    return result


def worker(config, tag):
    E.install_offline_guard()
    selected = E.prepare_modules(config["source_root"])
    contract = E.contract(config["contract"])
    sg = next(s for s in contract["segments"] if s["tag"] == tag)
    old = Path(config["intermediate_root"]) / tag
    out = Path(config["out"]) / tag
    out.mkdir(parents=True, exist_ok=True)
    doc_path = old / "postprocess_document.json"
    doc = E.read_json(doc_path)
    scheme_e = E.read_json(old / "scheme_e.json")
    seeded = copy.deepcopy(scheme_e)
    sources = {}
    for p, pg in seeded.items():
        for i, section in enumerate(pg["sections"]):
            if section["section"] != "table":
                continue
            matches = [b for b in doc["blocks"] if b["page"] == int(p) and b["type"] == "table"
                       and b.get("verification_status") != "rejected"
                       and not _table_structure_errors(b["table"])
                       and nonspace(_table_text(b["table"])) == nonspace(section["text"])
                       and nonspace(section["text"])]
            if len(matches) != 1:
                continue
            block = matches[0]
            marker = f"{tag}:{p}:{block['id']}"
            if marker in sources:
                raise ValueError("A source table seeded twice")
            section[MARKER] = marker
            sources[marker] = {"source_document": {"path": str(doc_path.resolve()), "sha256": sha(doc_path)},
                               "source_block_id": block["id"], "source_table": copy.deepcopy(block["table"]),
                               "source_bbox": copy.deepcopy(block.get("bbox")),
                               "source_bbox_unit": block.get("bbox_unit", "pt"),
                               "source_local_page": int(p), "source_section_index": i}
    from variants_blind import base_C
    baseline = base_C(seeded)
    if strip(baseline) != E.read_json(old / "baseline_c.json"):
        raise ValueError("Metadata seeding changed baseline C")
    E.write_json(out / "baseline_c.json", baseline)
    stages = {"scheme_e": snapshot(seeded), "baseline_C": snapshot(baseline)}
    # Observe complete function calls, without replacing their recognition code.
    import layout_prior as LP
    import consistency_check as CC
    import tablerow as TR
    saved = []
    def observe(module, name, label):
        original = getattr(module, name)
        def wrapper(pred, *args, **kwargs):
            stages[label + "_before"] = snapshot(pred)
            result = original(pred, *args, **kwargs)
            stages[label + "_after"] = snapshot(result[0])
            return result
        saved.append((module, name, original))
        setattr(module, name, wrapper)
    observe(LP, "apply_pred", "layout_prior")
    observe(CC, "check_pred", "consistency_check")
    observe(TR, "apply", "tablerow")
    source_lines = old / "lines"
    if source_lines.is_dir() and not (out / "lines").exists():
        shutil.copytree(source_lines, out / "lines")
    try:
        from ocr_suite.rules.quality import quality_guards
        mode = config.get("quality_mode", "none")
        with quality_guards(out / "quality", certificate=mode in {"certificate", "both"},
                            table=mode in {"table", "both"}, page_map=sg["page_map"]) as quality_audit:
            final, log = E.run_v2(baseline, sg, selected, out)
    finally:
        for module, name, original in saved:
            setattr(module, name, original)
    steps = E.read_json(out / "round3_steps.json")
    ordered = {"scheme_e": stages["scheme_e"], "baseline_C": stages["baseline_C"]}
    ordered.update({name: snapshot(pred) for name, pred in steps.items()})
    ordered.update({k: v for k, v in stages.items() if k not in ordered})
    ordered["final"] = snapshot(final)
    frozen = E.read_json(config["prediction"])["pages"]
    pages = {pid: {**strip(final[p]), "text": "\n".join(s.get("text") or "" for s in final[p]["sections"])}
             for p, pid in sg["page_map"].items()}
    if set(final) != set(sg["page_map"]) or any(value != frozen[pid] for pid, value in pages.items()):
        raise ValueError("Observed replay changed final V2 page objects")
    final_tables = [s for pg in final.values() for s in pg["sections"] if s["section"] == "table"]
    if any(s.get(MARKER) not in sources for s in final_tables):
        raise ValueError("A surviving final table lost its source ID; do not infer identity")
    final_ids = {s[MARKER] for s in final_tables}
    if len(final_ids) != len(final_tables):
        raise ValueError("Surviving table source IDs are duplicated")
    for stage, values in ordered.items():
        if not final_ids <= set(values):
            raise ValueError(f"A surviving source ID is missing at stage {stage}")
    report = {"tag": tag, "pages": len(pages), "source_tables": sources, "stages": ordered,
              "all_page_objects_equal_after_metadata_strip": True,
              "marker_preserved_in_all_observed_stages": True,
              "surviving_final_source_ids": sorted(final_ids),
              "removed_or_reclassified_initial_source_ids": sorted(set(sources) - final_ids),
              "final_page_ids": {str(k): v for k, v in sg["page_map"].items()},
              "layout_prior_source": {"path": str(Path(LP.__file__).resolve()), "sha256": sha(LP.__file__)},
              "network_calls": 0, "reference_read": False}
    E.write_json(out / "trace.json", report)


def build_trace(prediction_path, contract_path, intermediate_root, output_dir, source_root, quality_mode="both"):
    from ocr_suite.core.scheduler import source_audit
    before = source_audit(source_root)
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    config = {"prediction": str(Path(prediction_path).resolve()), "contract": str(Path(contract_path).resolve()),
              "intermediate_root": str(Path(intermediate_root).resolve()), "out": str(out),
              "source_root": str(Path(source_root).resolve()), "quality_mode":quality_mode}
    E.write_json(out / "config.json", config)
    contract = E.contract(config["contract"])
    results = []
    for sg in contract["segments"]:
        with (out / (sg["tag"] + ".log")).open("w", encoding="utf-8") as log:
            subprocess.run([sys.executable, "-B", "-m", "ocr_suite.export.trace", "worker",
                            "--config", str(out / "config.json"), "--tag", sg["tag"]],
                           cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=True)
        path = out / sg["tag"] / "trace.json"
        result = E.read_json(path)
        results.append({"tag": sg["tag"], "trace": {"path": str(path), "sha256": sha(path)},
                        "pages": result["pages"], "tables": len(result["surviving_final_source_ids"])})
    if before != source_audit(source_root):
        raise ValueError("Frozen source changed")
    report = {"valid": True, "pages": sum(x["pages"] for x in results), "tables": sum(x["tables"] for x in results),
              "prediction": {"path": config["prediction"], "sha256": sha(config["prediction"])},
              "contract": {"path": config["contract"], "sha256": sha(config["contract"])},
              "all_source_hashes_unchanged": True, "all_final_objects_equal_after_strip": True,
              "segments": results, "network_calls": 0, "reference_read": False}
    E.write_json(out / "index.json", report)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["build", "worker"])
    p.add_argument("--config")
    p.add_argument("--tag")
    p.add_argument("--prediction")
    p.add_argument("--contract")
    p.add_argument("--intermediate-root")
    p.add_argument("--out")
    p.add_argument("--source-root")
    p.add_argument("--quality-mode",choices=["none","certificate","table","both"],default="both")
    args = p.parse_args()
    if args.action == "worker":
        worker(E.read_json(args.config), args.tag)
    else:
        result = build_trace(args.prediction, args.contract, args.intermediate_root, args.out, args.source_root, args.quality_mode)
        print(json.dumps({k: v for k, v in result.items() if k != "segments"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
