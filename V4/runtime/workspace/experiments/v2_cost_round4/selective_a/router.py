"""Preregistered B-first/cheap-A decision. Never reads an expensive A answer.

This changes routing, not cache identity: accepted general responses keep their
own successful request key and their actual input coordinate transform.
"""
from __future__ import annotations
from collections import Counter
import copy
import hashlib
import json
from pathlib import Path
import re
import shutil
import unicodedata

VERSION = "B_simple_general_then_accurate_v1"
TEXT_TYPES = {"paragraph", "list", "title", "header", "heading", "footer", "page_number"}
CRITICAL = re.compile(r"统一社会信用代码|证书编号|注册号|型号|有效期|签发|金额|报价|单价|合计|总价|账户|账号|身份证|\d{5,}")
THRESHOLDS = {"balanced": {"minimum_word_probability": .99, "mean_word_probability": .995},
              "strict_critical": {"minimum_word_probability": .995, "mean_word_probability": .998}}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def norm(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text or "") if not c.isspace())


def metadata_only_page(page):
    """Allowlist excludes every old confidence/coverage/recognized-text field."""
    return {k: copy.deepcopy(page[k]) for k in ("page", "image_ref", "width_px", "height_px", "width_pdf", "height_pdf") if k in page} | {
        "local_seal_boxes": copy.deepcopy(page["route"].get("seal_boxes", [])),
        "local_table_boxes": copy.deepcopy(page["route"].get("tables", [])),
    }


def prefilter(doc, page, mode="balanced"):
    """B observations/local geometry only, before either cheap or high A."""
    q = int(page["page"])
    blocks = sorted([b for b in doc["blocks"] if b["page"] == q and b.get("verification_status") != "rejected"], key=lambda b: b["reading_order"])
    reasons = []
    if any(b["type"] not in TEXT_TYPES for b in blocks):
        reasons.append("B_has_table_image_seal_or_unsupported_block")
    if page.get("local_seal_boxes"):
        reasons.append("local_red_seal_geometry_present")
    if page.get("local_table_boxes"):
        reasons.append("local_ruled_table_geometry_present")
    text = "\n".join(b.get("text") or "" for b in blocks)
    if not 80 <= len(norm(text)) <= 10000:
        reasons.append("B_text_length_outside_80_to_10000")
    if mode not in THRESHOLDS:
        raise ValueError("Unknown frozen cheap-A router mode")
    if mode == "strict_critical" and CRITICAL.search(norm(text)):
        reasons.append("strict_mode_critical_label_or_long_number")
    # Reject genuinely side-by-side text columns; do not infer columns from
    # the high-price recognizer's result.
    pg = next(p for p in doc["pages"] if p["page_number"] == q)
    width = pg["width"]
    boxes = [b["bbox"] for b in blocks if norm(b.get("text")) and b.get("bbox") and b["bbox"][2] - b["bbox"][0] >= .18 * width]
    for i, a in enumerate(boxes):
        for b in boxes[i+1:]:
            overlap = max(0, min(a[3], b[3]) - max(a[1], b[1]))
            yden = max(.001, min(a[3]-a[1], b[3]-b[1]))
            gap = max(b[0]-a[2], a[0]-b[2])
            if overlap / yden >= .4 and gap >= .03 * width:
                reasons.append("B_side_by_side_columns")
    return {"eligible_for_cheap_attempt": not reasons, "rejection_reasons": sorted(set(reasons)),
            "B_text": text, "B_text_normalized": norm(text), "B_block_ids": [b["id"] for b in blocks],
            "selection_reads_expensive_A": False, "selection_reads_reference": False}


