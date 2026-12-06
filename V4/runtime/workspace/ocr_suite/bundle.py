"""Configurable composition of recognition, handoff, local review and evidence."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import copy
import inspect
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

from . import __version__
from .core import engine as E
from .core.scheduler import source_audit
from .audit import fixed_audit_sample
from .reader import iter_pages

PATH_FIELDS = {"contract", "manifest", "request_plan", "supplemental_plan", "u_plan", "geometry_cache_root", "compare_prediction", "compare_intermediate", "source_extraction"}
PIPELINE_FIELDS = ("source_root", "contract", "request_plan", "supplemental_plan", "u_plan", "state_dir", "out", "geometry_cache_root", "compare_prediction", "compare_intermediate", "quality_mode", "retry_mode")


def resolve_config(path, output=None):
    path = Path(path).resolve()
    config = E.read_json(path)
    if config.get("schema_version") != "ocr-suite-config:1.0.0":
        raise ValueError("Unsupported recognition configuration")
    root = (path.parent / config.get("workspace_root", ".")).resolve()
    resolve = lambda p: str((root / p).resolve())
    config = copy.deepcopy(config)
    config["workspace_root"] = str(root)
    for key in ("source_root", "state_dir", "output"):
        config[key] = resolve(config[key])
    if output:
        config["output"] = str(Path(output).resolve())
    config.setdefault("quality_mode", "both")
    config.setdefault("retry_mode", "bounded")
    if config["quality_mode"] not in {"none", "certificate", "table", "both"} or config["retry_mode"] not in {"full", "verified", "bounded"}:
        raise ValueError("Unsupported quality or retry policy")
    names, ids = set(), set()
    for cohort in config["cohorts"]:
        name = cohort["name"]
        if not name or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in name) or name in names:
            raise ValueError("Cohort names must be unique simple identifiers")
        names.add(name)
        for key in PATH_FIELDS:
            if cohort.get(key):
                cohort[key] = resolve(cohort[key])
        manifest = E.read_json(cohort["manifest"])
        pages = {r["page_id"] for r in manifest}
        if len(pages) != len(manifest) or pages & ids:
            raise ValueError("Manifest pages must be unique across all cohorts")
        ids |= pages
        contract = E.contract(cohort["contract"])
        actual = [pid for sg in contract["segments"] for pid in sg["page_map"].values()]
        if len(actual) != len(set(actual)) or set(actual) != pages:
            raise ValueError("Manifest and recognition contract page identities differ")
    runtime = config.get("local_runtime")
    if runtime:
        for key in ("dependency_path", "model_protocol"):
            runtime[key] = resolve(runtime[key])
    if any(c.get("local_review") for c in config["cohorts"]) and not runtime:
        raise ValueError("Local review requires explicit runtime/model configuration")
    return config


def input_files(config):
    files = {Path(config["state_dir"]) / "ledger.json"}
    for cohort in config["cohorts"]:
        files.update(Path(cohort[k]) for k in PATH_FIELDS if cohort.get(k) and Path(cohort[k]).is_file())
    if config.get("local_runtime"):
        files.add(Path(config["local_runtime"]["model_protocol"]))
    return {str(p): E.sha(p) for p in sorted(files)}


def pipeline_config(config, cohort):
    values = {**cohort, "source_root": config["source_root"], "state_dir": config["state_dir"],
              "out": str(Path(config["output"]) / cohort["name"]),
              "quality_mode": config["quality_mode"], "retry_mode": config["retry_mode"]}
    return {k: str(values[k]) for k in PIPELINE_FIELDS if values.get(k)}


def recognize(config, cohort, resume):
    values = pipeline_config(config, cohort)
    output = Path(values["out"])
    report_path = output / "run_report.json"
    if report_path.exists():
        if not resume:
            raise ValueError("Output exists; use a fresh output directory or explicit --resume")
        report = E.read_json(report_path)
        if E.read_json(output / "worker_config.json") != values:
            raise ValueError("Resume configuration differs from successful recognition")
        frozen = {**report["code_sha256"], **report["input_sha256"]}
        if report["status"] != "passed" or any(E.sha(p) != sha for p, sha in frozen.items()) or E.sha(output / "prediction.json") != report["prediction_sha256"] or E.sha(output / "execution_contract.json") != report["execution_contract_sha256"]:
            raise ValueError("Resume recognition has changed code, inputs, or outputs")
        return {"cohort": cohort["name"], "recognition": "verified_resume", "pages": report["page_count"]}
    output.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-B", "-m", "ocr_suite.pipeline", "run"]
    for key, value in values.items():
        command += ["--" + key.replace("_", "-"), value]
    command += ["--workers", str(config.get("workers", 2))]
    with (output / "composition.log").open("w", encoding="utf-8") as log:
        result = subprocess.run(command, cwd=Path(__file__).resolve().parent.parent, stdout=log, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(f"Recognition failed; see {output / 'composition.log'}")
    report = E.read_json(report_path)
    return {"cohort": cohort["name"], "recognition": "executed", "pages": report["page_count"]}


def local_review(config, cohort):
    if not cohort.get("local_review"):
        return {}, None
    from .local import recognize_local, export_evidence, disagreement_queue
    out = Path(config["output"]) / cohort["name"] / "local_review"
    out.mkdir(parents=True, exist_ok=True)
    manifest_path = Path(cohort["manifest"])
    rows = E.read_json(manifest_path)
    contract = E.contract(cohort["contract"])
    segments = {sg["tag"]: sg for sg in contract["segments"]}
    settings = {k: v for k, v in config["local_runtime"].items() if k != "variant"}
    observations, extras = [], {}
    start = time.monotonic()
    for row in rows:
        sg = segments[row["file_id"]]
        q = int(row["page_number"])
        image = Path(row["raster_path"])
        if not image.is_absolute():
            image = manifest_path.parent / image
        source = Path(row["source_path"])
        if not source.is_absolute():
            source = manifest_path.parent / source
        source_sha = E.sha(source)
        if row.get("source_sha256") and source_sha != row["source_sha256"]:
            raise ValueError("Local source identity differs from manifest")
        observed = recognize_local(image, config["local_runtime"].get("variant", "default_cpu"), expected_sha256=row["raster_sha256"], runtime=settings)
        observed["page_id"] = row["page_id"]
        observations.append(observed)
        files = list((Path(sg["orig_scheme_a"]) / "raw").glob(f"p{q:02d}_main_*.json"))
        if len(files) != 1:
            raise ValueError("One successful original-A observation is required for local comparison")
        envelope = export_evidence(observed, source_id=row["file_id"], page_number=q,
                                   image_path=image, source_file_sha256=source_sha,
                                   original_page_number=row.get("original_page_number", q),
                                   B_doc=E.read_json(sg["orig_b_doc"]), B_doc_sha256=E.sha(sg["orig_b_doc"]))
        extras[row["page_id"]] = {"source_sha256": source_sha, "role": "auxiliary_index_and_review_only",
                                  "evidence": envelope, "disagreement_review": disagreement_queue(observed, E.read_json(files[0])),
                                  "original_A_raw": {"path": str(files[0]), "sha256": E.sha(files[0])},
                                  "automatic_correction": None, "human_review_status": "unreviewed"}
    E.write_json(out / "observations.json", observations)
    E.write_json(out / "auxiliary_reviews.json", extras)
    report = {"status": "passed", "pages": len(observations), "variant": config["local_runtime"].get("variant", "default_cpu"),
              "elapsed_seconds": time.monotonic()-start, "main_output_replaced": False, "network_calls": 0,
              "compute_cost_CNY": None, "human_review_cost_CNY": None,
              "observations_sha256": E.sha(out / "observations.json")}
    E.write_json(out / "report.json", report)
    return extras, report


def export_cohort(config, cohort):
    from .export.handoff import export_handoff, extend_handoff
    folder = Path(config["output"]) / cohort["name"]
    report = export_handoff(folder / "prediction.json", cohort["manifest"], folder / "execution_contract.json",
                            folder / "handoff", folder / "intermediate", source_root=config["source_root"],
                            source_extraction_path=cohort.get("source_extraction"), quality_mode=config["quality_mode"])
    auxiliary, local_report = local_review(config, cohort)
    if auxiliary:
        extend_handoff(folder / "handoff", folder / "intermediate", auxiliary)
    return {"cohort": cohort["name"], "handoff": report, "local_review": local_report}


def assemble(config):
    from .evidence.api import build_evidence_store
    out = Path(config["output"])
    refs = []
    count = 0
    for cohort in config["cohorts"]:
        folder = out / cohort["name"] / "handoff"
        relative = lambda p: str(p.relative_to(out))
        ref = lambda p: {"path": relative(p), "sha256": E.sha(p)}
        pages = len(E.read_json(cohort["manifest"]))
        refs.append({"name": cohort["name"], "page_count": pages,
                     "index": ref(folder / "round3_index.json"), "reader": ref(folder / "round3_reader.py")})
        count += pages
    reader = Path(__file__).with_name("reader.py")
    shutil.copyfile(reader, out / "suite_reader.py")
    package = Path(__file__).resolve().parent
    code = {str(p.relative_to(package)): E.sha(p) for p in sorted(package.rglob("*")) if p.is_file() and p.suffix in {".py", ".json"}}
    index = {"schema_version": "ocr-suite-bundle:1.0.0", "software_version": __version__, "page_count": count,
             "coverage_scope": "complete_for_configured_manifest_pages_only", "cohorts": refs,
             "reader": {"path": "suite_reader.py", "sha256": E.sha(out / "suite_reader.py")},
             "human_review_status": "unreviewed", "final_bid_pagination": "not_generated", "code_sha256": code}
    E.write_json(out / "suite_index.json", index)
    records = list(iter_pages(out / "suite_index.json"))
    E.write_json(out / "review_sample.json", fixed_audit_sample(records, config.get("review_sample_fraction", .15)))
    # A compact final-text view supplements, rather than replaces, full evidence.
    with (out / "final_text.jsonl").open("w", encoding="utf-8") as stream:
        for record in records:
            stream.write(json.dumps({k: record[k] for k in ("page_id", "cohort_name", "source_sha256", "original_source", "source_page", "final_text", "seal_text")}, ensure_ascii=False) + "\n")
    evidence = None
    if config.get("evidence", True):
        indexes = [out / c["name"] / "handoff/integrated_index.json" for c in config["cohorts"]]
        extras = {r["page_id"]: r["quality_views"] for r in records}
        profile = {"recognition_version": "ocr_suite:" + __version__, "quality_mode": config["quality_mode"],
                   "retry_mode": config["retry_mode"], "code_sha256": code,
                   "local_role": "optional_auxiliary_only"}
        cold = build_evidence_store(indexes, out / "evidence_store", processing_profile=profile, extras_by_page=extras)
        warm = build_evidence_store(indexes, out / "evidence_store", processing_profile=profile, extras_by_page=extras)
        sources = len({r["source_sha256"] for r in records})
        if cold["pages"] != count or warm["assets_reused"] != sources or warm["assets_built"] or warm["nodes_inserted"]:
            raise ValueError("Evidence import/repeat changes source coverage or duplicates assets")
        evidence = {"first_import": cold, "exact_repeat": warm}
        E.write_json(out / "evidence_build.json", evidence)
    schedules = [E.read_json(out / c["name"] / "request_schedule.json") for c in config["cohorts"]]
    keys = {key for schedule in schedules for key in schedule["request_key_sha256s"]}
    ledger = E.read_json(Path(config["state_dir"]) / "ledger.json")
    if any(ledger["requests"][key]["status"] != "success" for key in keys):
        raise ValueError("Full cold cost lacks required successful receipts")
    cost = {"full_configured_pages": count, "unique_selected_request_keys": len(keys),
            "cold_API_list_price_CNY": sum(ledger["requests"][key]["cost_fen"] for key in keys) / 100,
            "cohort_cold_API_list_price_CNY": {c["name"]: s["cold_list_price_cny"] for c, s in zip(config["cohorts"], schedules)},
            "new_OCR_API_calls": 0, "new_API_list_price_CNY": 0,
            "local_compute_and_human_cost_CNY": None, "invoice_verified": False,
            "scope": "Frozen tariff and exact request identities, no free/prepaid offsets; warm replay cost differs from cold API price"}
    E.write_json(out / "cost_summary.json", cost)
    return {"page_count": len(records), "source_files": len({r["source_sha256"] for r in records}),
            "index_sha256": E.sha(out / "suite_index.json"), "cold_API_list_price_CNY": cost["cold_API_list_price_CNY"],
            "evidence_nodes": evidence["first_import"]["total_nodes"] if evidence else None,
            "evidence_edges": evidence["first_import"]["total_edges"] if evidence else None,
            "source_pages_and_final_text_verified": True}


def run(config_path, output=None, resume=False):
    started = time.monotonic()
    config = resolve_config(config_path, output)
    out = Path(config["output"])
    if (out / "suite_index.json").exists():
        raise ValueError("A completed bundle exists; use a fresh output directory")
    out.mkdir(parents=True, exist_ok=True)
    inputs = input_files(config)
    source = source_audit(config["source_root"])
    E.write_json(out / "resolved_config.json", config)
    E.write_json(out / "input_freeze.json", inputs)
    with ThreadPoolExecutor(max_workers=int(config.get("cohort_workers", 2))) as pool:
        recognitions = list(pool.map(lambda cohort: recognize(config, cohort, resume), config["cohorts"]))
    # Export can remain sequential: frozen rules run in isolated trace workers.
    exports = []
    for cohort in config["cohorts"]:
        exports.append(export_cohort(config, cohort))
    assembled = assemble(config)
    if any(E.sha(path) != sha for path, sha in inputs.items()) or source_audit(config["source_root"]) != source:
        raise ValueError("A frozen input, ledger or original rule source changed during composition")
    report = {"status": "passed", "software_version": __version__, **assembled,
              "recognition_stages": recognitions, "exports": exports,
              "all_frozen_inputs_and_ledger_unchanged": True, "network_OCR_calls": 0,
              "new_API_list_price_CNY": 0, "human_gold_pages": 0,
              "complete_final_bid_acceptance": "requires_generated_DOCX_PDF", "elapsed_seconds": time.monotonic()-started}
    E.write_json(out / "suite_report.json", report)
    print(json.dumps({k: v for k, v in report.items() if k != "exports"}, ensure_ascii=False))
    return report


def validate(index_path):
    records = list(iter_pages(index_path))
    return {"valid": True, "pages": len(records), "source_files": len({r["source_sha256"] for r in records}), "network_calls": 0}
