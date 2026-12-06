#!/usr/bin/env python3
"""Offline API-input adaptation and verified ingestion for frozen crop requests.

The original crop/composite pixels and crop-to-page mapping are immutable. API
compatibility images map back to that canvas first, then the original map_back
maps the canvas coordinates to the 200DPI source page. This file has no API calls.
"""
from __future__ import annotations
import argparse
import base64
import copy
import hashlib
import json
import math
from pathlib import Path
from urllib.parse import urlencode

from PIL import Image

BASE = Path(__file__).resolve().parent


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def save(p, obj):
    from collect_baidu import atomic_json
    atomic_json(p, obj)


def sha(p):
    h = hashlib.sha256()
    with Path(p).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def adapt_one(req, out):
    image = Path(req["image_path"]).resolve()
    if sha(image) != req["image_sha256"]:
        raise RuntimeError("原补读crop SHA已变化，拒绝适配")
    api = req["endpoint"]
    max_edge, max_form = (4096, 8 * 1024 * 1024) if api == "general" else (8192, 10 * 1024 * 1024)
    if api not in {"general", "accurate"}:
        raise RuntimeError("补读接口不在允许范围")
    params = copy.deepcopy(req["params"])
    form_size = lambda p: len(urlencode({"image": base64.b64encode(Path(p).read_bytes()).decode("ascii"), **params}).encode())
    with Image.open(image) as im:
        im.load()
        width, height = im.size
        factor = min(1.0, max_edge / width, max_edge / height)
        target = (max(1, round(width * factor)), max(1, round(height * factor)))
        transforms = []
        adapted = image
        if factor < 1 or form_size(image) > max_form:
            work = im.convert("RGB")
            if factor < 1:
                work = work.resize(target, Image.Resampling.LANCZOS)
                transforms.append(f"long_edge_resize_to_{max_edge}")
            adapted = out / "api_images" / (req["request_id"] + ".jpg")
            adapted.parent.mkdir(parents=True, exist_ok=True)
            for quality in (95, 90, 85, 80, 75, 70, 60, 50):
                work.save(adapted, format="JPEG", quality=quality, optimize=True)
                if form_size(adapted) <= max_form:
                    break
            transforms.append(f"jpeg_quality_{quality}")
    actual_form = form_size(adapted)
    if actual_form > max_form or max(target) > max_edge:
        raise RuntimeError("补读API兼容副本仍超限；保留原crop，未提交")
    rid = req["request_id"]
    return {"request_id": rid, "kind": req["kind"], "endpoint": api, "params": params,
        "segment": req["segment"], "page": req["page"], "image_path": str(adapted),
        "input_sha256": sha(adapted), "canonical_image_path": str(image), "canonical_sha256": sha(image),
        "canonical_width": width, "canonical_height": height, "request_width": target[0], "request_height": target[1],
        "scale_to_canonical": {"x": width / target[0], "y": height / target[1]},
        "compatibility_transforms": transforms, "form_encoded_bytes": actual_form,
        "form_byte_limit": max_form, "longest_edge_limit": max_edge,
        "api_raw_output": str(out / "api_raw" / (rid + ".json")),
        "canonical_raw_output": str(out / "canonical_responses" / (rid + ".json")),
        "source_kind": req["kind"]}


def prepare(source_plan, out):
    source_plan = Path(source_plan).resolve()
    out = Path(out).resolve()
    original = load(source_plan)
    reqs = [adapt_one(r, out) for r in original["requests"]]
    plan = {"schema": 1, "network_calls": 0, "source_plan": str(source_plan), "source_plan_sha256": sha(source_plan),
            "coordinate_chain": "API pixels -> original crop/composite canvas -> original A.map_back -> 200DPI page",
            "requests": reqs}
    target = out / "request_plan.json"
    save(target, plan)
    return {"requests": len(reqs), "adapted": sum(bool(r["compatibility_transforms"]) for r in reqs), "plan": str(target)}


