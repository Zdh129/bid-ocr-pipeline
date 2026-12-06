#!/usr/bin/env python3
"""Prepare fixed-page input/cache contracts locally. Contains no OCR client call."""
from __future__ import annotations
import argparse
import base64
import gc
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlencode

BASE = Path(__file__).resolve().parent
WORKSPACE = BASE.parent
sys.path[:0] = [str(WORKSPACE / "repo/src"), str(WORKSPACE / "repo/scripts")]
import cv2
import numpy as np
import pymupdf as fitz
from PIL import Image
from baidu_ocr.blind20_local import route_blind20
from synth18_preproc import p2
from opt2_scheme_a_call import PARAMS


def read(path):
    return json.loads(Path(path).read_text())


def write(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def jpeg_for_api(canonical, out, api):
    """Explicit API compatibility image; frozen rules still see canonical pixels."""
    with Image.open(canonical) as source:
        source.load()
        im = source.convert("RGB")
    width, height = im.size
    max_edge, max_form = (4096, 8 * 1024 * 1024) if api == "general" else (8192, 10 * 1024 * 1024)
    form_size = lambda path: len(urlencode({"image": base64.b64encode(Path(path).read_bytes()).decode("ascii"), **PARAMS}).encode("ascii"))
    scale = min(1.0, max_edge / width, max_edge / height)
    request_width, request_height = max(1, round(width * scale)), max(1, round(height * scale))
    steps = []
    if scale < 1:
        im = im.resize((request_width, request_height), Image.Resampling.LANCZOS)
        steps.append(f"long_edge_resize_to_{max_edge}")
    # If no dimensional or byte compatibility transform is necessary, keep exact PNG bytes.
    initial_form_size = form_size(canonical)
    if scale == 1 and initial_form_size <= max_form:
        return {"image_path": str(Path(canonical).resolve()), "canonical_image_path": str(Path(canonical).resolve()),
                "input_sha256": sha(canonical), "canonical_sha256": sha(canonical), "request_width": width,
                "request_height": height, "canonical_width": width, "canonical_height": height,
                "scale_to_canonical": {"x": 1.0, "y": 1.0}, "compatibility_transforms": [], "byte_size": Path(canonical).stat().st_size,
                "form_encoded_bytes": initial_form_size, "form_byte_limit": max_form, "longest_edge_limit": max_edge}
    out.parent.mkdir(parents=True, exist_ok=True)
    quality = None
    for quality in (95, 90, 85, 80, 75, 70):
        im.save(out, format="JPEG", quality=quality, optimize=True)
        if form_size(out) <= max_form:
            break
    final_form_size = form_size(out)
    if final_form_size > max_form:
        raise RuntimeError(f"API JPEG的base64+urlencode仍超过接口限制: {canonical}")
    steps.append(f"jpeg_quality_{quality}")
    return {"image_path": str(out.resolve()), "canonical_image_path": str(Path(canonical).resolve()),
            "input_sha256": sha(out), "canonical_sha256": sha(canonical), "request_width": request_width,
            "request_height": request_height, "canonical_width": width, "canonical_height": height,
            "scale_to_canonical": {"x": width / request_width, "y": height / request_height},
            "compatibility_transforms": steps, "byte_size": out.stat().st_size,
            "form_encoded_bytes": final_form_size, "form_byte_limit": max_form, "longest_edge_limit": max_edge}


def mapped_response(response, transform):
    """API cache is immutable; map a copy for the 200DPI frozen-rule contract."""
    data = json.loads(json.dumps(response))
    sx = transform["scale_to_canonical"]["x"]
    sy = transform["scale_to_canonical"]["y"]
    def loc(l):
        return {**l, "left": round(l["left"] * sx), "top": round(l["top"] * sy),
                "width": round(l["width"] * sx), "height": round(l["height"] * sy)}
    for w in data.get("words_result") or []:
        if w.get("location"):
            w["location"] = loc(w["location"])
        if w.get("vertexes_location"):
            w["vertexes_location"] = [{"x": round(p["x"] * sx), "y": round(p["y"] * sy)} for p in w["vertexes_location"]]
        for ch in w.get("chars") or []:
            if ch.get("location"):
                ch["location"] = loc(ch["location"])
    data["_input_coordinate_transform"] = transform
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=str(WORKSPACE / "test_materials/page_manifest.json"))
    ap.add_argument("--out", default=str(BASE / "cache"))
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    manifest_path = Path(a.manifest).resolve()
    materials = manifest_path.parent
    pages = read(manifest_path)
    groups = {}
    for pg in pages:
        groups.setdefault(pg["file_id"], []).append(pg)
    if a.only:
        groups = {k: v for k, v in groups.items() if k in a.only}
    out = Path(a.out).resolve()
    all_requests, contracts, details = [], [], []
    started = time.monotonic()
    for fid, records in groups.items():
        records.sort(key=lambda p: p["page_number"])
        folder = out / fid
        folder.mkdir(parents=True, exist_ok=True)
        if (folder / "prepared.json").is_file():
            done = read(folder / "prepared.json")
            if done["manifest_sha256"] == sha(manifest_path):
                all_requests.extend(done["requests"])
                contracts.append(done["contract"])
                details.append(done["details"])
                print(fid, "cached", flush=True)
                continue
        source_path = records[0].get("pdf_path")
        src = fitz.open(materials / source_path) if source_path else None
        orig_pdf, p2_pdf = fitz.open(), fitz.open()
        for pg in records:
            q = pg["page_number"]
            canonical = materials / pg["raster_path"]
            if sha(canonical) != pg["raster_sha256"]:
                raise RuntimeError(f"固定输入SHA变化: {pg['page_id']}")
            if src:
                rect = src[q - 1].rect
                width_pt, height_pt = rect.width, rect.height
                pix = src[q - 1].get_pixmap(dpi=300, alpha=False)
                rgb = np.frombuffer(pix.samples_mv, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            else:
                # The standalone PNG has no PDF page size. Declare 200DPI physical size.
                width_pt, height_pt = pg["width_px"] * 72 / 200, pg["height_px"] * 72 / 200
                with Image.open(canonical) as im:
                    rgb = np.array(im.convert("RGB").resize((round(pg["width_px"] * 1.5), round(pg["height_px"] * 1.5)), Image.Resampling.BICUBIC))
                bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            pp = p2(bgr)
            ok, encoded = cv2.imencode(".jpg", pp, [cv2.IMWRITE_JPEG_QUALITY, 88])
            if not ok:
                raise RuntimeError(f"P2JPEG编码失败 {pg['page_id']}")
            p2page = p2_pdf.new_page(width=width_pt, height=height_pt)
            p2page.insert_image(p2page.rect, stream=encoded.tobytes())
            op = orig_pdf.new_page(width=width_pt, height=height_pt)
            op.insert_image(op.rect, filename=str(canonical))
            del bgr, pp, encoded, rgb
            if src:
                del pix
            gc.collect()
        orig_path, p2_path = folder / "scan.pdf", folder / "p2_300dpi_jpeg88.pdf"
        for generated in (orig_path, p2_path):
            if generated.exists():
                generated.unlink()
        orig_pdf.save(orig_path, deflate=True)
        p2_pdf.save(p2_path, deflate=True)
        orig_pdf.close()
        p2_pdf.close()
        if src:
            src.close()
        summaries = {"orig_scheme_a": [], "p2_scheme_a": []}
        requests = []
        pdoc = fitz.open(p2_path)
        for pg in records:
            q = pg["page_number"]
            for which in ("orig_scheme_a", "p2_scheme_a"):
                adir = folder / which
                render = adir / "renders" / f"page-{q:04d}.png"
                render.parent.mkdir(parents=True, exist_ok=True)
                (adir / "raw").mkdir(exist_ok=True)
                if which == "orig_scheme_a":
                    canonical = materials / pg["raster_path"]
                    if render.is_symlink():
                        render.unlink()
                    elif render.exists():
                        raise RuntimeError(f"已有非链接原图渲染，拒绝覆盖 {render}")
                    render.symlink_to(canonical)
                else:
                    pix = pdoc[q - 1].get_pixmap(dpi=200, alpha=False)
                    pix.save(render)
                    del pix
                img = cv2.imread(str(render))
                route = route_blind20(img)
                height, width = img.shape[:2]
                # The original A retains local routing; P2 base explicitly forces accurate.
                api = route["api"] if which == "orig_scheme_a" else "accurate"
                summary = {"page": q, "image_ref": str(render), "width_px": width, "height_px": height,
                    "width_pdf": pdoc[q - 1].rect.width, "height_pdf": pdoc[q - 1].rect.height,
                    "route": {"api": api, "page_class": route["page_class"], "reasons": route["reasons"],
                              "seal_red_px": route["seal"]["red_px"], "seal_boxes": route["seal"]["boxes"],
                              "tables": route["tables"], "forced": which == "p2_scheme_a"},
                    "main_ok": None, "coverage": {"status": "awaiting_main_response"}}
                summaries[which].append(summary)
                transform = jpeg_for_api(render, folder / "api_images" / f"{which}_p{q:04d}.jpg", api)
                requests.append({"request_id": f"{fid}_{which}_p{q:04d}", "file_id": fid, "page_id": pg["page_id"],
                    "page": q, "kind": "scheme_a_main", "endpoint": api, "params": PARAMS, **transform,
                    "canonical_raw_output": str(adir / "raw" / f"p{q:02d}_main_{api}.json"),
                    "api_raw_output": str(folder / "api_raw" / f"{which}_p{q:04d}.json")})
                del img
                gc.collect()
            print(fid, q, "prepared", flush=True)
        pdoc.close()
        for which, summary in summaries.items():
            write(folder / which / "call_summary.json", {"params": PARAMS, "pages": summary,
                  "input": {"file": orig_path.name if which == "orig_scheme_a" else p2_path.name,
                            "sha256": sha(orig_path if which == "orig_scheme_a" else p2_path)},
                  "cache_stage": "prepared_not_called", "coverage_stage": "pending"})
        # Document parsing is requested per file. A split is explicitly required for >50MiB PDFs.
        for edition, input_pdf, output_raw in (("standard", orig_path, folder / "orig_b_raw.parse_result.json"),
                                               ("unlimited", p2_path, folder / "p2_u_raw.parse_result.json")):
            requests.append({"request_id": f"{fid}_docparser_{edition}", "file_id": fid, "kind": "docparser",
                "endpoint": "docparser_" + edition, "edition": edition, "pdf_path": str(input_pdf),
                "input_sha256": sha(input_pdf), "page_count": len(records), "page_map": {str(p['page_number']):p['page_id'] for p in records},
                "params": {"detect_seal": "True", "recognize_seal": "True"} if edition == "standard" else {},
                "output_raw": str(output_raw), "byte_size": input_pdf.stat().st_size,
                "requires_pdf_split_before_call": input_pdf.stat().st_size > 50 * 1024 * 1024})
        sg = {"tag": fid, "page_map": {str(p['page_number']): p['page_id'] for p in records},
              "orig_scheme_a": str(folder / "orig_scheme_a"), "p2_scheme_a": str(folder / "p2_scheme_a"),
              "orig_b_doc": str(folder / "orig_b_doc.json"), "p2_u_raw": str(folder / "p2_u_raw.parse_result.json"),
              "reread_results": str(folder / "reread_results.json"), "vertical_results": str(folder / "vertical_results.json"),
              "pdf": str(orig_path), "render_dir": str(folder / "orig_scheme_a/renders"), "supplemental_complete": False}
        detail = {"file_id": fid, "pages": len(records), "orig_pdf_bytes": orig_path.stat().st_size,
                  "p2_pdf_bytes": p2_path.stat().st_size, "p2_process": "source_page_300dpi -> original_p2() -> JPEG88_PDF_same_size -> PyMuPDF_200dpi",
                  "orig_process": "fixed_page_manifest_canonical_200dpi_lossless_image_PDF",
                  "standalone_png_physical_size": "declared_200dpi" if not source_path else None}
        write(folder / "prepared.json", {"manifest_sha256": sha(manifest_path), "contract": sg, "requests": requests, "details": detail})
        contracts.append(sg)
        all_requests.extend(requests)
        details.append(detail)
        write(out.parent / "pipeline_contract.json", {"schema": 1, "manifest_path": str(manifest_path), "manifest_sha256": sha(manifest_path), "segments": contracts})
        write(out.parent / "request_plan.json", {"schema": 1, "network_calls": 0, "requests": all_requests, "details": details,
              "param_notes": "probability=true（不是wordprobability）；recognize_granularity=small；其他参数逐字来自原opt2_scheme_a_call.PARAMS",
              "coordinate_notes": "API缩图响应先按scale_to_canonical逐轴映回200DPI，再写canonical_raw_output；冻结规则只读canonical坐标",
              "supplemental": "coverage<=286 calls; low-confidence reread<=143 calls; vertical=2..3 calls per detected strip, count pending B output"})
        print(fid, "complete", "elapsed", round(time.monotonic() - started, 1), flush=True)


if __name__ == "__main__":
    main()
