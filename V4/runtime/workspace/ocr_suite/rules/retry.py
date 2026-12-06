"""Pre-response consumer gate for V2 page-montage rereads.

No OCR result from the candidate reread/vertical files is used to select a page.
The only eliminated requests are complete page montages for which every
preselected unit is unusable by BOTH F1.reread and S6 geometry predicates.
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

from ocr_suite.core import engine as E, u_gate as U


def before_reread(sg, selected, work):
    import yaml
    import synth18_combos as C
    from baidu_ocr.postprocess import star, fill_gaps, invoice_reorder_v2, invoice_reorder_v3
    from baidu_ocr.postprocess.aux import load_aux
    from baidu_ocr.postprocess.pipeline import merged_cfg
    cfg = yaml.safe_load((Path(selected) / 'config_方案E.yaml').read_text())['方案E']['variant']
    if cfg.get('seal') or cfg.get('guard'):
        raise ValueError('Unsupported pre-reread variant: rerun consumer proof')
    doc = E.read_json(sg['orig_b_doc'])
    aux = load_aux(Path(work), doc, a_dir=Path(sg['p2_scheme_a']), u_raw_path=Path(sg['p2_u_raw']))
    pp = merged_cfg(yaml.safe_load((Path(selected) / 'config.yaml').read_text())['postprocess'])
    log = []
    C.image_fill(doc, aux, log)
    star.apply(doc, pp['star'], log)
    fill_gaps.apply(doc, pp['fill_gaps'], log, aux)
    inv = invoice_reorder_v3 if cfg.get('inv') == 'v3' else invoice_reorder_v2
    inv.apply(doc, {}, log, aux)
    return doc


def plan_segment(sg, selected, work):
    """Accept staged_sg with already verified U; target reread result not read."""
    from baidu_ocr.postprocess import reread, vertical_margin
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    original_b = E.read_json(sg['orig_b_doc'])
    units = reread.select_units(Path(sg['p2_scheme_a']), original_b)
    assert all('r_text' not in u and 'pr' not in u for u in units)
    pre = before_reread(sg, selected, work)
    strips = vertical_margin.detect(original_b, Path(sg['render_dir']))
    rows = []
    for u in units:
        cx, cy = u['center_pt']
        # Eligibility shape is unchanged by any earlier reread substitution.
        # No matching block means no result text/confidence could be consumed.
        blocks = [b for b in pre['blocks']
                  if b['page'] == u['page'] and b['type'] not in ('table', 'seal', 'image')
                  and b.get('verification_status') != 'rejected' and (b.get('text') or '').strip()
                  and b['bbox'][0] - 2 <= cx <= b['bbox'][2] + 2
                  and b['bbox'][1] - 2 <= cy <= b['bbox'][3] + 2]
        x0, y0, x1, y1 = u['box_px']
        ucx, ucy = (x0+x1)/2, (y0+y1)/2
        matches = []
        if y1-y0 >= 2.5 * (x1-x0):
            for s in strips:
                a,b,c,d = s['box_px']
                hp = max(30,c-a)
                if s['page'] == u['page'] and a-hp <= ucx <= c+hp and b-10 <= ucy <= d+10:
                    matches.append(s['box_px'])
        rows.append({'unit_id':u['id'], 'page':u['page'], 'pre_call_unit':u,
                     'F1_possible_block_ids':[b['id'] for b in blocks],
                     'S6_possible_strip_boxes':matches,
                     'may_have_consumer':bool(blocks or matches)})
    bypage = {}
    for row in rows:
        bypage.setdefault(row['page'], []).append(row)
    skip = sorted(p for p, us in bypage.items() if all(not u['may_have_consumer'] for u in us))
    report = {'tag':sg['tag'],'gate':'no_F1_body_target_and_no_S6_geometric_target_v1',
              'pre_response_unit_count':len(units), 'units':rows,
              'skipped_local_pages':skip,
              'skipped_page_ids':[sg['page_map'][str(p)] for p in skip],
              'pre_reread_document_sha256':U.json_hash(pre),
              'U_input_sha256':E.sha(sg['p2_u_raw']),
              'selection_reads_reread_response':False, 'selection_reads_vertical_response':False,
              'selection_reads_reference':False,'vertical_requests_dropped':0,'coverage_requests_dropped':0}
    E.write_json(work/'pre_response_gate.json',report)
    return report


def _canonical_response(payload, transform):
    # Exact prepare_pipeline_cache.mapped_response scaling, before original
    # opt2_scheme_a_call.map_back canvas-to-page coordinates.
    data = copy.deepcopy(payload)
    sx, sy = transform['scale_to_canonical']['x'], transform['scale_to_canonical']['y']
    def loc(l):
        return {**l,'left':round(l['left']*sx),'top':round(l['top']*sy),
                'width':round(l['width']*sx),'height':round(l['height']*sy)}
    for w in data.get('words_result') or []:
        if w.get('location'):w['location']=loc(w['location'])
        if w.get('vertexes_location'):
            w['vertexes_location']=[{'x':round(p['x']*sx),'y':round(p['y']*sy)} for p in w['vertexes_location']]
        for ch in w.get('chars') or []:
            if ch.get('location'):ch['location']=loc(ch['location'])
    return data


def apply_to_segment(sg, work_dir, selected, requests=None, *, state_dir=None,
                     source_plan=None, api_plan_path=None):
    """Freeze decision first, then materialize retained successful unit results.

    This adapter deletes no unit on a retained montage page: request inputs and
    mappings stay byte-for-byte identical. Only retained per-request receipts
    are opened; neither old reread aggregate nor skipped responses are read.
    """
    work_dir = Path(work_dir)
    report = plan_segment(sg, selected, work_dir)
    skip = set(report['skipped_local_pages'])
    from ocr_suite.core.request_cache import LedgerReceiptCache
    import opt2_scheme_a_call as A
    from baidu_ocr.postprocess import reread as R
    if api_plan_path is None or state_dir is None:
        raise ValueError('Explicit api_plan_path and state_dir are required')
    api_plan_path = Path(api_plan_path).resolve()
    api_plan = E.read_json(api_plan_path)
    source_plan = Path(source_plan or api_plan['source_plan'])
    if not source_plan.is_absolute():
        source_plan = (api_plan_path.parent / source_plan).resolve()
    if E.sha(source_plan) != api_plan['source_plan_sha256']:
        raise ValueError('Original crop/mapping plan changed')
    sources = {r['request_id']:r for r in E.read_json(source_plan)['requests']}
    requests = requests if requests is not None else api_plan['requests']
    relevant = [r for r in requests if r.get('segment')==sg['tag'] and r['kind']=='reread']
    expected = {u['unit_id']:u['pre_call_unit'] for u in report['units']}
    actual = {u['id']:u for r in relevant for u in sources[r['request_id']]['units']}
    if actual != expected:raise ValueError('Prepared crop units differ from pre-response selector')
    cache = LedgerReceiptCache(state_dir)
    kept, opened = [], []
    for req in relevant:
        if req['page'] in skip:continue
        source = sources[req['request_id']]
        if E.sha(req['canonical_image_path']) != req['canonical_sha256']:
            raise ValueError('Original montage SHA changed')
        payload = cache.get_request(req,verify_input=True)
        words = _canonical_response(payload,req).get('words_result') or []
        mapped = A.map_back(words,source['metas'],source['scale'])
        for u,m in zip(source['units'],source['metas']):
            x0,y0,x1,y1=m['src']
            mine=[w for w in mapped if x0-2<=w['location']['left']+w['location']['width']/2<=x1+2
                  and y0-2<=w['location']['top']+w['location']['height']/2<=y1+2]
            mine.sort(key=lambda w:(w['location']['top'],w['location']['left']))
            probs=[(w.get('probability') or {}).get('average') for w in mine
                   if (w.get('probability') or {}).get('average') is not None]
            kept.append({**u,'r_text':''.join(w['words'] for w in mine),
                         'pr':sum(probs)/len(probs) if probs else None,'n_words':len(mine)})
        opened.append(req['request_id'])
    filtered = {'thresholds':{'AVG_T':R.AVG_T,'MIN_T':R.MIN_T,'SIM_T':R.SIM_T},'units':kept,
                '_pre_response_consumer_gate':str(work_dir/'pre_response_gate.json')}
    rr = work_dir/'reread_retained.json'
    E.write_json(rr,filtered)
    fusion = []
    for u in kept:
        if not (u.get('r_text') or '').strip():continue
        if not isinstance(u.get('pr'),(int,float)) or not math.isfinite(u['pr']):
            raise ValueError('Nonempty reread lacks finite confidence')
        fusion.append(copy.deepcopy(u))
    fused = {**filtered,'units':fusion,'_source_sha256':E.sha(rr)}
    fp = work_dir/'reread_fusion_retained.json'
    E.write_json(fp,fused)
    ids = [r['request_id'] for r in requests or [] if r.get('segment') == sg['tag']
           and r['kind'] == 'reread' and r.get('page') in skip]
    if requests is not None and len(ids) != len(skip):
        raise ValueError('Expected one whole reread montage request per skipped page')
    report['skipped_request_ids'] = ids
    report['opened_reread_request_ids'] = opened
    report['skipped_reread_receipts_opened'] = False
    report['old_reread_aggregate_opened'] = False
    E.write_json(work_dir/'applied_gate.json',report)
    return {**sg,'reread_results':str(rr),'fusion_reread_results':str(fp)}, report
