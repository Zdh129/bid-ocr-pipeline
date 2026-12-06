"""Source-only original-A page packing; no OCR response or reference reads."""
from __future__ import annotations
import argparse
import base64
import copy
from collections import defaultdict
import gc
import io
import json
import math
from pathlib import Path
from urllib.parse import urlencode

from PIL import Image
from ocr_suite.core import engine as E, u_gate as G

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "test_run/v2_cost_round5/main_page_pack"
PROTOCOL = {
    "name": "original_A_cross_page_pack:1.0",
    "eligible": "retained accurate original-main requests only; P2/general/B/U unchanged",
    "grouping": "cohort, full parameters, source raster dimension buckets; at most 4 or9 tiles",
    "max_edge_px": 8192, "max_form_bytes": 10000000, "minimum_margin_px": 64,
    "resizing": False, "encoding": "lossless PNG if within form limit, else JPEG95, otherwise split group",
    "selection_reads_main_responses_or_reference": False,
    "mapping": "real packed words/chars minus tile offset then original scale_to_canonical",
    "response_rejection": "nonzero declared direction or any nonempty word outside/straddling tile boxes retains whole source request group",
    "downstream": "original coverage must be reselected from actual new main; P2 consumers unchanged; full recognition still required",
    "status": "unvalidated experimental input; no cost/quality admission before actual receipts",
}


def form_size(data, params):
    return len(urlencode({"image": base64.b64encode(data).decode(), **params}).encode())


def arrangement(rows, limit):
    width = max(r["request_width"] for r in rows)
    height = max(r["request_height"] for r in rows)
    candidates = []
    for columns in range(1, len(rows) + 1):
        count_rows = math.ceil(len(rows) / columns)
        w, h = columns * (width + 64) + 64, count_rows * (height + 64) + 64
        if max(w, h) <= 8192:
            candidates.append((w * h, max(w, h), columns, w, h))
    if not candidates: return None
    _, _, columns, w, h = min(candidates)
    return w, h, columns, width, height