def decide(prefilter_report, cheap, page, coverage_missing_count, mode="balanced"):
    if mode not in THRESHOLDS:
        raise ValueError("Unknown frozen cheap-A router mode")
    reasons = list(prefilter_report["rejection_reasons"])
    if cheap.get("error_code"):
        reasons.append("cheap_API_error")
    words = cheap.get("words_result") or []
    if len(words) < 3:
        reasons.append("fewer_than_three_cheap_words")
    probabilities = []
    for word in words:
        l = word.get("location") or {}
        if not all(isinstance(l.get(k), (float, int)) for k in ("left", "top", "width", "height")) or l.get("width", 0) <= 0 or l.get("height", 0) <= 0:
            reasons.append("cheap_word_location_missing_or_invalid")
        elif l["left"] < -2 or l["top"] < -2 or l["left"]+l["width"] > page["width_px"]+2 or l["top"]+l["height"] > page["height_px"]+2:
            reasons.append("cheap_word_outside_canonical_raster")
        p = (word.get("probability") or {}).get("average")
        if not isinstance(p, (float, int)) or not 0 <= p <= 1:
            reasons.append("cheap_probability_missing_or_invalid")
        else:
            probabilities.append(p)
    text = "\n".join(w.get("words") or "" for w in words)
    if norm(text) != prefilter_report["B_text_normalized"]:
        reasons.append("cheap_full_text_not_exactly_equal_B_reading_order")
    thresholds = THRESHOLDS[mode]
    if probabilities:
        if min(probabilities) < thresholds["minimum_word_probability"]:
            reasons.append("cheap_min_probability_below_threshold")
        if sum(probabilities)/len(probabilities) < thresholds["mean_word_probability"]:
            reasons.append("cheap_mean_probability_below_threshold")
    if coverage_missing_count != 0:
        reasons.append("cheap_local_coverage_not_complete")
    if mode == "strict_critical" and CRITICAL.search(prefilter_report["B_text_normalized"]):
        reasons.append("strict_mode_critical_label_or_long_number")
    return {"accept_general_without_high_A": not reasons, "fallback_reasons": sorted(set(reasons)),
            "mode": mode, "cheap_word_count": len(words), "cheap_characters": len(norm(text)),
            "mean_word_probability": sum(probabilities)/len(probabilities) if probabilities else None,
            "minimum_word_probability": min(probabilities) if probabilities else None,
            "cheap_coverage_missing_count": coverage_missing_count,
            "read_expensive_A_for_decision": False, "read_reference_for_decision": False,
            "quality_claim": "Conservative observed agreement only; correlated errors remain possible and independent regression is required"}


def mapped_response(response, transform):
    """Map real cheap API coordinates to the same canonical raster as consumers."""
    data = copy.deepcopy(response)
    sx, sy = transform["scale_to_canonical"]["x"], transform["scale_to_canonical"]["y"]
    def loc(box):
        return {**box, "left": round(box["left"]*sx), "top": round(box["top"]*sy), "width": round(box["width"]*sx), "height": round(box["height"]*sy)}
    for word in data.get("words_result") or []:
        if word.get("location"): word["location"] = loc(word["location"])
        if word.get("vertexes_location"):
            word["vertexes_location"] = [{"x": round(p["x"]*sx), "y": round(p["y"]*sy)} for p in word["vertexes_location"]]
        for char in word.get("chars") or []:
            if char.get("location"): char["location"] = loc(char["location"])
    data["_input_coordinate_transform"] = copy.deepcopy(transform)
    return data


def local_coverage(page, cheap):
    """The original coverage detector, applied to cheap output, never old A."""
    import opt2_scheme_a_call as A
    from baidu_ocr.blind20_local import load_bgr, text_segments
    image = load_bgr(page["image_ref"])
    segs, text = text_segments(image, seal_boxes=page.get("local_seal_boxes", []))
    cov = A.coverage([s for s in segs if not s["in_seal"]], text, cheap.get("words_result") or [], image.shape)
    missing = [s for s in cov if not s["covered"]]
    return {"expected_line_boxes": len(cov), "covered_first_pass": len(cov)-len(missing), "missing_first_pass": len(missing),
            "retry": None, "still_missing": missing, "seal_region_boxes_excluded": sum(s["in_seal"] for s in segs)}


