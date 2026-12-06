"""Path-explicit adapters around the byte-preserved recognition sources."""
from __future__ import annotations
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WORKSPACE = HERE / 'workspace'


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def ref(path):
    path = Path(path).resolve()
    return {'path': str(path), 'sha256': sha(path)}


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def configure():
    for path in [ROOT, WORKSPACE, WORKSPACE / 'test_run']:
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    os.environ['REPO_ROOT'] = str(WORKSPACE / 'repo_fixed')
    os.environ['V2_ROOT'] = str(WORKSPACE / 'repo_fixed/V2')
    os.environ['PYTHONDONTWRITEBYTECODE'] = '1'


def verify_sources():
    value = load(HERE / 'vendor_manifest.json')
    for item in value['files']:
        path = HERE / item['path']
        if sha(path) != item['sha256']:
            raise ValueError('Vendored recognition source changed: ' + item['path'])
    return len(value['files'])


def job(action, config):
    """Offline jobs get fresh processes so import/path/socket guards cannot leak."""
    config = Path(config).resolve()
    env = dict(os.environ)
    audit_path = os.environ.get('OCR_RELEASE_VERIFY_PYTHONPATH', '')
    env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=os.pathsep.join(p for p in [str(ROOT), audit_path] if p))
    log = config.parent / (action + '.log')
    with log.open('w', encoding='utf-8') as stream:
        result = subprocess.run([sys.executable, '-B', str(HERE / 'jobs.py'), action, '--config', str(config)],
                                env=env, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError('Offline stage failed; source data retained, see ' + str(log))


def partition_doc_requests(requests, out_dir):
    """Transport/page mapping only; raster image streams are not recompressed."""
    import pymupdf as fitz
    out_dir = Path(out_dir)
    result = []
    for original in requests:
        if original['kind'] != 'docparser':
            result.append(original)
            continue
        with fitz.open(original['pdf_path']) as source:
            page_keys = sorted(original['page_map'], key=int)
            for start in range(0, len(source), 10):
                end = min(start + 10, len(source))
                target = out_dir / 'document_parts' / (original['request_id'] + '_part' + str(start).zfill(5) + '.pdf')
                target.parent.mkdir(parents=True, exist_ok=True)
                part = fitz.open()
                part.insert_pdf(source, from_page=start, to_page=end-1)
                part.save(target, garbage=4, deflate=True)
                part.close()
                if target.stat().st_size > 50 * 1024 * 1024:
                    raise ValueError('A ten-page input exceeds50MiB; explicit smaller splitting is required')
                actual_keys = page_keys[start:end]
                result.append({**original, 'request_id': original['request_id'] + '_part' + str(start).zfill(5),
                    'pdf_path': str(target.resolve()), 'input_sha256': sha(target), 'page_count': end-start,
                    'page_map': {q: original['page_map'][q] for q in actual_keys},
                    'response_page_map': {str(i): int(q) for i,q in enumerate(actual_keys)},
                    'output_raw_part': str(target.with_suffix('.response.json').resolve()),
                    'combined_output_raw': original['output_raw'], 'requires_pdf_split_before_call': False})
    return result


def materialize_receipts(plan_path, state):
    """Map immutable actual receipts into the exact original cached-input format."""
    configure()
    from ocr_suite.core.request_cache import LedgerReceiptCache
    from prepare_pipeline_cache import mapped_response
    from cloud import collector_base
    requests = load(plan_path)['requests']
    cache = LedgerReceiptCache(state)
    for request in requests:
        payload = cache.get_request(request, verify_input=True)
        if request['kind'] == 'docparser':
            write(request['output_raw_part'], payload)
        else:
            if request.get('api_raw_output'):
                write(request['api_raw_output'], payload)
            write(request['canonical_raw_output'], mapped_response(payload, request))
    collector_base.merge_part_results([r for r in requests if r['kind']=='docparser'], strict=True)


def runtime_config(path):
    config = load(path)
    for key in ['dependency_path', 'model_protocol', 'vision_executable', 'vision_configuration']:
        if key in config and not Path(config[key]).is_absolute():
            config[key] = str((Path(path).resolve().parent / config[key]).resolve())
    if sha(config['model_protocol']) != config['model_protocol_sha256']:
        raise ValueError('Local model protocol differs')
    return config
