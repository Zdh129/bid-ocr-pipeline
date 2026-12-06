"""Verify the unchanged frozen V2 source manifest."""
from pathlib import Path
from . import engine as E

def source_audit(source_root):
    root = Path(source_root).resolve()
    manifest_path = Path(__file__).with_name("source_manifest.json")
    manifest = E.read_json(manifest_path)
    observed = {}
    for relative, expected in manifest["source_sha256"].items():
        path = root / relative
        observed[relative] = E.sha(path)
        if observed[relative] != expected:
            raise ValueError(f"Frozen V2 source/configuration SHA mismatch: {path}")
    return {"source_root": str(root), "frozen_commit": manifest["frozen_commit"],
            "manifest_sha256": E.sha(manifest_path), "verified_files": len(observed),
            "source_sha256": observed}

