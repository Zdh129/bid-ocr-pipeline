"""Dependency and byte-identity helpers; no credential or OCR-service access."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path

ENVIRONMENT = Path(__file__).resolve().parent
RELEASE = ENVIRONMENT.parent


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def checked_asset(ref):
    path = (ENVIRONMENT / ref['path']).resolve()
    if not path.is_relative_to(ENVIRONMENT) or sha(path) != ref['sha256']:
        raise ValueError('Frozen asset missing, escaped, or changed: ' + ref['path'])
    return path


def verify_vendored():
    manifest = load(ENVIRONMENT / 'vendor_manifest.json')
    for item in manifest['files']:
        p = checked_asset(item)
        if p.stat().st_size != item['bytes']:
            raise ValueError('Vendor byte length changed: ' + item['path'])
    frozen = load(ENVIRONMENT / 'frozen_environment.json')
    for item in frozen['models'] + [frozen['rapid_default_config'], frozen['model_registry'], frozen['vision_source'], frozen['vision_configuration']]:
        checked_asset(item)
    return frozen, len(manifest['files'])


def pins():
    pairs = []
    for raw in (ENVIRONMENT / 'requirements-macos-arm64-py312.lock').read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        name, version = line.split('==')
        pairs.append((name, version))
    return pairs
