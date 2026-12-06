"""Optional task-mode planner. It cannot certify a full-text document output."""
from __future__ import annotations
import re
import unicodedata


def select_local_pages(manifest, observations, tasks):
    """Select by observed local text, keeping all matches and explicit gaps.

    Task patterns are declared inputs. No expected answers, cloud predictions,
    source filenames, or reference transcriptions participate in selection.
    """
    by_id = {r["page_id"]: r for r in observations}
    selected, results = set(), []
    for task in tasks:
        matches = []
        for row in manifest:
            obs = by_id[row["page_id"]]
            if obs["image_sha256"] != row["raster_sha256"]:
                raise ValueError("Local screening raster identity mismatch")
            text = "".join(c for c in unicodedata.normalize("NFKC", "\n".join(b["txt"] for b in obs["blocks"])) if not c.isspace())
            if all(re.search(pattern, text) for pattern in task["required_patterns"]):
                matches.append(row["page_id"])
        selected.update(matches)
        results.append({"task_id": task["task_id"], "selected_page_ids": matches,
                        "status": "local_candidates" if matches else "gap_needs_review",
                        "independent_confirmation": False})
    return {"tasks": results, "selected_page_ids": sorted(selected),
            "mode": "task_fields_only", "full_text_complete": False,
            "automatic_complete_bid_acceptance": False}


def select_request_closure(manifest, selected_page_ids, requests, retained_request_ids):
    """Retain whole prepared file request bundles, including their real context.

    Never claim a crop/page saving if the prepared billable task covers more.
    Real OCR fallback or missed-page costs are not inferred to be zero.
    """
    from ocr_suite.core import u_gate as G
    ids = set(selected_page_ids)
    if not ids <= {r["page_id"] for r in manifest}:
        raise ValueError("Unknown selected page")
    files = {r["file_id"] for r in manifest if r["page_id"] in ids}
    retained = set(retained_request_ids)
    source_id = lambda r: r.get("file_id", r.get("segment"))
    if any(not source_id(r) for r in requests):
        raise ValueError("Prepared request lacks source segment identity")
    selected = [r for r in requests if source_id(r) in files and r["request_id"] in retained]
    if {source_id(r) for r in selected} != files:
        raise ValueError("Selected file lacks a complete prepared request bundle")
    keys = {}
    for request in selected:
        key, _ = G.identity(request)
        keys.setdefault(key, request)
    return {"selected_file_ids": sorted(files), "request_ids": [r["request_id"] for r in selected],
            "request_key_sha256s": sorted(keys), "requests": len(selected),
            "unique_requests": len(keys),
            "cold_API_list_price_cny": sum(G.price_fen(r) for r in keys.values()) / 100,
            "scope": "Task-mode selected whole prepared request bundles; add local screening and any fallback/review cost"}
