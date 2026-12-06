"""Read NEW mosaic receipts and invert lossless tile translations, offline only.

Derived payloads are not receipts for the old request identities. No old receipt
is read or relabelled, and no source output is made for an unresolved mosaic.
"""
from __future__ import annotations

import argparse
import copy
import math
from pathlib import Path

from ocr_suite.core.request_cache import LedgerReceiptCache, MissingReceipt, UnresolvedRequest
from ocr_suite.rules.retry import _canonical_response
from .plan import DEFAULT_OUT, digest, read, write


class MappingAmbiguity(ValueError):
    pass


def _number(value):
    if type(value) not in (int,float) or not math.isfinite(value):
        raise MappingAmbiguity("Nonfinite or nonnumeric coordinate")
    return value


def _geometry_bounds(value):
    """Validate every returned box/vertex, including character polygons."""
    bounds=[]
    if isinstance(value,dict):
        if all(k in value for k in ("left","top","width","height")):
            x,y,w,h=(_number(value[k]) for k in ("left","top","width","height"))
            if w<0 or h<0:raise MappingAmbiguity("Negative OCR rectangle")
            bounds.extend(((x,y),(x+w,y+h)))
        elif "x" in value and "y" in value:
            bounds.append((_number(value["x"]),_number(value["y"])))
        for child in value.values():bounds.extend(_geometry_bounds(child))
    elif isinstance(value,list):
        for child in value:bounds.extend(_geometry_bounds(child))
    return bounds


def _translate(value,dx,dy):
    if isinstance(value,dict):
        out={k:_translate(v,dx,dy) for k,v in value.items()}
        if all(k in value for k in ("left","top","width","height")):
            out["left"]=value["left"]+dx;out["top"]=value["top"]+dy
        elif "x" in value and "y" in value:
            out["x"]=value["x"]+dx;out["y"]=value["y"]+dy
        return out
    if isinstance(value,list):return [_translate(v,dx,dy) for v in value]
    return copy.deepcopy(value)


MOAT_PROTOCOL = {
    "name": "cross_page_pack_white_moat:2.0",
    "development_revision_after_strict_geometry_smoke": True,
    "basis": "Existing immutable packer allocates32px white padding per tile side; ownership is the tile plus its own disjoint white padding",
    "halo_px": 32,
    "source_pixels_or_text_rewritten": False,
    "negative_local_coordinates": "Preserve actual API coordinates, do not clip or fabricate source pixels",
    "whole_word_char_vertex_unique_ownership": True,
    "global_nonzero_direction": "blocked",
    "reference_or_prediction_read_for_selection": False,
    "prior_strict_protocol_and_results_preserved": True,
}


def split_payload(payload,placements,*,detect_direction):
    """Own only one tile's disjoint32px white isolation region, never split text."""
    if not isinstance(payload,dict) or payload.get("error_code") or not isinstance(payload.get("words_result"),list):
        raise MappingAmbiguity("No successful image payload")
    if detect_direction=="true" and payload.get("direction",-1) not in (-1,0):
        raise MappingAmbiguity("Nonzero global orientation is unsafe for mixed tiles")
    halos=[]
    for placement in placements:
        x0,y0,x1,y1=placement["mosaic_box"]
        halo=[x0-32,y0-32,x1+32,y1+32]
        if x0<32 or y0<32:raise MappingAmbiguity("No declared full white outer padding")
        for old in halos:
            if max(halo[0],old[0])<min(halo[2],old[2]) and max(halo[1],old[1])<min(halo[3],old[3]):
                raise MappingAmbiguity("Tile isolation regions overlap")
        halos.append(halo)
    outputs={p["source_key"]:{**copy.deepcopy(payload),"words_result":[],"words_result_num":0} for p in placements}
    for word in payload["words_result"]:
        if not isinstance(word,dict) or not word.get("location"):
            raise MappingAmbiguity("A word lacks its ownership rectangle")
        points=_geometry_bounds(word)
        if not points:raise MappingAmbiguity("A word has no finite geometry")
        owners=[]
        for p,halo in zip(placements,halos):
            x0,y0,x1,y1=halo
            if all(x0<=x<=x1 and y0<=y<=y1 for x,y in points):owners.append(p)
        if len(owners)!=1:
            raise MappingAmbiguity("Word/character/vertex leaves unique tile isolation region")
        owner=owners[0];x,y=owner["mosaic_box"][:2]
        outputs[owner["source_key"]]["words_result"].append(_translate(word,-x,-y))
    for result in outputs.values():result["words_result_num"]=len(result["words_result"])
    return outputs


def verify_white_moats(request,placements):
    from PIL import Image
    with Image.open(request["image_path"]) as image:
        for p in placements:
            x0,y0,x1,y1=p["mosaic_box"]
            if x1+32>image.width or y1+32>image.height:raise MappingAmbiguity("Tile white padding outside submitted canvas")
            strips=[[x0-32,y0-32,x1+32,y0],[x0-32,y1,x1+32,y1+32],
                    [x0-32,y0,x0,y1],[x1,y0,x1+32,y1]]
            for box in strips:
                extrema=image.crop(box).getextrema()
                pairs=[extrema] if image.mode=="L" else extrema
                if any(a!=255 or b!=255 for a,b in pairs):raise MappingAmbiguity("Tile declared white padding has source ink")


