"""Exclude only source-proven QR-only V units before any OCR observation."""
from pathlib import Path

from ocr_suite.core import engine as E, u_gate as G
from experiments.v2_cost_round6.guarded_pipeline.vertical_winner import materialize_vertical as winner_materialize

ROOT = Path(__file__).resolve().parents[3]
PLAN = ROOT/'test_run/v2_cost_round6/export_adapter/qr_source_gate/v1/plan.json'
INVERSE = ROOT/'test_run/v2_cost_round5/cross_page_pack/inverse_page_mapping.json'
PROTOCOL = {
    'name': 'R6_source_QR_exclusion_before_actual_V_winner:1.0',
    'gate': 'frozen source-only proof that all source-crop ink is inside one actually detected QR polygon',
    'reuse_conditions': 'current source PNG SHA, exact source strip geometry, prepared physical identity and inverse source mapping agree',
    'unknown_or_mismatch': 'fail closed, require repreparation; never infer QR from text',
    'excluded_observation_status': 'not_requested_source_graphic_no_body_consumer',
    'response_policy': 'no fabricated empty response or success',
    'remaining_units': 'actual all-pack variants plus unchanged paid B/P2 safety and iterative winner source-ink guard',
    'cost': 'all actually used parent probes and genuine selected single fallback keys, union only',
    'source_image_and_seal_structures': 'remain in paid B output and source evidence',
    'old_target_final_reference_A_for_selection': False,
    'new_API_calls': 0,
    'quality_admission': False,
}


def materialize_vertical(sg, supp, sources, get, cache, used, trace, work):
    if not any(r.get('segment') == sg['tag'] and r['kind'] == 'vertical' for r in supp):
        decision = work/'decisions'/'QR_source_exclusions_before_V_probe.json'
        E.write_json(decision, {'protocol': PROTOCOL, 'exclusions': [], 'reason': 'no_current_V_requests',
                               'old_target_or_final_answer_opened': False})
        staged, ids = winner_materialize(sg, supp, sources, get, cache, used, trace, work)
        E.write_json(work/'vertical_QR_audit.json', {'protocol': PROTOCOL, 'decision_sha256': E.sha(decision),
                     'omitted_logical_request_ids': [], 'actual_remaining_request_ids': ids,
                     'new_API_calls': 0, 'empty_API_success_fabricated': False})
        return staged, ids
    plan = E.read_json(PLAN)
    if E.sha(plan['source_manifest']['path']) != plan['source_manifest']['sha256']:
        raise ValueError('QR source manifest changed')
    if E.sha(plan['protocol']['path']) != plan['protocol']['sha256']:
        raise ValueError('QR source protocol changed')
    manifest = E.read_json(plan['source_manifest']['path'])
    source_rows = {(r['tag'], r['same_input_V_request']['request_id']): r for r in manifest['rows']}
    cohorts = {r['cohort'] for r in manifest['rows'] if r['tag'] == sg['tag']}
    if len(cohorts) != 1:
        raise ValueError('QR current cohort identity ambiguous')
    cohort = next(iter(cohorts))
    planned = {r['logical_key']: r for r in plan['decisions']}
    inv = {r['request_id']: r for r in E.read_json(INVERSE)['aliases'] if r['cohort'] == cohort and r['file_id'] == sg['tag'] and r['source_kind'] == 'vertical'}
    remaining = []
    exclusions = []
    for req in supp:
        if req.get('segment') != sg['tag'] or req['kind'] != 'vertical':
            remaining.append(req)
            continue
        key = cohort + '/' + req['request_id']
        row = planned[key]
        source = source_rows[(sg['tag'], req['request_id'])]
        proof_ref = row['decision_file']
        if E.sha(proof_ref['path']) != proof_ref['sha256']:
            raise ValueError('QR source decision changed')
        proof = E.read_json(proof_ref['path'])
        original = Path(sg['render_dir']) / f'page-{int(req["page"]):04d}.png'
        actual_source = sources[req['request_id']]
        inverse = inv[req['request_id']]
        if (str(original) != source['source_page_png'] or E.sha(original) != proof['source_png']['sha256']
            or actual_source['unit']['box_px'] != proof['V_unit_source_box_xyxy']
            or G.identity(req)[0] != proof['actual_prepared_physical_key']
            or inverse['vertical_strip_box_px'] != actual_source['unit']['box_px']
            or not inverse['vertical_canvas_reconstructed_pixels_equal']):
            raise ValueError('QR proof differs from current source and real V crop')
        if E.sha(req['canonical_image_path']) != req['canonical_sha256']:
            raise ValueError('QR excluded same-input V crop changed')
        if row['no_body_consumer_candidate']:
            if not proof['no_body_consumer_candidate'] or not proof['all_foreground_inside_detected_QR']:
                raise ValueError('QR exclusion lacks actual all-ink polygon proof')
            exclusions.append({'request_id': req['request_id'], 'strip_id': actual_source['strip_id'],
                               'observation_status': 'not_requested_source_graphic_no_body_consumer',
                               'source_proof': proof_ref, 'actual_prepared_physical_key': G.identity(req)[0],
                               'packed_probe_opened': False, 'old_single_target_opened': False})
        else:
            remaining.append(req)
    decision = work/'decisions'/'QR_source_exclusions_before_V_probe.json'
    E.write_json(decision, {'protocol': PROTOCOL, 'source_plan_sha256': E.sha(PLAN),
                          'source_inverse_pixel_mapping_sha256': E.sha(INVERSE), 'exclusions': exclusions,
                          'old_target_or_final_answer_opened': False})
    frozen = E.sha(decision)
    staged, ids = winner_materialize(sg, remaining, sources, get, cache, used, trace, work)
    if E.sha(decision) != frozen:
        raise ValueError('QR source exclusion decision changed after V observations')
    E.write_json(work/'vertical_QR_audit.json', {'protocol': PROTOCOL, 'decision_sha256': frozen,
                 'omitted_logical_request_ids': [r['request_id'] for r in exclusions],
                 'actual_remaining_request_ids': ids, 'new_API_calls': 0,
                 'empty_API_success_fabricated': False})
    return staged, ids
