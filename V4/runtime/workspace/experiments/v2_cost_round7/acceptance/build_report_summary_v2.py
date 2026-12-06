#!/usr/bin/env python3
"""Versioned21-route summary; preserve the prior summary and historical scores."""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
AC = ROOT / 'test_run/v2_cost_round7/acceptance'


def read(p):
    return json.loads(Path(p).read_text())


def ref(p):
    p = Path(p).resolve()
    return {'path': str(p), 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}


def build(out):
    previous_path = AC / 'report_summary_v1.json'
    value = read(previous_path)
    assert len(value['routes']) == 20
    snapshot = [(r['route_id'], r['cost'], r['quality_original37'], r['quality_external_dev3'],
                 r['quality_prior_holdout2']) for r in value['routes']]
    qpath = AC / 'Flash_dual_missing_char179_v1/acceptance.json'
    apath = AC / 'Flash_dual_missing_char179_v1_independent_rule_source_cost_audit.json'
    q, audit = read(qpath), read(apath)
    assert q['candidate'] == audit['candidate']
    assert audit['parent_rows_exact_after_reversing_declared_insertions_and_metadata'] is True
    assert audit['remaining_quality_failure_entries'] == 5 and audit['remaining_seal_change_pages'] == 89
    assert audit['new_API_calls'] == audit['new_local_inference'] == 0
    fee = Decimal(audit['fullcold_API_model_CNY'])
    route_id = 'Flash179_source_supported_missing_CJK_v1'
    value['routes'].append({
        'ordinal': 21, 'route_id': route_id, 'row_group': 'new_source_supported_free_fusion',
        'task_scope': 'OCR_component', 'dataset': {'pages': 167, 'source_files': 48},
        'candidate': q['candidate'],
        'cost': {'currency': 'CNY', 'fixed167_full_parent_and_fallback_API_model': str(fee),
                 'linear_same_sample_per1000_API_model': str(fee * 1000 / 167),
                 'per1000_display': str((fee * 1000 / 167).quantize(Decimal('.01'))),
                 'unique_physical_requests_in_full_cold_route': 179,
                 'provider_invoice_verified': False, 'local_compute_CNY': None,
                 'includes_all_actual_parent_and_fallback_receipts': True,
                 'quality_complete_replacement_can_be_claimed_from_this_fee': False},
        'quality_original37': q['cohorts']['original']['aggregate']['body_and_tables']['candidate'],
        'quality_external_dev3': q['cohorts']['external']['aggregate']['body_and_tables']['candidate'],
        'quality_prior_holdout2': q['cohorts']['holdout']['aggregate']['body_and_tables']['candidate'],
        'quality_old_all_visible19': q['cohorts']['original']['aggregate']['all_visible_text']['candidate'],
        'metric_scope': {'reference': 'Unchanged frozen complete body/table37 + development3 + prior holdout2; separate old all-visible19.',
                         'human_gold_pages': 0, 'new_blind_test': False,
                         'source_directed_development': True, 'all167_true_accuracy_established': False},
        'admission': {'status': 'rejected_complete_replacement',
                      'complete_quality_output_source_cost_eligible': False,
                      'current_production_baseline': False, 'new_candidate_promoted_to_production': False,
                      'raw_score_report_status': q['status'],
                      'measured_quality_failure_entries': len(q['quality_failures']),
                      'unique_quality_failure_pages': len({r['page_id'] for r in q['quality_failures']}),
                      'seal_change_pages': len(q['seal_changes']),
                      'unsupported_or_structure_failure_entries': len(q['structure_failures']),
                      'source_content_changed_pages': len(q['source_review_required']),
                      'reasons': ['five_remaining_measured_quality_scope_failures',
                                  '89_unchanged_parent_seal_differences_remain_unadmitted',
                                  '336_required_capability_or_structure_failures_and_no_formal_handoff']},
        'key_value_presence_only': {c: {'baseline_matched': q['cohorts'][c]['keyfields']['baseline']['matched'],
                                       'candidate_matched': q['cohorts'][c]['keyfields']['candidate']['matched'],
                                       'previously_present_values_lost': q['cohorts'][c]['previously_present_keyfields_lost']}
                                    for c in ('external', 'holdout')},
        'quality_evidence': ref(qpath), 'metric_inheritance': None,
        'other_evidence': [ref(apath), ref(AC / 'Flash179_scope_source_review/source_review.json'),
                           ref(AC / 'Flash179_full_route_actual_price_audit.json')],
        'notes': 'Only two source-supported次 insertions onF08_P002; reversible reconstruction verifies every original167 parent row, all seal/table/field/region/alternative payloads and179 API IDs/refs otherwise preserved. Original two local observations replayed; no new inference or API. Two failedF08 scope entries disappear, remaining five scopes and89 seal differences still reject complete admission.',
        'full_cold_end_to_end_latency_ms': None,
    })
    for row in value['routes']:
        if row['route_id'] == 'Mac_GLM_OCR_4bit_native167':
            row['observed_timing_scope'] = {
                'reported_process_counter_seconds': row['observed_local_stage_wall_seconds'],
                'clock_source': 'time.perf_counter, as recorded by the experiment',
                'civil_run_dates': ['2026-11-25', '2026-11-30'],
                'continuous_wall_clock_or_GPU_exclusive_time_established': False,
                'caveat': 'Run timestamps span dates and part of the run overlapped other local work. The3933.323second process counter must not be called65.56minutes of uninterrupted civil wall time or exclusiveGPU inference. OS/model cache was warm from smoke.'}
    assert snapshot == [(r['route_id'], r['cost'], r['quality_original37'], r['quality_external_dev3'],
                         r['quality_prior_holdout2']) for r in value['routes'][:20]]
    value['schema'] = 'ocr-cost-round7-machine-readable-report-summary:2.0'
    value['generated_UTC'] = datetime.now(timezone.utc).isoformat()
    value['status'] = 'current_frozen21_route_report_ready_layout_feasibility_separate'
    value['supersedes'] = ref(previous_path)
    value['previous20_costs_and_quality_metrics_exactly_preserved'] = True
    value['quality_metric_units'] = {'readout': 'matches/reference_chars; ratio, not full167 accuracy',
                                     'CER': '(deletions+substitutions+insertions)/reference_chars; ratio, not percentage'}
    layout = {
        'route_id': 'native_MLX_PP_DocLayoutV3_feasibility',
        'status': 'full167_layout_only_experiment_in_progress_as_reported_by_parent',
        'directory': str(ROOT / 'test_run/v2_cost_round7/mlx_layout_v1'),
        'scope': 'Pure detector layout/class/reading-order geometry, no OCR text or cell/seal transcription; not an OCR quality row.',
        'native_static_evidence': ref(AC / 'native_layout_static_feasibility_v1.json'),
        'full167_OCR_score_available': False, 'complete_task_admitted': False,
        'API_calls_by_independent_auditor': 0}
    value['pending_free_experiments'] = [layout]
    value['supplemental_free_experiments'] = [layout, {
        'route_id': route_id, 'status': 'complete_independent_score_and_rule_source_fee_audit_rejected',
        'included_as_scored_row': 21, 'evidence': ref(apath),
        'API_calls_by_independent_auditor': 0, 'new_local_inference': 0,
        'complete_task_admitted': False}]
    value['delivery_ZIP_independent_transport_read_verification'] = ref(AC / 'delivery_zip_independent_read_v1.json')
    value['additional_score_after_original36_index'] = ref(qpath)
    value['build_code'] = ref(__file__)
    value['existing_gold_history_ledger_and_v1_summary_modified'] = False
    with Path(out).open('x') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write('\n')
    print(json.dumps({'out': str(Path(out).resolve()), 'routes': len(value['routes']),
                      'new_route': route_id, 'complete_admission': 'reject',
                      'previous20_costs_metrics_unchanged': True}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    build(parser.parse_args().out)
