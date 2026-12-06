"""Delay V source-ink fallback until the current actual winner can be consumed."""
from pathlib import Path
import cv2

from ocr_suite.core import engine as E, u_gate as G
from ocr_suite.rules import retry
from .vertical_ink import character_ink_decision, PROTOCOL as INK

PROTOCOL = {
    'name': 'R6_actual_vertical_winner_source_ink:1.0',
    'character_foreground_protocol': INK,
    'initial_observations': 'read all actual new packed V variants under unchanged paid B/P2 safety guard; charge all probes',
    'winner': 'same production rule: nonempty text with max rounded mean actual word probability, source variant insertion order for ties',
    'fallback': 'only current packed winning logical same-input V request if source character-ink guard fails',
    'after_fallback': 'recompute winner across all actual current variants; repeat until winner is a genuine individual or passes source-ink',
    'already_genuine_single': 'terminal retained real same-input observation; does not assert source completeness',
    'empty_group': 'no winner and no individual lookup',
    'no_consumer_pruning_in_v1': True,
    'never_uses': ['old individual target for selection', 'old final prediction', 'original A raw', 'page identity list'],
    'new_API_calls': 0,
    'quality_admission': False,
}


def read_value(payload):
    words = sorted(payload.get('words_result') or [], key=lambda w: (w['location']['top']//30, w['location']['left']))
    probs = [(w.get('probability') or {}).get('average', 0.) for w in words]
    return {'text': ''.join(w['words'] for w in words),
            'prob': round(sum(probs)/len(probs), 4) if probs else 0.}


def winner(items):
    return max((i for i, row in enumerate(items) if read_value(row['payload'])['text'].strip()),
               key=lambda i: read_value(items[i]['payload'])['prob'], default=None)


def materialize_vertical(sg, supp, sources, get, cache, used, trace, work):
    from baidu_ocr.postprocess import vertical_margin as V
    groups = {}
    selected = []
    declarations = []
    for req in supp:
        if req.get('segment') != sg['tag'] or req['kind'] != 'vertical':
            continue
        src = sources[req['request_id']]
        payload = get(req)
        path = Path(req['canonical_image_path'])
        if E.sha(path) != req['canonical_sha256']:
            raise ValueError('Winner ink canonical source changed')
        ink = character_ink_decision(cv2.imread(str(path)), payload)
        row = {'request': req, 'source': src, 'payload': payload, 'ink': ink}
        groups.setdefault(src['strip_id'], []).append(row)
        selected.append(req['request_id'])
    # Seal every first winner and every actual candidate before this new gate
    # opens any additional same-input individual response.
    for strip_id, items in groups.items():
        pick = winner(items)
        declarations.append({'strip_id': strip_id, 'first_winner_request_id': items[pick]['request']['request_id'] if pick is not None else None,
                             'candidates': [{'request_id': r['request']['request_id'], 'actual_value': read_value(r['payload']),
                                             'actual_provenance': r['payload']['_guarded_response_provenance'], 'source_ink': r['ink']}
                                            for r in items]})
    first = work/'decisions'/'V_all_current_candidates_before_winner_target.json'
    E.write_json(first, {'protocol': PROTOCOL, 'groups': declarations, 'old_winner_target_opened': False})
    frozen = E.sha(first)
    units = []
    decisions = []
    for strip_id, items in groups.items():
        step = 0
        while True:
            pick = winner(items)
            if pick is None:
                break
            row = items[pick]
            provenance = row['payload']['_guarded_response_provenance']
            if provenance['source_role'] == 'actual_single_same_input_API' or not row['ink']['fallback_whole_same_input_request']:
                break
            req = row['request']
            decision = {'protocol': PROTOCOL['name'], 'strip_id': strip_id, 'iteration': step,
                        'request_id': req['request_id'], 'winner_value': read_value(row['payload']),
                        'current_variants': [{'request_id': i['request']['request_id'], 'value': read_value(i['payload']),
                                              'physical_provenance': i['payload']['_guarded_response_provenance']} for i in items],
                        'source_character_ink': row['ink'], 'fallback_whole_same_input_request': True,
                        'first_candidate_declaration_sha256': frozen, 'target_opened': False}
            path = work/'decisions'/f'V_winner_{strip_id}_{step}_before_single.json'
            E.write_json(path, decision)
            digest = E.sha(path)
            raw = cache.get_request(req, verify_input=True)
            if E.sha(path) != digest or E.sha(first) != frozen:
                raise ValueError('Winner decision changed after target read')
            payload = retry._canonical_response(raw, req)
            payload['_guarded_response_provenance'] = {'actual_request_id': req['request_id'],
                'request_key_sha256': G.identity(req)[0], 'source_role': 'actual_single_same_input_API',
                'decision_sha256': digest}
            row['payload'] = payload
            used.append(req['request_id'])
            trace.append({'request_id': req['request_id'], 'source': 'current_V_winner_source_character_ink_then_genuine_single',
                          'attempted_request_ids': [provenance['actual_request_id'], req['request_id']], 'decision_sha256': digest})
            decisions.append({'strip_id': strip_id, 'request_id': req['request_id'], 'decision_sha256': digest})
            step += 1
            if step > len(items):
                raise ValueError('Winner fallback did not terminate')
        reads = {r['source']['variant']: read_value(r['payload']) for r in items}
        best = max(({'variant': key, **v} for key, v in reads.items() if v['text'].strip()),
                   key=lambda v: v['prob'], default=None)
        units.append({**items[0]['source']['unit'], 'reads': reads, 'best': best})
    path = work/'vertical_results.json'
    E.write_json(path, {'GAP': V.GAP, 'PROB_T': V.PROB_T, 'units': units,
                       '_observation_role': 'actual_new_packed_variants_plus_source_ink_guarded_individual_winners'})
    E.write_json(work/'vertical_winner_audit.json', {'protocol': PROTOCOL,
                 'first_candidate_declaration_sha256': frozen, 'whole_single_fallbacks': decisions,
                 'all_parent_probes_charged': True, 'reselected_after_each_fallback': True, 'new_API_calls': 0})
    return {**sg, 'vertical_results': str(path)}, selected
