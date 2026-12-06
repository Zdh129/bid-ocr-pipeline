"""B/A-only necessary-condition gate, before submitting ANY U task.

Only scheduling changes: unchanged fill_gaps.propose/apply decide recognition.
Original complete PDF tasks are retained, including their noncandidate pages.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
import hashlib
import json
from pathlib import Path

from . import engine as E

PRICES_FEN = {"accurate": 4, "general": 1,
              "docparser_standard": 5, "docparser_unlimited": 2}


def json_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode()).hexdigest()


def identity(request):
    value = {"input_sha256": request["input_sha256"],
             "endpoint": request["endpoint"],
             "params": {str(k): str(v) for k, v in request.get("params", {}).items()}}
    return json_hash(value), value


def price_fen(request):
    return PRICES_FEN[request["endpoint"]] * (
        int(request["page_count"]) if request["kind"] == "docparser" else 1)


def load_request_plan(path):
    path = Path(path).resolve()
    requests = E.read_json(path)["requests"]
    ids = [r["request_id"] for r in requests]
    if len(ids) != len(set(ids)):
        raise ValueError(f"Duplicate request_id: {path}")
    for request in requests:
        for field in ("image_path", "pdf_path", "output_raw_part", "combined_output_raw"):
            if request.get(field):
                p = Path(request[field])
                request[field] = str(p if p.is_absolute() else (path.parent / p).resolve())
        if request["endpoint"] not in PRICES_FEN:
            raise ValueError(f"Unsupported endpoint: {request['endpoint']}")
    return requests


def potential_blocks(doc, aux, cfg):
    """Exactly the proven necessary A-side conditions; never inspect U."""
    from baidu_ocr.postprocess import fill_gaps as FG
    from baidu_ocr.postprocess.aux import chars_in, reading_sort
    max_len, min_sim = int(cfg.get("max_len", 2)), float(cfg.get("min_sim", .6))
    reasons = []

    def could_insert(bt, at):
        bn, a = FG.norm(bt), FG._prep(at)
        if not bn or not a:
            return False
        if FG.SequenceMatcher(None, bn, a, autojunk=False).ratio() < min_sim:
            return False
        ins, _, _ = FG.insertions(bn, a)
        return any(1 <= len(x) <= max_len for x in ins.values())

    for b in doc["blocks"]:
        if b["type"] == "seal" or b.get("verification_status") == "rejected":
            continue
        chars = (aux["pages"].get(b["page"]) or {"a_chars": []})["a_chars"]
        if b["type"] == "table":
            for c in (b.get("table") or {}).get("cells") or []:
                if not c.get("bbox") or not FG.norm(c.get("text")):
                    continue
                at = "".join(k["ch"] for k in reading_sort(chars_in(chars, c["bbox"])))
                if could_insert(c["text"], at):
                    reasons.append({"page": b["page"], "block_id": b["id"],
                                    "reason": "table_cell_A_has_possible_allowed_insertion"})
                    break
        elif FG.norm(b.get("text")):
            bb, px = b["bbox"], float(cfg.get("a_pad_x", 10.0))
            at = "".join(k["ch"] for k in reading_sort(chars_in(
                chars, [bb[0]-px, bb[1], bb[2]+px, bb[3]])))
            if could_insert(b["text"], at):
                reasons.append({"page": b["page"], "block_id": b["id"],
                                "reason": "body_A_has_possible_allowed_insertion"})
    return reasons


def plan_segment(sg, selected, requests, work):
    """Requires completed B/P2-A coverage, deliberately does NOT require U."""
    import yaml
    import synth18_combos as C
    from baidu_ocr.postprocess import star
    from baidu_ocr.postprocess.aux import load_aux
    from baidu_ocr.postprocess.pipeline import merged_cfg
    # Orig-A, supplementary rereads and U are later-stage dependencies. The
    # gate itself only requires normalized B plus completed P2-A coverage.
    problems = []
    if not Path(sg["orig_b_doc"]).is_file():
        raise FileNotFoundError(sg["orig_b_doc"])
    doc = E.read_json(sg["orig_b_doc"])
    if {str(p["page_number"]) for p in doc["pages"]} != set(sg["page_map"]):
        problems.append(f"{sg['tag']}: normalized B page set differs from contract")
    summary = E.read_json(Path(sg["p2_scheme_a"]) / "call_summary.json")
    if {str(p["page"]) for p in summary["pages"]} != set(sg["page_map"]):
        problems.append(f"{sg['tag']}: P2-A page set differs from contract")
    for pg in summary["pages"]:
        raw = Path(sg["p2_scheme_a"]) / "raw" / f"p{pg['page']:02d}_main_{pg['route']['api']}.json"
        if not raw.is_file() or E.read_json(raw).get("error_code"):
            problems.append(f"{sg['tag']}: missing/successless P2-A main response {raw}")
        coverage = pg.get("coverage")
        if coverage is None:
            problems.append(f"{sg['tag']}/P2-A/{pg['page']}: coverage selection has not completed")
        elif coverage.get("missing_first_pass", 0) and coverage.get("retry") is None:
            problems.append(f"{sg['tag']}/P2-A/{pg['page']}: selected coverage retry is pending")
        elif coverage.get("retry") is not None:
            retry = Path(sg["p2_scheme_a"]) / "raw" / f"p{pg['page']:02d}_retry_mapped.json"
            if not retry.is_file():
                problems.append(f"{sg['tag']}: missing successful retry mapping {retry}")
    if problems:
        raise ValueError("Gate prerequisite failure:\n" + "\n".join(problems))
    work = Path(work)
    # This file is explicitly an A/B-only planning view. It never replaces an
    # absent required OCR result; actual execution below requires receipts.
    empty = work / "gate_only_no_u.json"
    E.write_json(empty, {"pages": [], "_purpose": "B_A_only_necessary_condition_planning"})
    aux = load_aux(work, doc, a_dir=Path(sg["p2_scheme_a"]), u_raw_path=empty)
    pp = merged_cfg(yaml.safe_load((selected / "config.yaml").read_text())["postprocess"])
    before, prelog = copy.deepcopy(doc), []
    C.image_fill(before, aux, prelog)
    star.apply(before, pp["star"], prelog)
    reasons = potential_blocks(before, aux, pp["fill_gaps"])
    needed_local = {int(x["page"]) for x in reasons}
    needed_ids = {sg["page_map"][str(p)] for p in needed_local}
    tasks = [r for r in requests if r["endpoint"] == "docparser_unlimited"
             and r.get("file_id", r.get("segment")) == sg["tag"]]
    kept = [r for r in tasks if set(r["page_map"].values()) & needed_ids]
    paid_ids = {pid for r in kept for pid in r["page_map"].values()}
    if not needed_ids <= paid_ids:
        raise ValueError(f"U plan does not cover candidate pages: {sorted(needed_ids-paid_ids)}")
    for task in kept:
        if (len(task["page_map"]) != int(task["page_count"])
                or len(task["response_page_map"]) != int(task["page_count"])
                or {str(x) for x in task["response_page_map"].values()} != set(task["page_map"])
                or any(sg["page_map"].get(str(q)) != pid for q, pid in task["page_map"].items())):
            raise ValueError(f"Original U task mapping is inconsistent: {task['request_id']}")
        if E.sha(task["pdf_path"]) != task["input_sha256"]:
            raise ValueError(f"Original complete U task input SHA changed: {task['request_id']}")
    report = {"tag": sg["tag"], "pages": len(sg["page_map"]),
              "U_candidate_page_ids": sorted(needed_ids),
              "U_nonconsumer_pages": len(sg["page_map"]) - len(needed_ids),
              "retained_U_task_ids": [r["request_id"] for r in kept],
              "retained_U_paid_page_ids": sorted(paid_ids),
              "candidate_block_count": len(reasons), "reasons": reasons,
              "gate_uses_U_results": False, "gate_uses_reference": False,
              "original_B_sha256": E.sha(sg["orig_b_doc"]),
              "P2_A_summary_sha256": E.sha(Path(sg["p2_scheme_a"]) / "call_summary.json"),
              "retained_task_input_sha256": {r["request_id"]: r["input_sha256"] for r in kept}}
    E.write_json(work / "gate_plan.json", report)
    return report, kept


def assemble_selected_u(sg, tasks, state_dir, output):
    """Only verified successful receipts; missing/unknown/failed calls fail shut."""
    state_dir = Path(state_dir)
    ledger = E.read_json(state_dir / "ledger.json")
    from .request_cache import LedgerReceiptCache
    cache = LedgerReceiptCache(state_dir)
    pages, original, audit = {}, None, []
    for req in tasks:
        key, expected_identity = identity(req)
        entry = ledger["requests"].get(key)
        if not entry or entry.get("status") != "success":
            raise ValueError(f"Required U receipt not successfully committed: {req['request_id']}")
        payload = cache.get_request(req, verify_input=True)
        receipt = E.read_json(state_dir / "responses" / f"{key}.json")
        payload_sha = json_hash(payload)
        if (payload_sha != receipt.get("payload_sha256")
                or payload_sha != entry.get("response_sha256")):
            raise ValueError(f"U receipt payload checksum mismatch: {req['request_id']}")
        if payload.get("error_code") or len(payload.get("pages", [])) != int(req["page_count"]):
            raise ValueError(f"U receipt API error or incomplete page set: {req['request_id']}")
        if E.sha(req["pdf_path"]) != req["input_sha256"]:
            raise ValueError(f"U task input changed: {req['request_id']}")
        original = copy.deepcopy(payload) if original is None else original
        actual_response_pages = set()
        for pg in payload["pages"]:
            old = str(pg["page_num"])
            if old in actual_response_pages or old not in req["response_page_map"]:
                raise ValueError(f"Duplicate/unmapped U response page: {req['request_id']}/{old}")
            actual_response_pages.add(old)
            local = int(req["response_page_map"][old])
            if local in pages or str(local) not in sg["page_map"]:
                raise ValueError(f"Duplicate/out-of-contract U page: {local}")
            page = copy.deepcopy(pg)
            page["page_num"] = local - 1
            pages[local] = page
        if actual_response_pages != set(req["response_page_map"]):
            raise ValueError(f"U response page mapping incomplete: {req['request_id']}")
        audit.append({"request_id": req["request_id"], "request_key": key,
                      "input_sha256": req["input_sha256"], "payload_sha256": payload_sha,
                      "response_page_map": req["response_page_map"]})
    expected = {int(q) for req in tasks for q in req["page_map"]}
    if set(pages) != expected:
        raise ValueError(f"Selected U task coverage mismatch: {set(pages)^expected}")
    if original is None:
        original = {"_no_tasks_required": True}
    original["pages"] = [pages[q] for q in sorted(pages)]
    original["_candidate_verified_receipts"] = audit
    E.write_json(output, original)
    return expected


@contextmanager
def scheduled_fill(report, paid_local):
    from baidu_ocr.postprocess import fill_gaps
    original_apply, calls = fill_gaps.apply, []
    def apply(doc, cfg, log, aux):
        reasons = potential_blocks(doc, aux, cfg)
        if reasons != report["reasons"]:
            raise ValueError("Actual pre-fill state differs from planned B/A-only gate")
        for page, inputs in aux["pages"].items():
            if int(page) not in paid_local and inputs["u_items"]:
                raise ValueError("Unpaid U content leaked into the execution view")
        allowed = {x["block_id"] for x in reasons}
        subdoc = {**doc, "blocks": [b for b in doc["blocks"] if b["id"] in allowed]}
        calls.append({"candidate_blocks": len(subdoc["blocks"]),
                      "skipped_blocks": len(doc["blocks"])-len(subdoc["blocks"])})
        return original_apply(subdoc, cfg, log, aux)
    fill_gaps.apply = apply
    try:
        yield calls
    finally:
        fill_gaps.apply = original_apply
