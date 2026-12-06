"""Standard-library reader for a multi-cohort, source-bound recognition bundle."""
from __future__ import annotations
import hashlib
import importlib.util
import json
from pathlib import Path


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(data)
    return h.hexdigest()


def _child(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Bundle reference leaves its root directory")
    return path


def iter_pages(index_path, expected_project_key=None, verify_hashes=True):
    """Yield exact text, cells, source pages and evidence without OCR/network."""
    index_path = Path(index_path).resolve()
    index, root = _load(index_path), index_path.parent
    if index.get("schema_version") != "ocr-suite-bundle:1.0.0":
        raise ValueError("Unsupported recognition bundle")
    seen, cohort_names = set(), set()
    for cohort in index["cohorts"]:
        if cohort["name"] in cohort_names:
            raise ValueError("Duplicate cohort identity")
        cohort_names.add(cohort["name"])
        reader = _child(root, cohort["reader"]["path"])
        handoff = _child(root, cohort["index"]["path"])
        if verify_hashes and (_sha(reader) != cohort["reader"]["sha256"] or _sha(handoff) != cohort["index"]["sha256"]):
            raise ValueError("Recognition cohort index or portable reader changed")
        spec = importlib.util.spec_from_file_location("_verified_suite_reader_" + _sha(reader)[:12], reader)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        count = 0
        for record in module.iter_round3_pages(handoff, expected_project_key, verify_hashes):
            if record["page_id"] in seen:
                raise ValueError("Duplicate page identity across configured cohorts")
            seen.add(record["page_id"])
            record["cohort_name"] = cohort["name"]
            count += 1
            yield record
        if count != cohort["page_count"]:
            raise ValueError("Cohort page count differs from bundle")
    if len(seen) != index["page_count"]:
        raise ValueError("Recognition bundle page coverage changed")
