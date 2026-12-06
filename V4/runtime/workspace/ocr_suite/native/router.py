"""Source-only whole-configured-file native routing, before paid OCR calls.

The conservative Cyrillic-risk policy was introduced after this round's source
codepoint audit. It is a new precaution, not an independently blind-validated
claim that all Cyrillic source text is wrong or unreadable.
"""
from __future__ import annotations
from collections import defaultdict
from pathlib import Path
import unicodedata

import pymupdf as fitz

from .adapter import recognize_native_page
from .common import load, sha

PROFILES = {"conservative", "source_adjudicated_review"}


def script_risks(source_text):
    """Detect a Unicode script family, without filename or character exceptions."""
    letters = sorted({char for char in source_text
                      if unicodedata.category(char).startswith("L")
                      and "CYRILLIC" in unicodedata.name(char, "")}, key=ord)
    return {"has_cyrillic_letters": bool(letters),
            "cyrillic_letters": [{"char": c, "codepoint": f"U+{ord(c):04X}", "unicode_name": unicodedata.name(c)} for c in letters],
            "reason": "source_Cyrillic_letters_require_review" if letters else None,
            "meaning": "Review/routing precaution only. Original source Unicode may be intentional and source-faithful."}


def plan_native_files(manifest_path, *, profile="conservative", source_base=None, expected_source_records=None):
    """Route whole files only when every configured manifest page is eligible.

    `native_page_ids` excludes structurally good pages in mixed/rejected files.
    The source-adjudicated profile is explicitly optional and keeps review flags.
    This planner does not read OCR responses, predictions or reference text.
    """
    if profile not in PROFILES:
        raise ValueError("Unknown native profile; choose conservative or explicit source_adjudicated_review")
    manifest = Path(manifest_path).resolve()
    root = Path(source_base).resolve() if source_base else manifest.parent
    rows = load(manifest)
    if not isinstance(rows, list) or not rows:
        raise ValueError("A nonempty page manifest is required")
    ids = [row["page_id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("Native manifest has duplicate page IDs")
    def resolved(value):
        path = Path(value);return path.resolve() if path.is_absolute() else (root / path).resolve()
    groups, pages = defaultdict(list), []
    source_hashes = {}
    for row in rows:
        pid, fid = row["page_id"], row["file_id"]
        source = resolved(row["source_path"])
        source_sha = source_hashes.setdefault(str(source), sha(source))
        if row.get("source_sha256") and row["source_sha256"] != source_sha:
            raise ValueError("Original native source differs from manifest SHA")
        record = {"page_id": pid, "file_id": fid,
                  "source_file": {"path": str(source), "sha256": source_sha},
                  "configured_manifest_page": int(row["page_number"]),
                  "source_page_number": int(row.get("original_page_number", row["page_number"])),
                  "structural_eligible": False, "page_eligible_under_profile": False,
                  "manual_review": False, "reasons": [], "native_pdf": None,
                  "native_pdf_sha256": None, "native_pdf_page": None}
        if source.suffix.lower() != ".pdf" and not row.get("pdf_path"):
            record["reasons"] = ["no_native_PDF_for_raster_or_unsupported_source"]
            pages.append(record);groups[fid].append(record);continue
        native_pdf = source if source.suffix.lower() == ".pdf" else resolved(row["pdf_path"])
        native_pdf_sha = source_hashes.setdefault(str(native_pdf), sha(native_pdf))
        native_page = record["source_page_number"] if source.suffix.lower() == ".pdf" else record["configured_manifest_page"]
        expected = (expected_source_records or {}).get(pid)
        if expected and (expected["source_sha256"] != source_sha or expected["native_pdf_sha256"] != native_pdf_sha):
            raise ValueError("Native source inputs differ from frozen source identities")
        with fitz.open(native_pdf) as document:
            if not 1 <= native_page <= len(document):
                raise ValueError("Native page lies outside original/converted PDF")
            risks = script_risks(document[native_page-1].get_text("text", sort=False))
        candidate = recognize_native_page(native_pdf, native_page, expected_pdf_sha256=native_pdf_sha)
        record.update(native_pdf=str(native_pdf), native_pdf_sha256=native_pdf_sha,
                      native_pdf_page=native_page, structural_eligible=candidate["eligible"],
                      script_risks=risks, manual_review=risks["has_cyrillic_letters"],
                      source_probe=candidate["source_probe"])
        if not candidate["eligible"]:
            record["reasons"].append("source_structure_gate_rejected")
        if risks["has_cyrillic_letters"]:
            record["reasons"].append("source_Cyrillic_letters_require_review")
        record["page_eligible_under_profile"] = bool(candidate["eligible"] and
                                                     (not risks["has_cyrillic_letters"] or profile == "source_adjudicated_review"))
        if candidate["eligible"]:record["native_route"] = candidate["route"]
        pages.append(record);groups[fid].append(record)
    files = []
    for fid, members in groups.items():
        if len({m["source_file"]["sha256"] for m in members}) != 1:
            raise ValueError("A file ID refers to multiple original source identities")
        whole_eligible = all(m["page_eligible_under_profile"] for m in members)
        manual_review = any(m["manual_review"] for m in members)
        reasons = sorted({reason for m in members for reason in m["reasons"]})
        if not whole_eligible and any(m["page_eligible_under_profile"] for m in members):
            reasons.append("mixed_file_all_configured_pages_fall_back_to_OCR")
        if profile == "conservative" and manual_review:
            whole_eligible = False
        files.append({"file_id": fid, "source_file": members[0]["source_file"],
                      "configured_page_ids": [m["page_id"] for m in members],
                      "configured_page_count": len(members), "native_whole_file": whole_eligible,
                      "manual_review": manual_review, "requires_OCR": not whole_eligible,
                      "reasons": reasons})
    native_files = {f["file_id"] for f in files if f["native_whole_file"]}
    native_pages = sorted(m["page_id"] for m in pages if m["file_id"] in native_files)
    ocr_pages = sorted(set(ids)-set(native_pages))
    return {"contract_version": "native-whole-manifest-file-plan:0.2.0", "profile": profile,
            "manifest": {"path": str(manifest), "sha256": sha(manifest)},
            "native_file_ids": sorted(native_files), "native_page_ids": native_pages,
            "ocr_file_ids": sorted(f["file_id"] for f in files if f["requires_OCR"]), "ocr_page_ids": ocr_pages,
            "structural_candidate_page_ids": sorted(p["page_id"] for p in pages if p["structural_eligible"]),
            "manual_review_file_ids": sorted(f["file_id"] for f in files if f["manual_review"]),
            "files": files, "pages": pages,
            "selection_reads_paid_OCR_or_references": False, "paid_OCR_calls": 0,
            "coverage_scope": "All configured manifest pages of each file; not a claim that unselected original PDF pages were processed",
            "whole_file_charge_policy": "Only native_file_ids may omit their whole prepared request bundle; mixed files retain OCR and full task charges",
            "render_validation_required_before_native_handoff": True,
            "policy_audit": {"source_structure_thresholds_changed": False,
                             "conservative_Cyrillic_review_condition_added_after_round4_source_codepoint_audit": True,
                             "new_policy_independent_blind_validation": False,
                             "filename_or_page_ID_exceptions": False,
                             "candidate_text_rewritten_or_normalized": False},
            "human_gold_pages": 0, "business_approval_implied": False}
