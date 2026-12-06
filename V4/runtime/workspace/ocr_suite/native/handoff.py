"""Pure-native structured handoff draft, without cloud text/layout dependencies.

Only a source manifest, actual native PDF, source raster and source-only adapter
enter this exporter. Original PDF/Office identities and page bases stay explicit.
"""
from __future__ import annotations
import copy
from datetime import datetime, timezone
import hashlib
import inspect
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

import pymupdf as fitz
from PIL import Image
from jsonschema import Draft202012Validator, FormatChecker

from .adapter import recognize_native_page


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _text_sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def iter_native_pages(index_path, expected_project_key=None, verify_hashes=True):
    index_path = Path(index_path).resolve();root = index_path.parent
    index = _load(index_path)
    if index.get("contract_version") != "pure-native-handoff:0.1.0":
        raise ValueError("Unsupported native handoff contract")
    if expected_project_key is not None:
        raise ValueError("Native candidate is unbound to a business project")
    seen = set()
    for entry in index["pages"]:
        path = (root / entry["path"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Native page reference leaves handoff root")
        if verify_hashes and _sha(path) != entry["sha256"]:
            raise ValueError("Native page JSON changed")
        core = _load(path);h = core["native_handoff"]
        if h["page_id"] != entry["page_id"] or h["page_id"] in seen:
            raise ValueError("Missing or duplicate native page")
        seen.add(h["page_id"])
        if h["original_source"]["file"]["sha256"] != entry["source_sha256"]:
            raise ValueError("Native source identity changed")
        if h["final_output"]["text"] != h["native_prediction"]["text"] or _text_sha(h["final_output"]["text"]) != entry["final_text_sha256"]:
            raise ValueError("Native final output differs from source-bound prediction")
        image = (path.parent / core["assets"][0]["path"]).resolve()
        if not image.is_relative_to(root):
            raise ValueError("Native asset reference leaves handoff root")
        if verify_hashes and _sha(image) != core["assets"][0]["hash_sha256"]:
            raise ValueError("Native original raster changed")
        tables = [{"native_block_id": block["id"], "bbox": copy.deepcopy(block["bbox"]),
                   "bbox_unit": "pt", "table": copy.deepcopy(block["table"]),
                   "provider": "PyMuPDF_native_source", "human_review_status": "unreviewed"}
                  for block in core["blocks"] if block["type"] == "table"]
        yield {"page_id": h["page_id"], "source_file_id": h["source_file_id"],
               "source_sha256": entry["source_sha256"], "original_source": copy.deepcopy(h["original_source"]),
               "source_page": copy.deepcopy(h["source_page"]),
               "native_execution_source": copy.deepcopy(h["native_execution_source"]),
               "prepared_manifest_page": copy.deepcopy(h["prepared_manifest_page"]),
               "final_text": h["final_output"]["text"], "seal_text": h["final_output"]["seal_text"],
               "sections": copy.deepcopy(h["native_prediction"]["sections"]), "tables": tables,
               "native_observations": copy.deepcopy(h["native_observations"]),
               "canonical_image": copy.deepcopy(h["canonical_image"]),
               "canonical_image_absolute_path": str(image), "page_json_absolute_path": str(path),
               "project_binding": {"status": "unbound", "project_key": None},
               "human_review_status": "unreviewed", "final_bid_page_number": None,
               "provider_dependencies": [], "new_OCR_API_calls": 0}
    if len(seen) != index["page_count"]:
        raise ValueError("Native handoff coverage changed")


def export_native_handoff(manifest_paths, selected_page_ids, output_dir, *, expected_source_records=None, poppler_renderer=None, schema_path=None):
    """Export eligible native pages from source material, never from cloud results.

    `expected_source_records` may contain frozen source/native PDF hashes, but
    cannot supply text, blocks, tables or other predicted fields.
    """
    output = Path(output_dir).resolve()
    if (output / "native_index.json").exists():
        raise ValueError("Use a new native draft directory")
    output.mkdir(parents=True, exist_ok=True)
    records = {}
    for manifest_path in manifest_paths:
        path = Path(manifest_path).resolve()
        for row in _load(path):
            if row["page_id"] in records:
                raise ValueError("Duplicate source page in native manifests")
            records[row["page_id"]] = (path, row)
    selected = set(selected_page_ids)
    if not selected <= set(records):
        raise ValueError("Unknown native source pages")
    schema_path = Path(schema_path) if schema_path else Path(__file__).with_name("schemas") / "intermediate.schema.json"
    validator = Draft202012Validator(_load(schema_path), format_checker=FormatChecker())
    shutil.copyfile(schema_path, output / "intermediate.schema.json")
    entries, validation = [], []
    generated_at = datetime.now(timezone.utc).isoformat()
    for pid in sorted(selected):
        manifest_path, row = records[pid]
        def resolved(value):
            p = Path(value);return p.resolve() if p.is_absolute() else (manifest_path.parent / p).resolve()
        source = resolved(row["source_path"])
        source_sha = _sha(source)
        native_pdf = source if source.suffix.lower() == ".pdf" else resolved(row["pdf_path"])
        native_pdf_sha = _sha(native_pdf)
        original_page = int(row.get("original_page_number", row["page_number"]))
        native_page = original_page if source.suffix.lower() == ".pdf" else int(row["page_number"])
        expected = (expected_source_records or {}).get(pid, {})
        if row.get("source_sha256") and row["source_sha256"] != source_sha:
            raise ValueError("Original native source SHA changed")
        if expected and (expected["source_sha256"] != source_sha or expected["native_pdf_sha256"] != native_pdf_sha):
            raise ValueError("Frozen source identity changed")
        candidate = recognize_native_page(native_pdf, native_page, expected_pdf_sha256=native_pdf_sha)
        if not candidate["eligible"]:
            raise ValueError("Native export rejects an ineligible source page")
        raster = resolved(row["raster_path"])
        raster_sha = _sha(raster)
        if raster_sha != row["raster_sha256"]:
            raise ValueError("Canonical source raster changed")
        dpi = int(row["raster_dpi"])
        with fitz.open(native_pdf) as doc:
            pg = doc[native_page-1]
            pix = pg.get_pixmap(dpi=dpi, alpha=False)
            with Image.open(raster) as img:
                rgb = img.convert("RGB")
                pixels_equal = rgb.size == (pix.width, pix.height) and rgb.tobytes() == pix.samples
                render_provider = "PyMuPDF"
                if not pixels_equal and poppler_renderer:
                    # The original Word corpus was rendered with Poppler. A
                    # different antialiaser need not produce identical pixels.
                    with tempfile.TemporaryDirectory(prefix="native_render_", dir=output) as temp:
                        target = Path(temp) / "source"
                        subprocess.run([str(poppler_renderer), "-f", str(native_page), "-l", str(native_page),
                                        "-singlefile", "-png", "-r", str(dpi), str(native_pdf), str(target)],
                                       capture_output=True, check=True, timeout=60)
                        with Image.open(target.with_suffix(".png")) as rendered:
                            verified = rendered.convert("RGB")
                            pixels_equal = verified.size == rgb.size and verified.tobytes() == rgb.tobytes()
                    render_provider = "Poppler_explicit_verification"
                if not pixels_equal:
                    raise ValueError("Canonical raster is not the current native PDF page render")
            words = [{"word_index": i, "text": item[4], "bbox_pt": list(item[:4]),
                      "pdf_block_index": item[5], "pdf_line_index": item[6], "pdf_word_index": item[7],
                      "codepoints": [f"U+{ord(c):04X}" for c in item[4]]}
                     for i, item in enumerate(pg.get_text("words", sort=False))]
            glyphs = []
            for block in pg.get_text("rawdict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line["spans"]:
                        for char in span["chars"]:
                            glyphs.append({"char": char["c"], "codepoint": f"U+{ord(char['c']):04X}",
                                           "bbox_pt": list(char["bbox"]), "origin_pt": list(char["origin"]),
                                           "font": span["font"], "font_size_pt": span["size"]})
            width, height = pg.rect.width, pg.rect.height
        asset_id = "source_" + raster_sha[:24]
        asset_rel = "assets/" + raster_sha + ".png"
        asset_path = output / asset_rel;asset_path.parent.mkdir(exist_ok=True)
        if not asset_path.exists():shutil.copyfile(raster, asset_path)
        blocks = copy.deepcopy(candidate["blocks"])
        for block in blocks:block["reading_order"] += 1
        blocks.insert(0, {"id": "native-page-evidence", "page": native_page, "bbox": [0, 0, width, height],
                          "bbox_unit": "pt", "type": "image", "reading_order": 0, "text": "",
                          "source": "rule", "verification_status": "needs_review", "needs_review": True,
                          "image": {"asset_id": asset_id, "alt_text": "Unmodified full source page render"}})
        basis = "original_pdf_page" if source.suffix.lower() == ".pdf" else "recorded_office_conversion_pdf_page"
        original_source = {"file": {"path": str(source), "sha256": source_sha},
                           "page_number": original_page, "page_number_basis": basis}
        core = {"schema_version": "1.0.0",
                "document": {"source_file": str(source), "source_type": "pdf" if basis == "original_pdf_page" else "mixed",
                             "source_hash_sha256": source_sha, "page_count": 1, "generated_at": generated_at,
                             "engine_name": "PyMuPDF_native_source_candidate", "engine_version": fitz.VersionBind,
                             "schema_version": "1.0.0", "render_dpi_default": dpi,
                             "notes": "Source-only native draft. No cloud text/layout/probabilities. Office page numbers belong to recorded conversion PDF. Model review is not human approval."},
                "coordinate_system": {"origin": "top-left", "x_axis": "rightward", "y_axis": "downward", "default_unit": "pt"},
                "pages": [{"page_number": native_page, "width": width, "height": height, "unit": "pt", "render_dpi": dpi, "rotation": 0}],
                "blocks": blocks,
                "assets": [{"id": asset_id, "type": "image", "path": "../" + asset_rel, "hash_sha256": raster_sha,
                            "width_px": pix.width, "height_px": pix.height, "original_dpi": dpi, "source_page": native_page}],
                "native_handoff": {"contract_version": "pure-native-handoff:0.1.0", "page_id": pid, "source_file_id": row["file_id"],
                                   "original_source": original_source,
                                   "source_page": {"source_page_number": original_page, "source_page_number_basis": basis},
                                   "native_execution_source": {"file": {"path": str(native_pdf), "sha256": native_pdf_sha}, "page_number": native_page},
                                   "prepared_manifest_page": {"page_number": row["page_number"], "meaning": "Upstream prepared manifest page, not native execution page"},
                                   "canonical_image": {"path": asset_rel, "sha256": raster_sha, "width_px": pix.width, "height_px": pix.height, "render_dpi": dpi},
                                   "native_prediction": copy.deepcopy(candidate["prediction"]),
                                   "final_output": {"text": candidate["prediction"]["text"], "seal_text": candidate["prediction"]["seal"], "final_bid_page_number": None, "proof_page_number": None},
                                   "native_observations": {"provider": "PyMuPDF_native_source", "coordinate_frame": "native_source_pdf_pt",
                                                           "words": words, "glyphs": glyphs, "confidence": None, "confidence_origin": "not_available"},
                                   "source_render_pixels_verified": True, "source_render_provider": render_provider,
                                   "provider_dependencies": [], "new_OCR_API_calls": 0,
                                   "human_review_status": "unreviewed", "project_binding": {"status": "unbound", "project_key": None}}}
        validator.validate(core)
        page_path = output / "pages" / (pid + ".json")
        _write(page_path, core)
        entries.append({"page_id": pid, "source_sha256": source_sha, "path": str(page_path.relative_to(output)),
                        "sha256": _sha(page_path), "final_text_sha256": _text_sha(candidate["prediction"]["text"])})
        validation.append({"page_id": pid, "core_schema_valid": True, "source_render_pixels_equal": True,
                           "render_verification_provider": render_provider,
                           "native_words": len(words), "native_glyphs": len(glyphs),
                           "native_tables": sum(b["type"] == "table" for b in blocks), "cloud_fields_consumed": 0})
    code = '"""Portable pure-native source reader. No OCR/network."""\nfrom __future__ import annotations\nimport copy\nimport hashlib\nimport json\nfrom pathlib import Path\n\n'
    code += "\n\n".join(inspect.getsource(fn) for fn in (_load, _sha, _text_sha, iter_native_pages))
    code += "\n\niter_round3_pages = iter_native_pages\n"
    (output / "native_reader.py").write_text(code, encoding="utf-8")
    index = {"contract_version": "pure-native-handoff:0.1.0", "page_count": len(entries), "pages": entries,
             "reader": {"path": "native_reader.py", "sha256": _sha(output / "native_reader.py"), "iterator": "iter_native_pages"},
             "schema": {"path": "intermediate.schema.json", "sha256": _sha(output / "intermediate.schema.json")},
             "project_binding": {"status": "unbound", "project_key": None}, "human_review_status": "unreviewed"}
    _write(output / "native_index.json", index)
    readback = list(iter_native_pages(output / "native_index.json"))
    if len(readback) != len(selected):raise ValueError("Native handoff readback failed")
    report = {"status": "passed", "pages": len(readback), "core_schema_valid": True,
              "source_render_pixels_verified_pages": len(validation), "validation": validation,
              "provider_dependencies": [], "new_OCR_API_calls": 0,
              "semantic_admission": "See strict acceptance_v2; structurally valid export is not recognition quality approval"}
    _write(output / "validation.json", report)
    return report


# Stable suite-compatible iterator spelling.
iter_round3_pages = iter_native_pages
