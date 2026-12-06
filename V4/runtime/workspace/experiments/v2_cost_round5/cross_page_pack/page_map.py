"""Record the full inverse pixel chain to source pages, without OCR or gold text."""
from __future__ import annotations
import argparse
from pathlib import Path

import cv2
import numpy as np

from ocr_suite.core import engine as E
from .plan import DEFAULT_OUT,RUNS,digest,read,write


def _affine_to_mosaic(affine,tx,ty,sx,sy):
    # canonical = (mosaic - translation) * submitted-to-canonical scale.
    a,b,c,d,e,f=affine
    return [a*sx,b*sy,c-a*sx*tx-b*sy*ty,d*sx,e*sy,f-d*sx*tx-e*sy*ty]


def build(mapping_path=DEFAULT_OUT/"mapping.json",out=DEFAULT_OUT/"inverse_page_mapping.json"):
    mapping=read(mapping_path);contracts={};pinned={}
    for cohort in ("original","external","holdout"):
        cfg_path=RUNS/cohort/"worker_config.json";cfg=read(cfg_path)
        contracts[cohort]={s["tag"]:s for s in E.contract(cfg["contract"])["segments"]}
        pinned[cfg["contract"]]=digest(cfg["contract"])
    rows=[]
    for placement in mapping["placements"]:
        tx,ty=placement["mosaic_box"][:2]
        for alias in placement["source"]["aliases"]:
            req,source=alias["request"],alias["source"]
            sg=contracts[alias["cohort"]][req["segment"]]
            page_id=sg["page_map"][str(req["page"])];sx=req["scale_to_canonical"]["x"];sy=req["scale_to_canonical"]["y"]
            row={"cohort":alias["cohort"],"request_id":req["request_id"],"source_key":placement["source_key"],
                "packed_request_id":placement["packed_request_id"],"file_id":sg["tag"],"page_id":page_id,
                "local_page":req["page"],"original_pdf":sg["pdf"],"source_kind":req["kind"],
                "render_dpi":200,"px_to_pt":72/200,"pieces":[],
                "inverse_chain":"mosaic translation inverse -> original submitted API canvas -> original canonical canvas -> source page pixels"}
            if req["kind"] in {"coverage_retry","reread"}:
                scale=source["scale"]
                for i,m in enumerate(source["metas"]):
                    x,y=m["src"][:2];dx,dy=m["dst"][:2]
                    affine=[1/scale,0,x-dx/scale,0,1/scale,y-dy/scale]
                    row["pieces"].append({"piece_index":i,"canonical_box":m["dst"],"page_crop_box":m["src"],
                        "canonical_to_page_px_affine":affine,
                        "mosaic_to_page_px_affine":_affine_to_mosaic(affine,tx,ty,sx,sy)})
                row["ownership_rule"]="Frozen A.map_back: first dst rectangle containing word center with +/-5px tolerance"
                row["rounding_rule"]="Frozen _canonical_response rounds scaled fields, then A.map_back rounds locations/chars/vertices"
            else:
                box=source["unit"]["box_px"];x0,y0,x1,y1=box
                render=Path(sg["render_dir"])/f"page-{req['page']:04d}.png"
                gray=cv2.imread(str(render),cv2.IMREAD_GRAYSCALE)
                if gray is None:raise ValueError("Source page render missing")
                pinned[str(render)]=digest(render)
                px,py=max(0,x0-6),max(0,y0-6)
                crop=gray[py:y1+6,px:x1+6];h,w=crop.shape
                variant=source["variant"]
                if variant=="cw":
                    image=cv2.rotate(crop,cv2.ROTATE_90_CLOCKWISE)
                    pieces=[{"canonical_box":[40,40,40+2*h,40+2*w],"page_crop_box":[px,py,px+w,py+h],
                        "canonical_to_page_px_affine":[0,.5,px-20,-.5,0,py+h+20]}]
                elif variant=="ccw":
                    image=cv2.rotate(crop,cv2.ROTATE_90_COUNTERCLOCKWISE)
                    pieces=[{"canonical_box":[40,40,40+2*h,40+2*w],"page_crop_box":[px,py,px+w,py+h],
                        "canonical_to_page_px_affine":[0,-.5,px+w+20,.5,0,py-20]}]
                elif variant=="stack":
                    ink=(crop<140).any(1);runs=[];start=None
                    for i,flag in enumerate(list(ink)+[False]):
                        if flag and start is None:start=i
                        elif not flag and start is not None:runs.append((start,i));start=None
                    if len(runs)<2:raise ValueError("Stack source no longer has >=2 ink runs")
                    hh=max(e-s for s,e in runs)+8;images=[];pieces=[]
                    for j,(s,e) in enumerate(runs):
                        top=(hh-(e-s))//2
                        images.append(cv2.copyMakeBorder(crop[s:e],top,hh-(e-s)-top,3,3,cv2.BORDER_CONSTANT,value=255))
                        left=j*(w+6)+3
                        pieces.append({"canonical_box":[40+2*left,40+2*top,40+2*(left+w),40+2*(top+e-s)],
                            "page_crop_box":[px,py+s,px+w,py+e],
                            "canonical_to_page_px_affine":[.5,0,px-20-left,0,.5,py+s-20-top]})
                    image=np.hstack(images)
                else:raise ValueError("Unknown vertical variant")
                image=cv2.resize(image,None,fx=2,fy=2,interpolation=cv2.INTER_CUBIC)
                expected=np.full((image.shape[0]+80,image.shape[1]+80),255,np.uint8)
                expected[40:40+image.shape[0],40:40+image.shape[1]]=image
                actual=cv2.imread(req["canonical_image_path"],cv2.IMREAD_GRAYSCALE)
                if actual is None or expected.shape!=actual.shape or not np.array_equal(actual,expected):
                    raise ValueError("Reconstructed vertical crop no longer equals frozen canvas pixels")
                for i,piece in enumerate(pieces):
                    piece["piece_index"]=i
                    piece["mosaic_to_page_px_affine"]=_affine_to_mosaic(piece["canonical_to_page_px_affine"],tx,ty,sx,sy)
                row["pieces"]=pieces;row["vertical_strip_box_px"]=box;row["vertical_variant"]=variant
                row["ownership_rule"]="CW/CCW use inverse rotated rectangle boundaries; stack is piecewise: preserve each original ink-run crop"
                row["rounding_rule"]="Continuous pixel-boundary affine; existing V.apply consumes original strip box, not synthesized per-word page positions"
                row["vertical_canvas_reconstructed_pixels_equal"]=True
            rows.append(row)
    result={"schema":1,"network_calls":0,"mapping_sha256":digest(mapping_path),"source_contracts_and_renders_pinned":pinned,
        "alias_count":len(rows),"aliases":rows,"reads_OCR_payloads":False,"reads_references":False}
    out=Path(out).resolve()
    if not out.is_relative_to(DEFAULT_OUT.resolve()):raise ValueError("Write outside experimental output")
    write(out,result)
    return {"alias_count":len(rows),"vertical_aliases_pixel_verified":sum(r.get("vertical_canvas_reconstructed_pixels_equal",False) for r in rows),
        "out":str(out),"sha256":digest(out)}


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("--mapping",default=str(DEFAULT_OUT/"mapping.json"));ap.add_argument("--out",default=str(DEFAULT_OUT/"inverse_page_mapping.json"))
    a=ap.parse_args();print(build(a.mapping,a.out))
