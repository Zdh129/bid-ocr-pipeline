"""Offline, lossless, no-rotation packing of retained 1.1 supplemental images.

No OCR payload, text, reference or ledger is opened by this planner. A changed
bitmap is always a new request; only the central budgeted collector may submit it.
"""
from __future__ import annotations

import argparse
import base64
from collections import Counter, defaultdict
import hashlib
import io
import json
import math
from pathlib import Path
from urllib.parse import urlencode

from PIL import Image
from ocr_suite.core import u_gate as G

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUT = ROOT / "test_run/v2_cost_round5/cross_page_pack"
RUNS = ROOT / "test_run/v2_cost_round4/integrated_1_1/runs"
MAX_EDGE = 8192
MAX_FORM = 10_000_000
PAD = 32  # Full source canvas plus a 32px white moat on every side.
ESTIMATED_BIN_FORM = 9_200_000


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def form_bytes(raw, params):
    return len(urlencode({"image": base64.b64encode(raw).decode("ascii"), **params}).encode("ascii"))


def collect_sources(runs=RUNS):
    """Deduplicate by exact endpoint + params + submitted bytes, keep all aliases."""
    sources, pinned = {}, {}
    for cohort in ("original", "external", "holdout"):
        cfg_path = Path(runs) / cohort / "worker_config.json"
        schedule_path = cfg_path.with_name("request_schedule.json")
        cfg, schedule = read(cfg_path), read(schedule_path)
        api_path = Path(cfg["supplemental_plan"])
        api = read(api_path)
        source_path = Path(api["source_plan"])
        if not source_path.is_absolute():
            source_path = (api_path.parent / source_path).resolve()
        if digest(source_path) != api["source_plan_sha256"]:
            raise ValueError("Supplemental source metadata changed")
        original = {r["request_id"]: r for r in read(source_path)["requests"]}
        selected = set(schedule["request_ids"])
        for p in (cfg_path, schedule_path, api_path, source_path):
            pinned[str(p.resolve())] = digest(p)
        for req in G.load_request_plan(api_path):
            if req["request_id"] not in selected:
                continue
            if req["endpoint"] != "accurate" or req["kind"] not in {"coverage_retry", "reread", "vertical"}:
                raise ValueError("Unexpected retained supplemental kind")
            if digest(req["image_path"]) != req["input_sha256"]:
                raise ValueError("Submitted source bitmap changed")
            if digest(req["canonical_image_path"]) != req["canonical_sha256"]:
                raise ValueError("Canonical source bitmap changed")
            key, identity = G.identity(req)
            meta = original[req["request_id"]]
            alias = {"cohort": cohort, "request": req, "source": meta,
                     "api_plan_path": str(api_path.resolve()), "source_plan_path": str(source_path.resolve())}
            with Image.open(req["image_path"]) as image:
                size, mode = image.size, image.mode
            if size != (req["request_width"], req["request_height"]):
                raise ValueError("Submitted dimensions disagree with frozen request")
            if mode not in {"RGB", "L"}:
                raise ValueError("Unsupported source pixel mode; no silent conversion")
            value = sources.setdefault(key, {"source_key": key, "identity": identity,
                "image_path": req["image_path"], "input_sha256": req["input_sha256"],
                "width": size[0], "height": size[1], "mode": mode,
                "form_encoded_bytes": form_bytes(Path(req["image_path"]).read_bytes(), req["params"]),
                "aliases": []})
            value["aliases"].append(alias)
    for value in sources.values():
        kinds = {a["request"]["kind"] for a in value["aliases"]}
        if len(kinds) != 1:
            raise ValueError("Identity shared across different causal stages; replan explicitly")
        kind = next(iter(kinds))
        variants = sorted({a["source"].get("variant", "none") for a in value["aliases"]})
        # Preserve the causal split: coverage/vertical must precede U and reread selection.
        value["kind"] = kind
        value["variants"] = variants
        value["packing_group"] = json.dumps({"endpoint": value["identity"]["endpoint"],
            "params": value["identity"]["params"], "kind": kind, "mode": value["mode"],
            "vertical_variants": variants if kind == "vertical" else []}, sort_keys=True)
    return list(sources.values()), pinned


