"""Materialize already frozen actual observations for independent export QA.

This postselection step never chooses a route or opens a reference/final answer.
It copies actual chosen packed children or genuine canonical single responses.
"""
from __future__ import annotations
import argparse
from pathlib import Path

from ocr_suite.core import engine as E, u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules import retry
from experiments.v2_cost_round6.p2_shared_view.run import deny_original_raw

PROTOCOL = {'name': 'R6_postselection_actual_response_materialization:1.0',
            'selection': 'last actual execution trace per logical request, after all decisions frozen',
            'route_or_quality_decision': False, 'old_original_A_raw': False,
            'references_or_final_predictions': False, 'new_API_calls': 0}


def ref(path):
    path = Path(path).resolve()
    return {'path': str(path), 'sha256': E.sha(path)}


def build(firstpass):
    firstpass = Path(firstpass).resolve()
    summary = []
    for cohort in ('original', 'external', 'holdout'):
        out = firstpass/cohort
        config = E.read_json(out/'config.json')
        plans = {name: G.load_request_plan(config[name]) for name in
                 ('request_plan', 'supplemental_plan', 'u_plan', 'coverage_plan', 'vertical_plan')}
        known = {r['request_id']: r for rows in plans.values() for r in rows}
        supplemental = {r['request_id']: r for r in plans['supplemental_plan']}
        cache = LedgerReceiptCache(config['state_dir'])
        indices = {kind: E.read_json(config[name])['responses'] for kind, name in
                   (('coverage_retry', 'coverage_index'), ('reread', 'vertical_index'), ('vertical', 'vertical_index'))}
        mapping_files = {kind: config[name] for kind, name in
                         (('coverage_retry', 'coverage_mapping'), ('reread', 'vertical_mapping'), ('vertical', 'vertical_mapping'))}
        maps = {kind: E.read_json(path) for kind, path in mapping_files.items()}
        source_plan = E.read_json(config['supplemental_plan'])
        source_path = Path(source_plan['source_plan'])
        if not source_path.is_absolute():
            source_path = (Path(config['supplemental_plan']).parent/source_path).resolve()
        if E.sha(source_path) != source_plan['source_plan_sha256']:
            raise ValueError('Logical source plan changed')
        sources = {r['request_id']: r for r in E.read_json(source_path)['requests']}
        for report_path in sorted((out/'intermediate').glob('*/report.json')):
            segment = report_path.parent
            report = E.read_json(report_path)
            traces = {}
            for trace in report['derived_observations']:
                traces.setdefault(trace['request_id'], []).append(trace)
            dmap = {E.sha(p): p for p in (segment/'decisions').glob('*.json')}
            rows = []
            with deny_original_raw(config['all_original_raw_prefixes']):
                for rid, attempts in traces.items():
                    logical = supplemental[rid]
                    chosen = attempts[-1]
                    for attempt in attempts:
                        if attempt['decision_sha256'] not in dmap:
                            raise ValueError('Actual observation has no frozen decision')
                    actual_id = chosen['attempted_request_ids'][-1]
                    actual = known[actual_id]
                    key = G.identity(actual)[0]
                    if actual_id not in report['request_ids']:
                        raise ValueError('Chosen actual observation is not in paid closure')
                    # Actual raw receipt is verified only after the route decision.
                    raw = cache.get_request(actual, verify_input=True)
                    receipt = Path(config['state_dir'])/'responses'/f'{key}.json'
                    parent = None
                    if actual_id == rid:
                        canonical = retry._canonical_response(raw, logical)
                        role = 'actual_same_input_single_API'
                    else:
                        entry = indices[logical['kind']][cohort+'/'+rid]
                        if entry['packed_request_id'] != actual_id:
                            raise ValueError('Selected parent differs from actual split index')
                        canonical = E.read_json(entry['canonical_response'])
                        placements = [p for p in maps[logical['kind']]['placements']
                                      if p['packed_request_id'] == actual_id and any(
                                          a['cohort'] == cohort and a['request']['request_id'] == rid
                                          for a in p['source']['aliases'])]
                        if len(placements) != 1:
                            raise ValueError('Ambiguous actual source-to-parent mapping')
                        place = placements[0]
                        parent = {'request_id': actual_id, 'request_key_sha256': key,
                                  'receipt': ref(receipt), 'mapping_file': ref(mapping_files[logical['kind']]),
                                  'placement_source_key': place['source_key'],
                                  'source_to_mosaic': place['source_to_mosaic'],
                                  'source_box': place['source_box'], 'mosaic_box': place['mosaic_box'],
                                  'split_canonical_source': ref(entry['canonical_response'])}
                        role = 'actual_packed_API_split_child'
                    materialized = segment/'materialized_responses'/f'{rid}.json'
                    E.write_json(materialized, canonical)
                    attempted = sorted({identity for a in attempts for identity in a['attempted_request_ids']})
                    if not set(attempted) <= set(report['request_ids']):
                        raise ValueError('An actual probe was omitted from the schedule')
                    rows.append({'logical_request_id': rid, 'kind': logical['kind'],
                                 'logical_prepared_request': logical,
                                 'logical_request_key_sha256': G.identity(logical)[0],
                                 'logical_source_metadata': sources[rid], 'logical_source_plan': ref(source_path),
                                 'actual_request_id': actual_id, 'actual_request_key_sha256': key,
                                 'actual_request': actual, 'actual_receipt': ref(receipt),
                                 'actual_source_role': role, 'chosen_canonical_materialization': ref(materialized),
                                 'packed_parent_mapping': parent,
                                 'guard_decision': ref(dmap[chosen['decision_sha256']]),
                                 'all_decisions': [ref(dmap[a['decision_sha256']]) for a in attempts],
                                 'attempted_paid_request_ids': attempted,
                                 'attempted_paid_request_keys': sorted({G.identity(known[i])[0] for i in attempted}),
                                 'probability_and_character_geometry_rewritten': False,
                                 'postselection_only': True})
            omitted = []
            qr = segment/'vertical_QR_audit.json'
            if qr.exists():
                proof = E.read_json(qr)
                excluded = E.read_json(segment/'decisions'/'QR_source_exclusions_before_V_probe.json')
                omitted = excluded['exclusions']
                if {r['request_id'] for r in omitted} & traces.keys():
                    raise ValueError('QR omitted logical observation was actually opened')
                if {r['request_id'] for r in omitted} != set(proof['omitted_logical_request_ids']):
                    raise ValueError('QR omitted lineage differs from actual execution')
            result = {'protocol': PROTOCOL, 'cohort': cohort, 'tag': segment.name,
                      'actual_execution_report': ref(report_path), 'physical_request_schedule': ref(out/'request_schedule.json'),
                      'observations': rows, 'not_requested_source_graphic_observations': omitted,
                      'original_A_raw_reads': 0, 'new_API_calls': 0}
            target = segment/'materialized_observations.json'
            E.write_json(target, result)
            summary.append({'cohort': cohort, 'tag': segment.name, 'observations': len(rows),
                            'QR_not_requested': len(omitted), 'materialized_observations': ref(target)})
    result = {'protocol': PROTOCOL, 'segments': summary,
              'observations': sum(s['observations'] for s in summary),
              'QR_not_requested': sum(s['QR_not_requested'] for s in summary), 'new_API_calls': 0}
    E.write_json(firstpass/'materialized_lineage_summary.json', result)
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--firstpass', required=True)
    args = p.parse_args()
    result = build(args.firstpass)
    print({k: v for k, v in result.items() if k != 'segments'})
