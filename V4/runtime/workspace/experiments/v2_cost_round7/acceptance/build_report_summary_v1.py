#!/usr/bin/env python3
"""Build a read-only, evidence-bound report summary from frozen R7 measurements.

This does not rescore, relabel, call an API, or mutate prior evidence.
"""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
AC = ROOT / 'test_run/v2_cost_round7/acceptance'


def read(path):
    return json.loads(Path(path).read_text())


def ref(path):
    p = Path(path).resolve()
    return {'path': str(p), 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}


def build(out):
    units = read(AC / 'route_scope_cost_units_v2_final.json')
    initial_ids = [r['name'] for r in units['rows']]
    assert len(initial_ids) == 16
    rows = list(units['rows'])
    extras = [
        ('Mac_RapidOCR_original167', 'rapid_A_v1/acceptance.json', '0', 0,
         ['local_only_API_cost.json'], 'Pure local OCR observation; structure/fields/seals unsupported.'),
        ('Mac_AppleVision_original167', 'vision_v1/acceptance.json', '0', 0,
         ['local_only_API_cost.json'], 'Pure local returned-order flat text; body/seal are not semantically partitioned.'),
        ('Mac_AppleVision_tiles2048_overlap128_167', 'vision_tiles2048_v1/acceptance.json', '0', 0,
         ['local_only_API_cost.json'], '657 native crops, overlap conflicts preserved. Raw local text component, no complete table/seal handoff.'),
        ('four_engine_rawB_majority_full_actual_A_B', 'vision_rawB_majority_v1/acceptance.json', '14.99', 214,
         ['Vision_rawB_consensus_A_complete_cost_audit.json'],
         'Raw B default, only11 region replacements on9 pages supported by actual A+Vision+Rapid agreement. All166 A+48 B requests remain charged. Distinct from the A+B consensus route.'),
    ]
    for name, q, cost, count, ev, note in extras:
        rows.append({'name': name, 'quality_evidence': ref(AC / q),
                     'full_parent_fallback_API_model_CNY': cost, 'physical_request_union': count,
                     'cost_scope': 'failed OCR component',
                     'complete_production_quality_output_source_cost_gates_passed': False,
                     'evidence': [ref(AC / p) for p in ev], 'notes': note})

    final_index_path = AC / 'final_acceptance_evidence_index_v1.json'
    final_index = read(final_index_path)
    parity = read(AC / 'DS_crop_fallback_v2_parent_identity_audit.json')
    parity_by_purpose = {r['route']: r for r in parity['routes']}
    output_rows = []
    for ordinal, row in enumerate(rows, 1):
        name = row['name']
        metric_inheritance = None
        extra_evidence = list(row['evidence'])
        if name in ['DeepSeek_rich_OCR_with_crop_fallback', 'DeepSeek_text_OCR_with_crop_fallback']:
            purpose = 'rich' if '_rich_' in name else 'text'
            inherited = parity_by_purpose[purpose]
            assert inherited['all167_body_section_order_seal_and_tables_exact_parent'] is True
            qpath = AC / ('DS_' + purpose + '_full_v1/acceptance.json')
            candidate_ref = inherited['candidate_ref']
            metric_inheritance = {'reason': 'Exact167 canonical content parity; every crop remains charged.',
                                  'parent_candidate': inherited['parent_ref'],
                                  'identity_evidence': ref(AC / 'DS_crop_fallback_v2_parent_identity_audit.json')}
        else:
            qpath = Path(row['quality_evidence']['path'])
            candidate_ref = read(qpath)['candidate']
        q = read(qpath)
        assert q['pages_provided'] == 167 and q['human_gold_pages'] == 0 and not q['new_blind_test']
        metrics = q['cohorts']['original']['aggregate']['body_and_tables']['candidate']
        assert metrics['pages'] == 37 and metrics['ref_chars'] == 19539
        qualified = row['complete_production_quality_output_source_cost_gates_passed']
        is_control = name == 'formal_1.2_frozen_control'
        if name == 'fresh_guarded_D_plus_fresh_rotation_rescue':
            candidate_ref = final_index['candidate']
            metric_inheritance = {'reason': 'Fresh-driver candidate has independently verified same167 final text, sections, tables, seals and source identity as the independently scored and source-reviewed formal rescue.',
                                  'identity_evidence': ref(AC / 'fresh_rescue_driver_e2e_v2_independent_audit.json'),
                                  'reviewed_admission': ref(AC / 'rotation_rescue_formal_v1_reviewed_admission.json'),
                                  'portable_read': ref(AC / 'fresh_rescue_driver_e2e_v2_portable_read_independent_v2.json'),
                                  'original_execution_page_pixel_proof': ref(AC / 'seven_external_original_execution_pixel_proof_v1.json')}
        if name == 'Flash179_dual_local_replay_v4':
            parity4 = read(AC / 'Flash_dual_local179_v4_independent_parity_and_source_audit.json')
            assert parity4['v3_v4_same_all167_text_sections_tables_seals_and_API_IDs'] is True
            candidate_ref = parity4['candidate_v4']
            metric_inheritance = {'reason': 'v4 generic same-character-class guard added; exact167 text/table/seal parity to independently scored v3. Different candidate hashes retained.',
                                  'identity_evidence': ref(AC / 'Flash_dual_local179_v4_independent_parity_and_source_audit.json')}
        reasons = []
        if q['quality_failures']:
            reasons.append('measured_per_page_scope_or_previously_present_critical_value_regression')
        if q['seal_changes']:
            reasons.append('seal_content_or_partition_changed_without_complete_admission')
        if q['structure_failures']:
            reasons.append('unsupported_or_incomplete_required_structure_table_seal_or_field_capabilities')
        if not qualified:
            reasons.append('complete_production_handoff_not_admitted')
        assert not qualified or not q['quality_failures']
        cost = Decimal(row['full_parent_fallback_API_model_CNY'])
        flat = name.startswith(('Mac_', 'DeepSeek_', 'Flash'))
        result = {
            'ordinal': ordinal, 'route_id': name,
            'row_group': 'original_frozen16' if ordinal <= 16 else 'additional_existing_control',
            'task_scope': 'complete_pipeline' if qualified else ('correction_component' if 'minimal_DeepSeek' in name else 'OCR_component'),
            'dataset': {'pages': 167, 'source_files': 48},
            'candidate': candidate_ref,
            'cost': {'currency': 'CNY', 'fixed167_full_parent_and_fallback_API_model': str(cost),
                     'linear_same_sample_per1000_API_model': str(cost * 1000 / 167),
                     'per1000_display': str((cost * 1000 / 167).quantize(Decimal('.01'))),
                     'unique_physical_requests_in_full_cold_route': row['physical_request_union'],
                     'provider_invoice_verified': False, 'local_compute_CNY': None,
                     'includes_all_actual_parent_and_fallback_receipts': True,
                     'quality_complete_replacement_can_be_claimed_from_this_fee': qualified},
            'quality_original37': metrics,
            'quality_external_dev3': q['cohorts']['external']['aggregate']['body_and_tables']['candidate'],
            'quality_prior_holdout2': q['cohorts']['holdout']['aggregate']['body_and_tables']['candidate'],
            'quality_old_all_visible19': q['cohorts']['original']['aggregate']['all_visible_text']['candidate'],
            'metric_scope': {'reference': 'Frozen complete body/table silver37 + development3 + prior holdout2; separate old all-visible19.',
                             'unpartitioned_or_generated_text_comparison_is_exploratory': flat,
                             'human_gold_pages': 0, 'new_blind_test': False,
                             'all167_true_accuracy_established': False},
            'admission': {'status': 'accepted_formal_control' if is_control else ('qualified_experimental_complete_handoff' if qualified else 'rejected_complete_replacement'),
                          'complete_quality_output_source_cost_eligible': qualified,
                          'current_production_baseline': is_control,
                          'new_candidate_promoted_to_production': False,
                          'raw_score_report_status': q['status'],
                          'measured_quality_failure_entries': len(q['quality_failures']),
                          'unique_quality_failure_pages': len({r['page_id'] for r in q['quality_failures']}),
                          'seal_change_pages': len(q['seal_changes']),
                          'unsupported_or_structure_failure_entries': len(q['structure_failures']),
                          'source_content_changed_pages': len(q['source_review_required']),
                          'reasons': reasons},
            'key_value_presence_only': {cohort: {'baseline_matched': q['cohorts'][cohort]['keyfields']['baseline']['matched'],
                                               'candidate_matched': q['cohorts'][cohort]['keyfields']['candidate']['matched'],
                                               'previously_present_values_lost': q['cohorts'][cohort]['previously_present_keyfields_lost']}
                                        for cohort in ('external', 'holdout')},
            'quality_evidence': ref(qpath), 'metric_inheritance': metric_inheritance,
            'other_evidence': extra_evidence, 'notes': row.get('notes'),
            'full_cold_end_to_end_latency_ms': None,
        }
        if name == 'Mac_GLM_OCR_4bit_native167':
            glm = read(AC / 'GLM_native167_final_strict_admission_v1.json')
            result['observed_local_stage_wall_seconds'] = glm['measured_whole_stage_wall_seconds']
            result['length_limited_pages_retained'] = glm['length_limited_pages']
            result['notes'] = row['notes'] + ' Zero seal changes with seal=null is unsupported, not retention;668 means4 missing capabilities per167 pages, not668 separate OCR errors.'
        output_rows.append(result)
    assert len(output_rows) == 20 and [r['route_id'] for r in output_rows[:16]] == initial_ids

    budget_path = AC / 'research_budget_nov30_recheck_v1.json'
    budget = read(budget_path)
    assert ref(budget['ledger_ref']['path']) == budget['ledger_ref']
    value = {
        'schema': 'ocr-cost-round7-machine-readable-report-summary:1.0',
        'generated_UTC': datetime.now(timezone.utc).isoformat(),
        'status': 'current_frozen20_route_report_ready_new_free_experiments_separate',
        'source_frozen16_route_order': initial_ids,
        'routes': output_rows,
        'decision': {'best_complete_eligible_route': units['latest_complete_eligible_route'],
                     'API_model_CNY_per167': '19.85', 'API_model_CNY_per1000_linear': str(Decimal('19.85') * 1000 / 167),
                     'baseline_API_model_CNY_per167': '19.93', 'saving_CNY_per167': '.08',
                     'target20CNY_per1000_complete_task_met': False,
                     'production_replaced': False,
                     'latency_cost_complete_Pareto_established': False,
                     'selection_policy': 'Quality first: no per-page/reference/critical field/seal/table/source/contract loss can be offset by aggregate score or lower cost. Cost comparison follows complete admission; full cold latency and local compute costs remain unknown.'},
        'research_budget': {'currency': 'CNY', 'known_success_frozen_tariff_model': '52.506066',
                            'conservative_committed_ceiling': '56.29', 'unknown_reserved_ceiling': '.03',
                            'maximum_accounted_liability': '56.32', 'authorized_cap': '60',
                            'remaining_conservative_cap': '3.68',
                            'ceil_rounding_above_known_model_is_not_actual_cash_charge': '3.783934',
                            'supplier_invoice_verified': False, 'local_compute_CNY': None,
                            'human_review_CNY': None, 'evidence': ref(budget_path)},
        'critical_limits': [
            'All cost figures are frozen-tariff models over actual request/page/token usage; supplier settlement/invoice is unknown.',
            'Research cumulative budget is distinct from the cold167-page route price. Per1000 is linear normalization of this fixed sample, not a measured1000-page run.',
            'Flash uses peak uncached2CNY/M prompt plus8/M completion including reasoning once. No cache/freequota/offpeak/prepaid discounts count as algorithmic savings.',
            'OCR is billed by submitted physical PDF pages. Whole parents/mosaics/U/fallbacks and failed/unknown research attempts are not divided by logical regions or discarded.',
            'Complete-body references cover37/3/2 reused pages; human gold0 and no new blind test. True accuracy on all167 pages is not established.',
            'Presence of a critical value does not establish its correct field/cell association or resolution of conflicting source values.',
            'Best route retains one known punctuation substitution and38 inherited legacy evidence-boundary issues; it adds no geometry issue. NeedsReview and human-unreviewed status remain.',
            'D cached replay396.662267s and fresh rescue35.489716s are separately observed phases; no live-cloud cold end-to-end time is established.',
            'The code delivery is a research snapshot, not a promise that unzipping reproduces all167 cloud calls. The output bundle includes its self-contained stdlib reader.',
        ],
        'pending_free_experiments': [
            {'route_id': 'native_MLX_PP_DocLayoutV3_feasibility', 'status': 'bounded_functional_smoke_preparing',
             'directory': str(ROOT / 'test_run/v2_cost_round7/mlx_layout_v1'),
             'scope': 'First2 pages per cohort,6 functional pages; layout tensors/classes/order only, no OCR transcript or full167 quality denominator.',
             'API_calls_by_independent_auditor': 0, 'complete_task_admitted': False},
            {'route_id': 'source_supported_single_CJK_missing_character_offline', 'status': 'protocol_preparing_or_frozen_before_candidate',
             'directory': str(ROOT / 'test_run/v2_cost_round7/rapid_hybrid/flash_dual_missing_char_v1'),
             'scope': 'New whole167 source-only local-consensus insertion experiment; not simultaneous reading-order/watermark repair. All179 parents/2.775738 retained.',
             'API_calls_by_independent_auditor': 0, 'complete_task_admitted': False},
        ],
        'unexecuted_counterfactual': ref(AC / 'stamp_ROI_mosaic_counterfactual_bounded_audit_v1.json'),
        'final_independent_evidence_index': ref(final_index_path),
        'all36_score_report_index': ref(AC / 'independent_roundup_v5_final_strict_nov30.json'),
        'cost_units_source': ref(AC / 'route_scope_cost_units_v2_final.json'),
        'build_code': ref(__file__), 'new_API_calls_by_independent_auditor': 0,
        'gold_historical_scores_and_ledger_modified': False,
    }
    with Path(out).open('x') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write('\n')
    print(json.dumps({'out': str(Path(out).resolve()), 'routes': len(output_rows),
                      'original16_mapping_preserved': True, 'best_complete167_CNY': '19.85',
                      'research_max_CNY': '56.32'}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    build(parser.parse_args().out)
