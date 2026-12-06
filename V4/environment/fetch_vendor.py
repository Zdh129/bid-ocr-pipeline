#!/usr/bin/env python3
"""Restore ONLY missing official frozen model files from a pinned PyPI wheel."""
from __future__ import annotations
import argparse
import hashlib
import io
from pathlib import Path
import urllib.request
import zipfile
from common import ENVIRONMENT, load, sha

WHEEL_URL = 'https://files.pythonhosted.org/packages/59/07/203065283bba0c5e9c10af3602dc25ab3e59ee54dc2d1d22c8faeabf5ed8/rapidocr-3.10.0-py3-none-any.whl'
WHEEL_SHA256 = '2fc34e26cd0f48514804a94f8832283039c7334076bff60768b1fed9ad068050'
WHEEL_BYTES = 27288134
PYPI_METADATA_URL = 'https://pypi.org/pypi/rapidocr/3.10.0/json'


def ensure_models(download=False):
    frozen = load(ENVIRONMENT / 'frozen_environment.json')
    missing = []
    for model in frozen['models']:
        path = (ENVIRONMENT / model['path']).resolve()
        if not path.is_relative_to(ENVIRONMENT / 'vendor/rapidocr/models'):
            raise ValueError('Model path escaped the frozen model directory')
        if path.exists():
            if sha(path) != model['sha256']:
                raise ValueError('Existing model differs; refusing to replace it: ' + model['path'])
        else:
            missing.append((model,path))
    if not missing:
        return {'model_files_present':3,'downloaded':0}
    if not download:
        raise FileNotFoundError('Missing model files. Run python3.12 environment/fetch_vendor.py --download or environment/bootstrap.py')
    print('Downloading frozen official RapidOCR wheel from files.pythonhosted.org (27.3 MB)...',flush=True)
    request = urllib.request.Request(WHEEL_URL, headers={'User-Agent':'bid-ocr-repro-model-bootstrap/1.0'})
    with urllib.request.urlopen(request, timeout=120) as response:
        if not response.url.startswith('https://files.pythonhosted.org/'):
            raise ValueError('Unexpected official download destination')
        payload = response.read(WHEEL_BYTES + 1)
    if len(payload) != WHEEL_BYTES or hashlib.sha256(payload).hexdigest() != WHEEL_SHA256:
        raise ValueError('Official wheel length or SHA256 differs; no model installed')
    writes = []
    with zipfile.ZipFile(io.BytesIO(payload)) as wheel:
        for model,path in missing:
            contents = wheel.read('rapidocr/models/' + path.name)
            if len(contents) != model['bytes'] or hashlib.sha256(contents).hexdigest() != model['sha256']:
                raise ValueError('Actual wheel model differs from frozen research model: ' + path.name)
            writes.append((path,contents))
    for path,contents in writes:
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp = path.with_suffix('.onnx.download-tmp')
        tmp.write_bytes(contents)
        tmp.replace(path)
    return {'model_files_present':3,'downloaded':len(writes),'official_wheel_sha256':WHEEL_SHA256}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--download',action='store_true')
    args = parser.parse_args()
    print(ensure_models(download=args.download))
