"""Lossless unique-tile inverse mapping; copied implementation, no history imports."""
from __future__ import annotations
import copy,math
from PIL import Image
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