def verified_canonical_responses(plan_path, state_dir):
    """Check immutable API receipt and canonical mapping before original ingestion."""
    from collect_baidu import request_identity, json_hash
    from prepare_pipeline_cache import mapped_response
    plan = load(plan_path)
    if sha(plan["source_plan"]) != plan["source_plan_sha256"]:
        raise RuntimeError("补读原始计划SHA变化")
    ledger = load(Path(state_dir) / "ledger.json") if plan["requests"] else {"requests": {}}
    responses = {}
    for req in plan["requests"]:
        key, identity = request_identity(req)
        receipt = load(Path(state_dir) / "responses" / (key + ".json"))
        if receipt.get("identity") != identity or receipt.get("payload_sha256") != json_hash(receipt.get("payload")):
            raise RuntimeError("补读成功receipt身份或内容校验失败")
        entry = ledger["requests"].get(key)
        if not entry or entry.get("committed_fen", 0) != entry.get("cost_fen"):
            raise RuntimeError("补读账本尚未确认成功费用，不标完成")
        payload = receipt["payload"]
        if payload.get("error_code") or not isinstance(payload.get("words_result"), list):
            raise RuntimeError("补读缓存是错误响应")
        if sha(req["image_path"]) != req["input_sha256"] or sha(req["canonical_image_path"]) != req["canonical_sha256"]:
            raise RuntimeError("补读图片SHA变化")
        expected = mapped_response(payload, req)
        canonical = load(req["canonical_raw_output"])
        if json_hash(canonical) != json_hash(expected):
            raise RuntimeError("API响应到crop canvas的映射结果校验失败")
        responses[req["request_id"]] = req["canonical_raw_output"]
    return plan, responses


def prepare_s6_inputs(contract_path):
    """Work around an existing frozen-code null comparison only for empty reads.

    Original reread.apply already skips empty r_text. Frozen S6 requires nonempty
    r_text but compares pr first, so empty reads with pr=None crash. Excluding
    those non-candidates from a separate S6-only input changes no accepted text.
    Nonempty reads without a finite probability stop for review; none is invented.
    """
    path = Path(contract_path).resolve()
    c = load(path)
    logs = []
    for sg in c["segments"]:
        rr_path = Path(sg["reread_results"])
        if not rr_path.is_absolute():
            rr_path = path.parent / rr_path
        result = load(rr_path)
        keep, excluded = [], []
        for u in result["units"]:
            if not (u.get("r_text") or "").strip():
                excluded.append({"id": u.get("id"), "page": u["page"], "reason": "empty_r_text_already_inadmissible_in_original_R_apply_and_S6"})
                continue
            pr = u.get("pr")
            if not isinstance(pr, (int, float)) or not math.isfinite(pr):
                raise RuntimeError(f"{sg['tag']}: 非空补读缺少有限置信度，未伪造概率，需复核原响应")
            keep.append(u)
        target = rr_path.with_name(rr_path.stem + "_s6_compatible.json")
        compatible = {**result, "units": keep, "_source_sha256": sha(rr_path), "_excluded_empty_units": excluded}
        save(target, compatible)
        sg["fusion_reread_results"] = str(target)
        logs.append({"segment": sg["tag"], "source_sha256": sha(rr_path), "source_units": len(result["units"]),
                     "kept_units": len(keep), "excluded_empty_units": excluded})
    save(path, c)
    save(path.parent / "s6_input_compatibility.json", {"changes_algorithm_source": False, "invented_probabilities": False, "segments": logs})
    return logs


def ingest(plan_path, contract_path, state_dir):
    plan, responses = verified_canonical_responses(plan_path, state_dir)
    source = load(plan["source_plan"])
    if set(responses) != {r["request_id"] for r in source["requests"]}:
        raise RuntimeError("补读请求集合不一致，不标完成")
    response_index = Path(plan_path).resolve().parent / "verified_response_index.json"
    save(response_index, responses)
    import v1_v2_runner as runner
    runner.install_offline_guard()
    runner.prepare_modules("V1")
    c = runner.contract(contract_path)
    runner.ingest_supplemental(c, plan["source_plan"], response_index)
    prepare_s6_inputs(contract_path)
    final = load(contract_path)
    for sg in final["segments"]:
        sg["supplemental_complete"] = True
    save(contract_path, final)
    return {"verified_requests": len(responses), "segments": len(final["segments"]), "network_calls": 0}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("stage", choices=["prepare", "ingest", "s6-inputs"])
    ap.add_argument("--source-plan")
    ap.add_argument("--out")
    ap.add_argument("--plan")
    ap.add_argument("--contract")
    ap.add_argument("--state-dir", default=str(BASE / "collection"))
    a = ap.parse_args()
    if a.stage == "prepare":
        if not a.source_plan or not a.out:
            ap.error("prepare requires --source-plan and --out")
        result = prepare(a.source_plan, a.out)
    elif a.stage == "ingest":
        if not a.plan or not a.contract:
            ap.error("ingest requires --plan and --contract")
        result = ingest(a.plan, a.contract, a.state_dir)
    else:
        if not a.contract:
            ap.error("s6-inputs requires --contract")
        logs = prepare_s6_inputs(a.contract)
        result = {"segments": len(logs), "excluded_empty_units": sum(len(x["excluded_empty_units"]) for x in logs)}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