def stage_segment(segment, full_requests, cheap_by_original_request_id, state_dir, output_dir, *, which="orig_scheme_a", mode="balanced"):
    """Create an explicit cheap execution view; no callback or network exists.

    Request map values are actual prepared general requests. Only successful
    ledger receipts can be used. Accepted pages drop old coverage mappings;
    rejected pages keep their original complete A input unmodified.
    P2 changes require caller to recompute the downstream U/reread task plans.
    """
    from ocr_suite.core.request_cache import LedgerReceiptCache, request_identity
    if which not in {"orig_scheme_a", "p2_scheme_a"}:
        raise ValueError("Only declared original/P2 channels supported")
    source = Path(segment[which]);out = Path(output_dir);out.mkdir(parents=True, exist_ok=True)
    if (out / "call_summary.json").exists():
        raise ValueError("Cheap route output already exists; use a fresh run")
    doc, summary = load(segment["orig_b_doc"]), load(source / "call_summary.json")
    source_requests = {r["page"]: r for r in full_requests if r["kind"] == "scheme_a_main" and r.get("file_id") == segment["tag"] and f"_{which}_" in r["request_id"]}
    decisions, accepted = [], set()
    cache = LedgerReceiptCache(state_dir)
    new_summary = copy.deepcopy(summary)
    for page in new_summary["pages"]:
        metadata = metadata_only_page(page);before = prefilter(doc, metadata, mode)
        request = source_requests[page["page"]]
        if request["endpoint"] != "accurate" or not before["eligible_for_cheap_attempt"]:
            decisions.append({"page_id": segment["page_map"][str(page["page"])], "old_request_id": request["request_id"], "prefilter": before,
                              "accept_general_without_high_A": False, "cheap_attempted": False})
            continue
        cheap_request = cheap_by_original_request_id.get(request["request_id"])
        if cheap_request is None:
            raise ValueError("Eligible cheap request lacks its declared prepared request")
        if cheap_request["endpoint"] != "general" or cheap_request.get("canonical_sha256") != sha(metadata["image_ref"]):
            raise ValueError("Cheap request endpoint/canonical raster identity mismatch")
        raw = cache.get_request(cheap_request, verify_input=True)
        cheap = mapped_response(raw, cheap_request)
        cov = local_coverage(metadata, cheap)
        decision = decide(before, cheap, metadata, cov["missing_first_pass"], mode)
        decision.update(page_id=segment["page_map"][str(page["page"])], old_request_id=request["request_id"], new_request_id=cheap_request["request_id"],
                        cheap_request_key=request_identity(cheap_request)[0], cheap_attempted=True, prefilter=before)
        decisions.append(decision)
        if not decision["accept_general_without_high_A"]: continue
        accepted.add(page["page"])
        page["route"]["api"] = "general"
        page["route"]["cost_route"] = VERSION
        page["coverage"] = cov
        page["n_words_main"] = len(cheap["words_result"])
        page["main_ok"] = True
        page["_cheap_first_provenance"] = {"original_replaced_request_id": request["request_id"], "actual_general_request": copy.deepcopy(cheap_request), "API_response_is_general_not_accurate": True}
        cheap["_cheap_first_provenance"] = copy.deepcopy(page["_cheap_first_provenance"])
        dest = out / "raw" / f"p{page['page']:02d}_main_general.json";dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(cheap, ensure_ascii=False, indent=2), encoding="utf-8")
    if not accepted:
        return copy.deepcopy(segment), {"version": VERSION, "which": which, "mode": mode, "accepted_page_ids": [], "decisions": decisions, "new_API_calls": 0}
    # Symlink all unchanged source data only after the predecision is frozen.
    for source_file in source.rglob("*"):
        relative = source_file.relative_to(source)
        if not source_file.is_file() or relative.name == "call_summary.json": continue
        if relative.parts[0] == "raw":
            match = re.match(r"p(\d+)_(?:main_.+|retry_mapped)\.json$", relative.name)
            if match and int(match.group(1)) in accepted: continue
        dest = out / relative;dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists(): dest.symlink_to(source_file.resolve())
    (out / "call_summary.json").write_text(json.dumps(new_summary, ensure_ascii=False, indent=2), encoding="utf-8")
    changed = copy.deepcopy(segment);changed[which] = str(out.resolve())
    if which == "orig_scheme_a": changed["render_dir"] = str((out / "renders").resolve())
    report = {"version": VERSION, "which": which, "mode": mode,
              "accepted_page_ids": [segment["page_map"][str(q)] for q in sorted(accepted)], "decisions": decisions,
              "drop_old_coverage_for_accepted_pages": True, "new_API_calls": 0,
              "downstream_task_replanning_required": which == "p2_scheme_a",
              "cost_warning": "Charge general attempts INCLUDING high-price fallbacks; accepted pages remove high A plus old coverage only after actual new coverage=0"}
    (out / "route_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return changed, report
