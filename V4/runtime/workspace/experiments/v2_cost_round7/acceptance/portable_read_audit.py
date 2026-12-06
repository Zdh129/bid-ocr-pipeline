#!/usr/bin/env python3
"""Read a portable bundle with active producer-workspace reads blocked.

Original source pages and extracted execution pages have separate authorities.
This diagnostic does not change a candidate, gold, quality score, or API ledger.
"""
import argparse
from decimal import Decimal
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
AC = ROOT / 'test_run/v2_cost_round7/acceptance'


def read(path):
    return json.loads(Path(path).read_text())


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()


def ref(path):
    return {'path': str(Path(path).resolve()), 'sha256': sha(path)}


def run(a):
    sys.dont_write_bytecode = True
    bundle = Path(a.bundle).resolve()
    candidate = Path(a.candidate).resolve()
    rows = {r['page_id']: r for r in map(json.loads, candidate.read_text().splitlines())}
    baseline = read(AC / 'baseline_pages.json')
    authority = {r['page_id']: r for r in read(a.source_authority)['pages']}
    expected = read(a.expected_cost_report)
    index = read(bundle / 'suite_index.json')
    physical = read(bundle / 'physical_request_manifest.json')
    issues = []
    keys = [r['physical_key'] for r in physical['requests']]
    wanted = set(expected['physical_request_union'])
    fee = sum(Decimal(str(r['fee_fen'])) for r in physical['requests']) / 100
    if len(keys) != len(set(keys)) or set(keys) != wanted:
        issues.append('physical_API_union_changed')
    if fee != Decimal(expected['total_full_cold_API_CNY']):
        issues.append('full_physical_API_fee_changed')
    active = True
    opens = 0
    denied = []

    def audit(event, args):
        nonlocal opens
        if not active or event != 'open' or not isinstance(args[0], (str, bytes)):
            return
        p = Path(args[0]).resolve()
        opens += 1
        if p.is_relative_to(ROOT) and not p.is_relative_to(bundle):
            denied.append(str(p))
            raise PermissionError('External producer-workspace open blocked by independent reader audit')

    spec = importlib.util.spec_from_file_location('_independent_portable', bundle / 'suite_reader.py')
    module = importlib.util.module_from_spec(spec)
    sys.addaudithook(audit)
    started = time.perf_counter()
    spec.loader.exec_module(module)
    records = list(module.iter_pages(bundle / 'suite_index.json', verify_hashes=True))
    wall = time.perf_counter() - started
    active = False
    if len(records) != 167 or {r['page_id'] for r in records} != set(rows):
        issues.append('same167_page_scope_changed')
    subset_pages = []
    for r in records:
        pid = r['page_id']
        c, b, source = rows[pid], baseline[pid]['corpus'], authority[pid]
        if r['final_text'] != c['text'] or r['seal_text'] != c.get('seal', ''):
            issues.append('text_or_seal_changed:' + pid)
        for key in ['source_id', 'source_sha256', 'source_file_id', 'source_file',
                    'project_binding', 'generation_pagination']:
            if r[key] != b[key]:
                issues.append('identity_or_boundary_changed:' + pid + ':' + key)
        attachment = r['original_page_attachment']
        execution = r.get('execution_source_page', r['source_page'])
        if r['source_page']['source_page_number'] != source['original_page_number']:
            issues.append('original_source_page_changed:' + pid)
        if attachment['original_page_number'] != source['original_page_number']:
            issues.append('attachment_original_page_changed:' + pid)
        if execution['source_page_number'] != b['source_page']['source_page_number']:
            issues.append('execution_page_changed:' + pid)
        if attachment['original_file']['sha256'] != source['source_sha256']:
            issues.append('original_source_SHA_changed:' + pid)
        if attachment['canonical_image']['sha256'] != source['image_sha256']:
            issues.append('original_raster_SHA_changed:' + pid)
        if source['original_page_number'] != execution['source_page_number']:
            subset_pages.append({'page_id': pid, 'original_page_number': source['original_page_number'],
                                 'execution_page_number': execution['source_page_number']})
    value = {
        'schema': 'r7-fresh-driver-portable-independent-read:2.0',
        'status': 'passed_guarded_same167_read_original_and_execution_mapping_and_physical_fee' if not issues else 'failed',
        'issues': issues, 'bundle': str(bundle), 'candidate': ref(candidate),
        'suite_index': ref(bundle / 'suite_index.json'),
        'artifact_manifest': ref(bundle / 'artifact_manifest.json'),
        'source_authority': ref(a.source_authority), 'expected_actual_cost': ref(a.expected_cost_report),
        'audit_code': ref(__file__), 'pages': len(records),
        'source_files': len({r['source_file_id'] for r in records}),
        'physical_request_union': len(keys), 'full_cold_API_CNY': str(fee),
        'all167_exact_text_seals_source_identity_project_pagination_verified': not issues,
        'original_and_execution_page_numbers_separately_verified': not issues,
        'extracted_subset_pages_with_distinct_original_number': subset_pages,
        'reader_verify_hashes': True, 'reader_open_events': opens,
        'denied_external_workspace_reads': denied, 'readback_wall_seconds': wall,
        'readback_time_is_not_OCR_latency': True, 'relocation_done_by_this_probe': False,
        'supersedes': 'fresh_rescue_driver_e2e_v2_portable_read_independent.json',
        'revision_reason': 'The earlier probe directly compared public original source pages to base extracted execution pages. This version independently verifies both mappings and the original file/image SHAs. Bundle and candidate bytes are unchanged.',
        'human_gold_pages': 0, 'new_blind_test': False, 'new_API_calls': 0,
        'provider_invoice_verified': False, 'local_compute_CNY': None,
        'full_cold_end_to_end_latency_ms': None,
    }
    with Path(a.out).open('x') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write('\n')
    print(json.dumps({k: value[k] for k in ['status', 'issues', 'pages', 'physical_request_union', 'full_cold_API_CNY']}))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    for name in ['bundle', 'candidate', 'expected-cost-report', 'out']:
        p.add_argument('--' + name, required=True)
    p.add_argument('--source-authority', default=str(ROOT / 'test_run/v2_cost_round7/source_input_manifest.json'))
    run(p.parse_args())
