"""Derive actual original-page main observations from real packed receipts."""
from __future__ import annotations
import argparse
import copy
import json
import math
from pathlib import Path

from ocr_suite.core import engine as E, u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules.retry import _canonical_response


def shifted(word, x, y):
    if isinstance(word, list):return [shifted(v,x,y) for v in word]
    if not isinstance(word,dict):return copy.deepcopy(word)
    result={k:shifted(v,x,y) for k,v in word.items()}
    if all(k in word for k in ('left','top','width','height')):
        result.update(left=word['left']-x,top=word['top']-y)
    elif 'x' in word and 'y' in word:result.update(x=word['x']-x,y=word['y']-y)
    return result


def geometry_points(value):
    points=[]
    if isinstance(value,dict):
        if all(k in value for k in ('left','top','width','height')):
            x,y,w,h=(value[k] for k in ('left','top','width','height'))
            if any(type(v) not in (int,float) or not math.isfinite(v) for v in (x,y,w,h)) or w<0 or h<0:
                raise ValueError('Invalid geometry')
            points += [(x,y),(x+w,y+h)]
        elif 'x' in value and 'y' in value:
            if any(type(value[k]) not in (int,float) or not math.isfinite(value[k]) for k in ('x','y')):raise ValueError('Invalid vertex')
            points.append((value['x'],value['y']))
        for v in value.values():points += geometry_points(v)
    elif isinstance(value,list):
        for v in value:points += geometry_points(v)
    return points


def split(payload, group):
    if payload.get("direction") not in (None, -1, 0):
        return None, {"reason": "nonzero_global_direction", "direction": payload.get("direction")}
    values = {t["original_request_id"]: [] for t in group["tiles"]}
    for index, word in enumerate(payload["words_result"]):
        if not (word.get("words") or "").strip(): continue
        loc = word.get("location")
        if not loc:return None, {"reason": "word_without_box", "word_index": index}
        points=geometry_points(word)
        # New development ownership protocol uses half the fixed64px white
        # isolation margin, independently of text/confidence/reference scores.
        # Keep actual negative local coordinates; never clip text or geometry.
        matches = [t for t in group["tiles"] if all(t["box_px"][0]-32 <= x <= t["box_px"][2]+32
                   and t["box_px"][1]-32 <= y <= t["box_px"][3]+32 for x,y in points)]
        if len(matches) != 1:return None, {"reason": "word_outside_or_spanning_tile", "word_index": index, "matches": len(matches), "location": loc}
        tile = matches[0];x,y = tile["box_px"][:2]
        values[tile["original_request_id"]].append(shifted(word,x,y))
    return values, None


def materialize(plan_path, state_dir, output, allow_pending=False):
    plan_path = Path(plan_path).resolve();folder = plan_path.parent
    requests = G.load_request_plan(plan_path)
    mappings = {m["request_id"]:m for m in E.read_json(folder/"tile_mapping.json")["groups"]}
    cache = LedgerReceiptCache(state_dir)
    ledger = E.read_json(Path(state_dir)/"ledger.json")
    out = Path(output).resolve();out.mkdir(parents=True,exist_ok=True)
    entries, pending, blocked = {}, [], []
    for request in requests:
        rid = request["request_id"];key,_ = G.identity(request)
        if ledger["requests"].get(key,{}).get("status") != "success":
            if not allow_pending:raise ValueError("Real packed-main receipt required: "+rid)
            pending.append(rid);continue
        group = mappings[rid]
        payload = cache.get_request(request,verify_input=True)
        values, problem = split(payload,group)
        if problem:
            blocked.append({"packed_request_id":rid,"original_request_ids":[t["original_request_id"] for t in group["tiles"]],**problem});continue
        for tile in group["tiles"]:
            old = tile["original_request"];old_id=tile["original_request_id"]
            if E.sha(old["image_path"]) != old["input_sha256"] or E.sha(old["canonical_image_path"]) != old["canonical_sha256"]:
                raise ValueError("Original source raster changed")
            response = {**copy.deepcopy(payload),"words_result":values[old_id],"words_result_num":len(values[old_id]),
                        "_observation_provenance":{"provider":"Baidu_accurate_packed_original_page","actual_request_id":rid,
                          "actual_request_key_sha256":key,"payload_sha256":G.json_hash(payload),"tile_box_px":tile["box_px"],
                          "original_source_request_id":old_id,"encoding":request["encoding"],
                          "confidence":"actual packed API row confidence, not original single-page probability"}}
            mapped = _canonical_response(response,old)
            path = out/"canonical"/(old_id+".json");E.write_json(path,mapped)
            entries[old_id]={"path":str(path),"sha256":E.sha(path),"actual_request_id":rid,"actual_request_key_sha256":key,
                             "original_request":old,"raw_observation_role":"derived_from_real_packed_API_not_a_single_page_receipt"}
    result={"entries":entries,"pending_packed_ids":pending,"blocked_groups":blocked,
            "plan_sha256":E.sha(plan_path),"mapping_sha256":E.sha(folder/"tile_mapping.json"),
            "geometry_protocol":"development_unique_32px_isolation_moat_all_word_char_vertices_unclipped",
            "target_original_receipts_read":False,"old_original_receipts_fabricated":False,"new_API_calls":0}
    E.write_json(out/"response_index.json",result)
    print(json.dumps({"derived_pages":len(entries),"pending":len(pending),"blocked":len(blocked)},ensure_ascii=False))
    return result


if __name__ == "__main__":
    p=argparse.ArgumentParser();p.add_argument("--plan",required=True);p.add_argument("--state-dir",default="test_run/collection");p.add_argument("--out",required=True);p.add_argument("--allow-pending",action="store_true")
    a=p.parse_args();materialize(a.plan,a.state_dir,a.out,a.allow_pending)
