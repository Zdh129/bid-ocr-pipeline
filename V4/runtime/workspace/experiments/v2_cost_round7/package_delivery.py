"""Archive the already audited R7 output; never run OCR or call a service."""
from __future__ import annotations

import hashlib
import json
import re
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs/ocr_cost_round7_20261130"
AUDIT = ROOT / "test_run/v2_cost_round7/acceptance"
BUNDLE = ROOT / "test_run/v2_cost_round7/rapid_hybrid/rescue_driver_e2e_v2/overlay/portable_bundle"


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for data in iter(lambda: f.read(1024 * 1024), b""):
            h.update(data)
    return h.hexdigest()


def write(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def bundle_zip() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    evidence = json.loads((AUDIT / "final_acceptance_evidence_index_v1.json").read_text())
    assert digest(BUNDLE / "suite_index.json") == evidence["portable_suite_index"]["sha256"]
    target = OUT / "第七轮_严格回归通过候选_167页便携交接包.zip"
    if target.exists():
        raise FileExistsError(target)
    began = time.perf_counter()
    items = []
    secret_hits = []
    # Auth credentials must not be embedded in a distributable data bundle.
    token_pattern = re.compile(rb"(?<![A-Za-z0-9_])(?:sk-[A-Za-z0-9_-]{24,}|Bearer [A-Za-z0-9_.-]{24,})")
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as z:
        for p in sorted(BUNDLE.rglob("*")):
            if not p.is_file():
                continue
            if p.is_symlink():
                raise ValueError("Portable delivery must contain real files")
            if p.suffix in {".json", ".jsonl", ".txt", ".py"}:
                if token_pattern.search(p.read_bytes()):
                    secret_hits.append(str(p.relative_to(BUNDLE)))
            arc = "portable_bundle/" + p.relative_to(BUNDLE).as_posix()
            z.write(p, arc)
            items.append({"path": arc, "bytes": p.stat().st_size, "sha256": digest(p)})
        if secret_hits:
            raise ValueError("Potential credential content; archive must not be delivered")
        for name in ["交接说明.txt", "verify_bundle.py"]:
            z.write(OUT / name, name)
        z.writestr("bundle_file_manifest.json", json.dumps(items, ensure_ascii=False, indent=2))
    with zipfile.ZipFile(target) as z:
        bad = z.testzip()
        assert bad is None, bad
        assert len(z.infolist()) == len(items) + 3
        assert z.read("portable_bundle/suite_index.json") == (BUNDLE / "suite_index.json").read_bytes()
    result = {
        "schema": "r7-reviewed-portable-archive-delivery:1.0",
        "created_UTC": datetime.now(timezone.utc).isoformat(),
        "archive": str(target), "archive_bytes": target.stat().st_size,
        "archive_sha256": digest(target), "bundle_files": len(items),
        "uncompressed_bundle_bytes": sum(x["bytes"] for x in items),
        "zip_CRC_all_entries_passed": True, "potential_token_pattern_hits": 0,
        "source_suite_index_sha256": digest(BUNDLE / "suite_index.json"),
        "file_manifest_sha256": hashlib.sha256(json.dumps(items, ensure_ascii=False, indent=2).encode()).hexdigest(),
        "evidence_index_sha256": digest(AUDIT / "final_acceptance_evidence_index_v1.json"),
        "observed_archive_seconds": time.perf_counter() - began,
        "new_API_calls": 0, "production_modified": False,
        "all167_true_accuracy_established": False, "formal_production_promotion": False,
    }
    write(OUT / "portable_archive_verification.json", result)
    return result


if __name__ == "__main__":
    print(json.dumps(bundle_zip(), ensure_ascii=False))