def materialize(plan_path, mapping_path, state_dir, out, *, allow_pending=False):
    out=Path(out).resolve()
    if not out.is_relative_to(DEFAULT_OUT.resolve()):raise ValueError("Output must remain in cross_page_pack")
    plan_path,mapping_path=Path(plan_path).resolve(),Path(mapping_path).resolve()
    plan,mapping=read(plan_path),read(mapping_path)
    report=read(plan_path.parent/"planning_report.json")
    if digest(mapping_path)!=report["mapping_sha256"]:
        raise ValueError("Frozen translation mapping changed")
    if plan_path.name=="request_plan.json" and digest(plan_path)!=report["request_plan_sha256"]:
        raise ValueError("Frozen request plan changed")
    if digest(plan["protocol_path"])!=plan["protocol_sha256"] or mapping["protocol_sha256"]!=plan["protocol_sha256"]:
        raise ValueError("Frozen protocol changed")
    for path,expected in plan["source_files_pinned"].items():
        if digest(path)!=expected:raise ValueError("Pinned source plan/config/schedule changed")
    by_request={}
    for p in mapping["placements"]:by_request.setdefault(p["packed_request_id"],[]).append(p)
    cache=LedgerReceiptCache(state_dir);index={};opened=[];pending=[];blocked=[];proof=[]
    for req in plan["requests"]:
        if req["request_id"] not in by_request:raise ValueError("Mosaic has no mapping")
        placements=by_request[req["request_id"]]
        verify_white_moats(req,placements)
        try:
            payload=cache.get_request(req,verify_input=True)
        except (MissingReceipt,UnresolvedRequest) as exc:
            pending.append({"request_id":req["request_id"],"status":type(exc).__name__,"source_keys":[p["source_key"] for p in placements]})
            continue
        opened.append(req["request_id"])
        try:
            outputs=split_payload(payload,placements,detect_direction=req["params"].get("detect_direction","false"))
        except MappingAmbiguity as exc:
            blocked.append({"request_id":req["request_id"],"reason":str(exc),"source_keys":[p["source_key"] for p in placements]})
            continue
        for p in placements:
            source=p["source"]
            if digest(source["image_path"])!=source["input_sha256"]:raise ValueError("Old submitted canvas changed")
            raw=outputs[p["source_key"]]
            raw_path=out/"submitted_canvas"/(p["source_key"]+".json")
            # Source identity is provenance, never forged as the new receipt identity.
            lineage={"new_packed_request_id":req["request_id"],"new_input_sha256":req["input_sha256"],
                "old_source_key":p["source_key"],"old_input_sha256":source["input_sha256"],
                "source_to_mosaic":p["source_to_mosaic"],"actual_log_id":payload.get("log_id"),
                "derived_not_an_old_request_receipt":True,"moat_protocol":MOAT_PROTOCOL,"moat_protocol_sha256":digest(Path(__file__).with_name("moat_v2_protocol.json"))}
            write(raw_path,{**raw,"_cross_page_pack":lineage})
            for alias in source["aliases"]:
                oldreq=alias["request"]
                if digest(oldreq["canonical_image_path"])!=oldreq["canonical_sha256"]:raise ValueError("Old canonical canvas changed")
                canonical=_canonical_response(raw,oldreq)
                path=out/"canonical_canvas"/alias["cohort"]/(oldreq["request_id"]+".json")
                write(path,{**canonical,"_cross_page_pack":lineage})
                key=alias["cohort"]+"/"+oldreq["request_id"]
                if key in index:raise ValueError("Duplicate old source alias")
                index[key]={"canonical_response":str(path),"submitted_response":str(raw_path),
                    "source_key":p["source_key"],"packed_request_id":req["request_id"],
                    "source_metadata":alias["source"],"request":oldreq,
                    "old_mapping_unchanged":True,"old_receipt_used":False}
            proof.append({**lineage,"split_word_count":len(raw["words_result"]),"alias_count":len(source["aliases"])})
    summary={"schema":1,"network_calls":0,"mapping_protocol":MOAT_PROTOCOL,"opened_new_receipt_ids":opened,"old_receipts_opened":False,
        "request_plan_sha256":digest(plan_path),"mapping_sha256":digest(mapping_path),
        "pending":pending,"blocked":blocked,"derived_old_alias_count":len(index),
        "fixed_selected_input_receipts_complete":not pending and not blocked,
        "causal_U_and_reread_reselection_complete":False,"supplemental_complete":False,
        "quality_verified":False,"new_receipt_lineage":proof,"responses":index}
    write(out/"response_index.json",summary)
    if (pending or blocked) and not allow_pending:
        raise RuntimeError("New mosaic receipts missing or ambiguous; see response_index.json, no free fallback")
    return summary


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--plan",default=str(DEFAULT_OUT/"request_plan.json"));ap.add_argument("--mapping",default=str(DEFAULT_OUT/"mapping.json"))
    ap.add_argument("--state-dir",required=True);ap.add_argument("--out",default=str(DEFAULT_OUT/"derived"));ap.add_argument("--allow-pending",action="store_true")
    a=ap.parse_args();r=materialize(a.plan,a.mapping,a.state_dir,a.out,allow_pending=a.allow_pending)
    print({k:v for k,v in r.items() if k not in {"responses","new_receipt_lineage"}})