def prepare(profile):
    cap = {"grid4": 4, "grid9": 9}[profile]
    out = BASE / profile
    if (out / "request_plan.json").exists(): raise ValueError("Frozen main-page plan already exists")
    out.mkdir(parents=True, exist_ok=True)
    E.write_json(out / "protocol_before_payload.json", PROTOCOL)
    groups, unique = defaultdict(list), {}
    source_inputs = {}
    for cohort in ("original", "external", "holdout"):
        stable = ROOT / "test_run/v2_cost_round4/integrated_1_1/runs" / cohort
        config = E.read_json(stable / "worker_config.json")
        retained = set(E.read_json(stable / "request_schedule.json")["request_ids"])
        source_inputs[str(stable / "request_schedule.json")] = E.sha(stable / "request_schedule.json")
        source_inputs[config["request_plan"]] = E.sha(config["request_plan"])
        for request in G.load_request_plan(config["request_plan"]):
            if request["request_id"] not in retained or request["kind"] != "scheme_a_main" or request["endpoint"] != "accurate" or "_orig_scheme_a_" not in request["request_id"]:
                continue
            key, _ = G.identity(request)
            if key in unique: continue
            if E.sha(request["image_path"]) != request["input_sha256"]: raise ValueError("Original source image changed")
            unique[key] = request
            with Image.open(request["image_path"]) as image:
                w, h = image.size
            record = {**copy.deepcopy(request), "cohort": cohort, "original_request_key": key,
                      "request_width": w, "request_height": h}
            bucket = (cohort, json.dumps(request["params"], sort_keys=True), round(w / 100), round(h / 100))
            groups[bucket].append(record)
    requests, mappings, unchanged = [], [], []
    counter = 0

    def emit(rows):
        nonlocal counter
        if len(rows) < 2:
            unchanged.extend(r["request_id"] for r in rows);return
        layout = arrangement(rows, cap)
        if layout is None:
            middle = len(rows) // 2;emit(rows[:middle]);emit(rows[middle:]);return
        w, h, columns, tile_w, tile_h = layout
        canvas = Image.new("RGB", (w, h), "white")
        tiles = []
        for index, row in enumerate(rows):
            x, y = 64 + index % columns * (tile_w + 64), 64 + index // columns * (tile_h + 64)
            with Image.open(row["image_path"]) as source:
                source = source.convert("RGB")
                canvas.paste(source, (x, y))
                import hashlib
                pixel_sha = hashlib.sha256(source.tobytes()).hexdigest()
            tiles.append({"original_request_id": row["request_id"], "original_request": row,
                          "box_px": [x, y, x + row["request_width"], y + row["request_height"]],
                          "source_decoded_RGB_sha256": pixel_sha, "resized": False})
        params = rows[0]["params"]
        buffer = io.BytesIO();canvas.save(buffer, format="PNG", compress_level=6)
        data, encoding = buffer.getvalue(), "PNG_lossless"
        if form_size(data, params) > 10000000:
            buffer = io.BytesIO();canvas.save(buffer, format="JPEG", quality=95, subsampling=0)
            data, encoding = buffer.getvalue(), "JPEG95_reencoding_changes_pixels"
        canvas.close();buffer.close()
        if form_size(data, params) > 10000000:
            del data;gc.collect();middle = len(rows) // 2;emit(rows[:middle]);emit(rows[middle:]);return
        counter += 1
        rid = f"R5M_{profile}_{rows[0]['cohort']}_{counter:03d}"
        path = out / "images" / (rid + (".png" if encoding == "PNG_lossless" else ".jpg"))
        path.parent.mkdir(exist_ok=True);path.write_bytes(data)
        request = {"request_id": rid, "kind": "packed_original_main", "endpoint": "accurate",
                   "cohort": rows[0]["cohort"], "params": params,
                   "image_path": str(path), "canonical_image_path": str(path),
                   "input_sha256": E.sha(path), "canonical_sha256": E.sha(path),
                   "request_width": w, "request_height": h, "canonical_width": w, "canonical_height": h,
                   "scale_to_canonical": {"x": 1.0, "y": 1.0}, "encoding": encoding,
                   "form_encoded_bytes": form_size(data, params),
                   "api_raw_output": str(out / "api_raw" / (rid + ".json")),
                   "canonical_raw_output": str(out / "canonical" / (rid + ".json"))}
        requests.append(request);mappings.append({"request_id": rid, "tiles": tiles})
        del data;gc.collect()

    for bucket, rows in sorted(groups.items()):
        # Geometry-only deterministic order; no confidence/text or answer reads.
        rows.sort(key=lambda r: (r["file_id"], r["page"], r["request_id"]))
        for offset in range(0, len(rows), cap):emit(rows[offset:offset + cap])
    removed = sorted(t["original_request_id"] for m in mappings for t in m["tiles"])
    report = {"protocol": PROTOCOL, "profile": profile, "original_eligible_unique_requests": len(unique),
              "removed_original_main_ids": removed, "unchanged_original_main_ids": sorted(unchanged),
              "new_packed_requests": len(requests), "net_request_reduction": len(removed) - len(requests),
              "new_receipt_collection_max_CNY": len(requests) * .04,
              "cold_main_only_counterfactual_CNY_before_coverage_replan": round(33.67 - .04 * (len(removed) - len(requests)), 2),
              "encoding_counts": {kind: sum(r["encoding"] == kind for r in requests) for kind in {r["encoding"] for r in requests}},
              "source_input_sha256": source_inputs, "new_API_calls": 0, "quality_tested": False}
    E.write_json(out / "request_plan.json", {"requests": requests, "protocol": PROTOCOL})
    E.write_json(out / "tile_mapping.json", {"groups": mappings})
    E.write_json(out / "preparation_report.json", report)
    print(json.dumps({k: v for k, v in report.items() if not isinstance(v, (list, dict))}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser();parser.add_argument("--profile", choices=["grid4", "grid9"], required=True)
    prepare(parser.parse_args().profile)