def intersects(a, b):
    return a[0] < b[0]+b[2] and b[0] < a[0]+a[2] and a[1] < b[1]+b[3] and b[1] < a[1]+a[3]


def contains(a, b):
    return a[0] <= b[0] and a[1] <= b[1] and a[0]+a[2] >= b[0]+b[2] and a[1]+a[3] >= b[1]+b[3]


class Bin:
    """Nonrotating MaxRects with a heuristic encoded-byte budget."""
    def __init__(self):
        self.free = [(0, 0, MAX_EDGE, MAX_EDGE)]
        self.placed = []
        self.estimated_form = 0

    def score(self, source, byte_limit=ESTIMATED_BIN_FORM):
        if self.estimated_form + source["form_encoded_bytes"] > byte_limit and self.placed:
            return None
        w, h = source["width"] + 2*PAD, source["height"] + 2*PAD
        choices = [(min(f[2]-w, f[3]-h), max(f[2]-w, f[3]-h), f[1], f[0], i)
                   for i, f in enumerate(self.free) if w <= f[2] and h <= f[3]]
        return min(choices) if choices else None

    def add(self, source, score):
        f = self.free[score[-1]]
        used = (f[0], f[1], source["width"]+2*PAD, source["height"]+2*PAD)
        new = []
        for rect in self.free:
            if not intersects(rect, used):
                new.append(rect)
                continue
            x,y,w,h = rect; a,b,c,d = used
            if a > x: new.append((x,y,a-x,h))
            if a+c < x+w: new.append((a+c,y,x+w-a-c,h))
            if b > y: new.append((x,y,w,b-y))
            if b+d < y+h: new.append((x,b+d,w,y+h-b-d))
        # MaxRects free rectangles may overlap; discard contained duplicates.
        unique = list(dict.fromkeys(new))
        self.free = [a for i,a in enumerate(unique) if not any(i != j and contains(b,a) for j,b in enumerate(unique))]
        self.placed.append({"source": source, "x": used[0]+PAD, "y": used[1]+PAD})
        self.estimated_form += source["form_encoded_bytes"]


def pack(sources, byte_limit=ESTIMATED_BIN_FORM):
    methods = (
        lambda s:(-s["height"],-s["width"],s["source_key"]),
        lambda s:(-max(s["width"],s["height"]),-s["width"]*s["height"],s["source_key"]),
        lambda s:(-s["form_encoded_bytes"],-s["height"],s["source_key"]),
        lambda s:(-s["width"]*s["height"],-s["height"],s["source_key"]),
    )
    choices = []
    for method in methods:
        bins = []
        for source in sorted(sources, key=method):
            candidates = [(b.score(source, byte_limit),i) for i,b in enumerate(bins)]
            candidates = [(score,i) for score,i in candidates if score is not None]
            if candidates:
                score,i = min(candidates)
            else:
                bins.append(Bin()); i=len(bins)-1; score=bins[i].score(source,byte_limit)
            if score is None:
                raise ValueError("Full source image plus isolation moat exceeds official edge bound")
            bins[i].add(source,score)
        choices.append(bins)
    return min(choices,key=lambda bs:(len(bs), sum(max(p["x"]+p["source"]["width"]+PAD for p in b.placed)*max(p["y"]+p["source"]["height"]+PAD for p in b.placed) for b in bs)))


def encode_bin(bin_):
    width = max(p["x"]+p["source"]["width"]+PAD for p in bin_.placed)
    height = max(p["y"]+p["source"]["height"]+PAD for p in bin_.placed)
    mode = bin_.placed[0]["source"]["mode"]
    image = Image.new(mode, (width,height), color=255 if mode == "L" else (255,255,255))
    for p in bin_.placed:
        with Image.open(p["source"]["image_path"]) as tile:
            tile.load()
            if tile.mode != mode: raise ValueError("Mode changed")
            image.paste(tile,(p["x"],p["y"]))
    stream = io.BytesIO()
    image.save(stream,format="PNG",compress_level=6)
    raw = stream.getvalue()
    params = bin_.placed[0]["source"]["identity"]["params"]
    return image,raw,form_bytes(raw,params)


