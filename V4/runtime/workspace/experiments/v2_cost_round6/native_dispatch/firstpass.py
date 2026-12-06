"""Source-only whole-file native dispatch before any paid first-pass worker.

This isolated experiment keeps native evidence separate from OCR observations.
It does not deduct a fee from a run that already read the removed observations.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
import importlib
import json
from pathlib import Path
import subprocess
import sys

from ocr_suite.core import engine as E, u_gate as G
from ocr_suite.core.scheduler import source_audit
from ocr_suite.native import plan_native_files, recognize_native_page
from experiments.v2_cost_round5.consumer_pruning.scanner import forbid_target_paths

ROOT = Path(__file__).resolve().parents[3]
ALLOWED_BACKENDS = {
    'experiments.v2_cost_round6.guarded_pipeline.run_winner',
    'experiments.v2_cost_round6.guarded_pipeline.run',
}


def worker(config_path, tag):
    E.install_offline_guard()
    config = E.read_json(config_path)
    if config['native_backend'] not in ALLOWED_BACKENDS:
        raise ValueError('Unsupported prepared first-pass backend')
    if E.sha(config['native_plan_file']) != config['native_plan_sha256']:
        raise ValueError('Source-only native plan changed before OCR worker')
    if tag in config['native_file_ids']:
        raise ValueError('Native whole file cannot enter a paid OCR worker')
    with forbid_target_paths(config['native_forbidden_ocr_paths']) as access:
        importlib.import_module(config['native_backend']).worker(config, tag)
    E.write_json(Path(config['out'])/'intermediate'/tag/'native_dispatch_access.json', {
        'source_native_plan_sha256': config['native_plan_sha256'],
        'native_dedicated_OCR_read_attempts': access['target_read_attempts'],
        'forbidden_paths_count': len(config['native_forbidden_ocr_paths']),
        'native_files_excluded_before_worker_dispatch': config['native_file_ids'],
    })


def run(base_config, output, backend, workers=2):
    E.install_offline_guard()
    if backend not in ALLOWED_BACKENDS:
        raise ValueError('Unsupported prepared first-pass backend')
    config = E.read_json(base_config)
    out = Path(output).resolve()
    if not out.is_relative_to(ROOT/'test_run/v2_cost_round6/native_dispatch') or out.exists():
        raise ValueError('Use a fresh native-dispatch experiment output')
    out.mkdir(parents=True)
    original_contract = E.contract(config['contract'])
    manifest = Path(original_contract['manifest_path'])
    if E.sha(manifest) != original_contract['manifest_sha256']:
        raise ValueError('Source manifest changed')
    # No prediction, normalized B, individual OCR or ledger response is opened
    # until the source-only whole-file eligibility plan has been persisted.
    plan = plan_native_files(manifest, profile='conservative')
    native_ids = set(plan['native_file_ids'])
    native_pages = set(plan['native_page_ids'])
    if not native_ids:
        raise ValueError('No source-only whole-file native candidate')
    native_file = out/'native_plan_before_OCR.json'
    E.write_json(native_file, plan)
    segments = original_contract['segments']
    for segment in segments:
        if segment['tag'] in native_ids and not set(segment['page_map'].values()) <= native_pages:
            raise ValueError('Native gate must cover the entire configured file')
    filtered_rows = [r for r in E.read_json(manifest) if r['page_id'] not in native_pages]
    filtered_manifest = out/'OCR_only_source_manifest.json'
    E.write_json(filtered_manifest, filtered_rows)
    contract = {**original_contract, 'segments': [s for s in segments if s['tag'] not in native_ids],
                'manifest_path': str(filtered_manifest), 'manifest_sha256': E.sha(filtered_manifest)}
    contract_path = out/'OCR_only_source_contract.json'
    E.write_json(contract_path, contract)
    forbidden = set()
    for s in segments:
        if s['tag'] not in native_ids:
            continue
        forbidden.add(Path(s['orig_b_doc']).resolve())
        for key in ('orig_scheme_a', 'p2_scheme_a'):
            forbidden.update(p.resolve() for p in (Path(s[key])/'raw').rglob('*.json'))
    for field in ('request_plan', 'supplemental_plan', 'u_plan'):
        for request in G.load_request_plan(config[field]):
            if request.get('file_id', request.get('segment')) not in native_ids:
                continue
            forbidden.add((Path(config['state_dir'])/'responses'/(G.identity(request)[0]+'.json')).resolve())
            for key in ('api_raw_output', 'canonical_raw_output'):
                if request.get(key):
                    forbidden.add(Path(request[key]).resolve())
    config.update(out=str(out), contract=str(contract_path), native_backend=backend,
                  native_file_ids=sorted(native_ids), native_plan_file=str(native_file),
                  native_plan_sha256=E.sha(native_file), native_forbidden_ocr_paths=sorted(map(str, forbidden)))
    config_path = out/'config.json'
    E.write_json(config_path, config)
    source_before = source_audit(config['source_root'])
    frozen = {str(p): E.sha(p) for p in [Path(__file__), Path(base_config), manifest, native_file,
              contract_path, filtered_manifest]+list((ROOT/'ocr_suite').rglob('*.py'))}
    backend_freeze = E.read_json(Path(base_config).parent/'input_code_freeze.json')
    for path, expected in backend_freeze.items():
        if Path(path).suffix == '.py':
            if E.sha(path) != expected:
                raise ValueError('Prepared backend code changed before native dispatch')
            frozen[path] = expected
    E.write_json(out/'input_code_freeze.json', frozen)
    def one(tag):
        with (out/(tag+'.log')).open('w') as log:
            process = subprocess.run([sys.executable, '-B', '-m',
                'experiments.v2_cost_round6.native_dispatch.firstpass', '_worker',
                '--config', str(config_path), '--tag', tag], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        if process.returncode:
            raise RuntimeError(str(out/(tag+'.log')))
        return E.read_json(out/'intermediate'/tag/'report.json')
    with ThreadPoolExecutor(max_workers=workers) as pool:
        reports = list(pool.map(one, [s['tag'] for s in contract['segments']]))
    pages, staged_segments = {}, []
    for s in contract['segments']:
        work = out/'intermediate'/s['tag']
        pages.update(E.read_json(work/'prediction.json')['pages'])
        staged_segments.append(E.read_json(work/'execution_segment.json'))
    native_predictions = {}
    for row in plan['pages']:
        if row['page_id'] not in native_pages:
            continue
        candidate = recognize_native_page(row['native_pdf'], row['native_pdf_page'],
                                          expected_pdf_sha256=row['native_pdf_sha256'])
        if not candidate['eligible']:
            raise ValueError('Frozen native source no longer eligible')
        native_predictions[row['page_id']] = candidate['prediction']
    E.write_json(out/'native_prediction_source_only.json', {'pages': native_predictions})
    if set(pages) & set(native_predictions):
        raise ValueError('Native/OCR page overlap')
    pages.update(native_predictions)
    if set(pages) != {r['page_id'] for r in E.read_json(manifest)}:
        raise ValueError('Native dispatch lost a configured source page')
    E.write_json(out/'prediction.json', {'pages': pages, 'version': 'source_native_plus_paid_OCR_development',
                                        'new_API_calls': 0, 'recognition_quality_admitted': False})
    E.write_json(out/'execution_contract.json', {**contract, 'segments': staged_segments})
    ids = sorted({rid for report in reports for rid in report['request_ids']})
    E.write_json(out/'request_schedule.json', {'request_ids': ids, 'native_file_ids': sorted(native_ids),
        'scope': 'Whole actual parent probes remain charged even when a tile belongs to a native source file'})
    if source_audit(config['source_root']) != source_before or any(E.sha(p) != sha for p,sha in frozen.items()):
        raise ValueError('Native dispatch source/code inputs changed')
    E.write_json(out/'report.json', {'status': 'completed_development_firstpass_native_dispatch',
        'page_count': len(pages), 'OCR_pages': len(pages)-len(native_pages), 'native_pages': sorted(native_pages),
        'native_dedicated_OCR_read_attempts': [], 'source_only_selection': True,
        'new_API_calls': 0, 'typed_native_export_and_evidence_not_yet_integrated': True,
        'quality_admitted': False})
    print(json.dumps({'pages': len(pages), 'native_files': sorted(native_ids), 'OCR_segments': len(reports)}, ensure_ascii=False))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['run', '_worker'])
    p.add_argument('--config', required=True)
    p.add_argument('--output'); p.add_argument('--backend', choices=sorted(ALLOWED_BACKENDS))
    p.add_argument('--workers', type=int, default=2); p.add_argument('--tag')
    a = p.parse_args()
    if a.action == '_worker':
        worker(a.config, a.tag)
    else:
        run(a.config, a.output, a.backend, a.workers)
