"""Native-only file and Unicode helpers."""
from __future__ import annotations
import hashlib,json,unicodedata
from pathlib import Path

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def norm(value):
    return "".join(c for c in unicodedata.normalize("NFKC", value or "") if not c.isspace())