def encode_split(bin_):
    image, raw, size = encode_bin(bin_)
    if size <= MAX_FORM:
        yield bin_, image, raw, size
        return
    image.close()
    if len(bin_.placed) == 1:
        raise ValueError("A lossless re-encoded singleton exceeds form limit; do not resize")
    # No API result is used here. Split by bytes, then repack without changing pixels.
    ordered = sorted((p["source"] for p in bin_.placed),key=lambda s:(-s["form_encoded_bytes"],s["source_key"]))
    half = sum(s["form_encoded_bytes"] for s in ordered)/2
    left,right = [],[];total = 0
    for s in ordered:
        if total < half or not left: left.append(s);total += s["form_encoded_bytes"]
        else:right.append(s)
    if not right: right.append(left.pop())
    for subset in (left,right):
        for sub in pack(subset):
            yield from encode_split(sub)


def build(out=DEFAULT_OUT, runs=RUNS):
    out = Path(out).resolve()
    if not out.is_relative_to(DEFAULT_OUT.resolve()):
        raise ValueError("All experimental writes must remain in round5/cross_page_pack")
    out.mkdir(parents=True,exist_ok=True)
    protocol = {"schema":1,"experiment":"whole_canvas_cross_page_lossless_v1",
        "official_spec_url":"https://ai.baidu.com/ai-doc/OCR/tk3h7y2aq",
        "official_image_limits":{"min_edge":15,"max_edge":MAX_EDGE,"max_form_bytes_conservative":MAX_FORM},
        "padding_each_side_px":PAD,"rotations":False,"resizing":False,"encoding":"lossless PNG same pixel mode",
        "grouping":"exact endpoint/full params plus causal kind and vertical variant, no cross-stage merging",
        "reads_provider_payloads":False,"reads_text_or_references":False,"submits_API":False,
        "smoke_selection":"First deterministic packed request per causal/variant group; select before OCR results",
        "ambiguity_policy":"cross-tile word/char/vertex or nonzero global rotation => unresolved, no silent split or old-response fallback",
        "admission":"New successful identity-verified receipts and full route replay required; no advance quality claim"}
    protocol_path = out / "protocol_before_receipts.json"
    if protocol_path.exists() and read(protocol_path) != protocol:
        raise ValueError("Frozen protocol differs; use a new experiment")
    write(protocol_path,protocol)
    sources,pinned=collect_sources(runs)
    groups=defaultdict(list)
    for source in sources:groups[source["packing_group"]].append(source)
    requests=[];placements=[];statistics=[]
    for group_no,(group,values) in enumerate(sorted(groups.items()),1):
        initial=pack(values)
        actual=[]
        for b in initial:
            actual.extend(encode_split(b))
        for bin_no,(b,image,raw,form_size) in enumerate(actual,1):
            rid=f"R5_XPACK_g{group_no:02d}_{bin_no:03d}"
            path=out/"images"/(rid+".png");path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
            # Verify the submitted mosaic contains every original submitted RGB/L pixel.
            with Image.open(path) as encoded:
                encoded.load()
                for p in b.placed:
                    source=p["source"];box=(p["x"],p["y"],p["x"]+source["width"],p["y"]+source["height"])
                    with Image.open(source["image_path"]) as tile:
                        tile.load()
                        if encoded.crop(box).tobytes()!=tile.tobytes():raise ValueError("Source pixels changed")
                    placements.append({"packed_request_id":rid,"source_key":source["source_key"],
                        "mosaic_box":list(box),"source_box":[0,0,source["width"],source["height"]],
                        "source_to_mosaic":{"scale_x":1,"scale_y":1,"translate_x":p["x"],"translate_y":p["y"],"rotation":0},
                        "source":source})
            params=b.placed[0]["source"]["identity"]["params"]
            req={"request_id":rid,"kind":"cross_page_pack","endpoint":"accurate","params":params,
                "segment":"R5_XPACK","page":0,"image_path":str(path),"input_sha256":hashlib.sha256(raw).hexdigest(),
                "request_width":image.width,"request_height":image.height,"form_encoded_bytes":form_size,
                "form_byte_limit":MAX_FORM,"longest_edge_limit":MAX_EDGE,"source_kind":values[0]["kind"],
                "packing_group":json.loads(group),"source_unique_requests":len(b.placed),
                "cost_fen":4,"fee_units":1,"api_raw_output":str(out/"api_raw"/(rid+".json"))}
            if max(image.size)>MAX_EDGE or min(image.size)<15:raise ValueError("Bad final dimensions")
            requests.append(req);image.close()
        statistics.append({"group":json.loads(group),"old_unique_requests":len(values),
            "new_requests":len(actual),"old_form_bytes_sum":sum(s["form_encoded_bytes"] for s in values)})
    plan={"schema":1,"network_calls":0,"protocol_path":str(protocol_path),"protocol_sha256":digest(protocol_path),
        "source_files_pinned":pinned,"coordinate_chain":"new mosaic -> old submitted canvas -> old canonical canvas -> original frozen map_back/unit",
        "requests":requests}
    mapping={"schema":1,"protocol_sha256":plan["protocol_sha256"],"placements":placements}
    write(out/"request_plan.json",plan);write(out/"mapping.json",mapping)
    smoke=[];seen=set()
    for req in requests:
        group=json.dumps(req["packing_group"],sort_keys=True)
        if group not in seen:smoke.append(req);seen.add(group)
    smoke_ids={r["request_id"] for r in smoke}
    main=[r for r in requests if r["request_id"] not in smoke_ids]
    for name,subset in (("smoke",smoke),("main",main)):
        write(out/f"request_plan_{name}.json",{**plan,"parent_plan_sha256":digest(out/"request_plan.json"),"batch":name,"requests":subset})
    old_fen=4*len(sources);new_fen=4*len({G.identity(r)[0] for r in requests})
    report={"schema":1,"network_calls":0,"old_logical_requests":sum(len(s["aliases"]) for s in sources),
        "old_unique_requests":len(sources),"old_kind_counts":dict(Counter(s["kind"] for s in sources)),
        "new_unique_requests":new_fen//4,"source_pixels_verified":True,"source_pixels_total":sum(s["width"]*s["height"] for s in sources),
        "source_image_area_lower_bound":math.ceil(sum(s["width"]*s["height"] for s in sources)/(MAX_EDGE*MAX_EDGE)),
        "new_form_bytes_max":max(r["form_encoded_bytes"] for r in requests),"smoke_requests":len(smoke),"main_requests":len(main),
        "smoke_collection_fee_upper_cny":len(smoke)*.04,"all_collection_fee_upper_cny":new_fen/100,
        "old_supp_cold_cny":old_fen/100,"new_supp_cold_cny":new_fen/100,
        "old_full_route_cold_cny":33.67,"new_full_route_if_same_selection_and_quality_cny":round((3367-old_fen+new_fen)/100,2),
        "selection_is_frozen167_only":True,"full_route_causal_reselection_pending":True,
        "quality_verified":False,"supplemental_complete":False,"old_receipts_reused_as_new":False,
        "groups":statistics,"request_plan_sha256":digest(out/"request_plan.json"),"mapping_sha256":digest(out/"mapping.json"),
        "risks":["Changed page layout may merge lines or change recognition/word order despite identical source pixels",
            "Provider may internally normalize large images; external no-resize alone does not prove equal quality",
            "A nonzero global image direction must not silently remap all mixed tiles",
            "Changed coverage can change U/reread selection: full original route must replan missing inputs and price them",
            "Strict boundary ambiguity blocks affected source(s); fallback needs a real paid original request identity"]}
    write(out/"planning_report.json",report)
    return report


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("--out",default=str(DEFAULT_OUT));ap.add_argument("--runs",default=str(RUNS))
    a=ap.parse_args();r=build(a.out,a.runs);print(json.dumps({k:v for k,v in r.items() if k!="groups"},ensure_ascii=False))
