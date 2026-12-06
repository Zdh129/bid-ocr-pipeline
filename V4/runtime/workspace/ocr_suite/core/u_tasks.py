"""Validate prepared U task substitutions against their original page images.

Task inputs are never rebuilt during run: exact prepared bytes are used for
stable receipt/cache identity. Arbitrary changed PDFs cannot borrow receipts.
"""
from __future__ import annotations

from collections import Counter
import hashlib
from pathlib import Path

from ocr_suite.core import engine as E


def _images(doc, page):
    # The task PDF is image-only P2 output. Compare exact encoded image streams,
    # placement, page geometry and a render; no OCR answer enters this check.
    streams = sorted(hashlib.sha256(doc.extract_image(i[0])["image"]).hexdigest()
                     for i in page.get_images(full=True))
    placements = sorted((tuple(x["bbox"]), tuple(x["transform"]), x["width"], x["height"],
                         bytes(x["digest"]).hex()) for x in page.get_image_info(hashes=True))
    return streams, placements


def validate_subset_tasks(segment, gate, original_requests, subset_requests):
    import pymupdf as fitz
    originals = {r["request_id"]: r for r in original_requests
                 if r["endpoint"] == "docparser_unlimited"}
    chosen = [r for r in subset_requests if r.get("file_id", r.get("segment")) == segment["tag"]]
    seen, audit = [], []
    for request in chosen:
        if request["endpoint"] != "docparser_unlimited" or request["kind"] != "docparser":
            raise ValueError("Prepared U substitutions may contain only Unlimited document tasks")
        original = originals.get(request.get("original_task_id", request["request_id"]))
        if original is None or original.get("file_id") != segment["tag"]:
            raise ValueError("Prepared U task lacks its original source task")
        if (request.get("params", {}) != original.get("params", {})
                or request.get("edition") != original.get("edition")):
            raise ValueError("Prepared U parameters or edition changed")
        if E.sha(original["pdf_path"]) != original["input_sha256"]:
            raise ValueError("Original U input bytes changed")
        if E.sha(request["pdf_path"]) != request["input_sha256"]:
            raise ValueError("Prepared U input bytes changed")
        count = int(request["page_count"])
        mapping = request["response_page_map"]
        if set(mapping) != {str(i) for i in range(count)} or len(request["page_map"]) != count:
            raise ValueError("Prepared U response/page count mismatch")
        if {str(p) for p in mapping.values()} != set(request["page_map"]):
            raise ValueError("Prepared U local page map mismatch")
        if any(segment["page_map"].get(str(p)) != pid for p, pid in request["page_map"].items()):
            raise ValueError("Prepared U source page identity mismatch")
        reverse_original = {str(local): int(index) for index, local in original["response_page_map"].items()}
        with fitz.open(original["pdf_path"]) as old, fitz.open(request["pdf_path"]) as new:
            if len(new) != count or len(old) != int(original["page_count"]):
                raise ValueError("Prepared PDF physical page count mismatch")
            for index in range(count):
                local = str(mapping[str(index)])
                if local not in original["page_map"] or local not in reverse_original:
                    raise ValueError("Prepared U page is outside its original task")
                a, b = old[reverse_original[local]], new[index]
                # Input producers for this candidate create image-only P2 PDFs.
                # Native/vector task PDFs require their own validation protocol.
                if a.get_text().strip() or b.get_text().strip() or a.get_drawings() or b.get_drawings():
                    raise ValueError("U subset validation requires image-only P2 task pages")
                same = (tuple(a.rect) == tuple(b.rect) and a.rotation == b.rotation
                        and _images(old, a) == _images(new, b)
                        and a.get_pixmap(dpi=36, alpha=False).samples == b.get_pixmap(dpi=36, alpha=False).samples)
                if not same:
                    raise ValueError("U subset page image/placement/render changed")
                pid = request["page_map"][local]
                seen.append(pid)
                audit.append({"page_id": pid, "original_task_id": original["request_id"],
                              "prepared_task_id": request["request_id"],
                              "same_image_streams_placements_geometry_and_render": True})
    duplicates = [pid for pid, count in Counter(seen).items() if count != 1]
    if duplicates or set(seen) != set(gate["U_candidate_page_ids"]):
        raise ValueError("Prepared U tasks must cover exactly the pre-U candidate pages once")
    return chosen, audit
