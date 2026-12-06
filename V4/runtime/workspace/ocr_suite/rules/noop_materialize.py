"""Receipt materialization shared by the bounded no-op adapter.

Derived from the frozen consumer-gate mapper. It reads retained receipts only;
selection has already been frozen in the supplied decision report.
"""
from __future__ import annotations
import copy,math
from pathlib import Path
from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules import retry

def materialize_decision(segment,full_requests,state_dir,output_dir,report,*,api_plan_path):
    """Read only retained real receipts; never copy old aggregate as fallback."""
    from baidu_ocr.postprocess import reread as R
    import opt2_scheme_a_call as A
    out=Path(output_dir)
    skip=set(report['existing_nonconsumer_skipped_pages'])|set(report['new_consensus_skipped_pages'])
    api_plan_path=Path(api_plan_path).resolve();api=E.read_json(api_plan_path)
    source_plan=Path(api['source_plan'])
    if not source_plan.is_absolute():source_plan=(api_plan_path.parent/source_plan).resolve()
    if E.sha(source_plan)!=api['source_plan_sha256']:raise ValueError('Source crop/mapping plan changed')
    sources={r['request_id']:r for r in E.read_json(source_plan)['requests']}
    relevant=[r for r in api['requests'] if r.get('segment')==segment['tag'] and r['kind']=='reread']
    expected={u['id']:u for u in report['pre_response_units']}
    actual={u['id']:u for r in relevant for u in sources[r['request_id']]['units']}
    if actual!=expected:raise ValueError('Prepared montage units differ from actual P2 selection; replan instead of borrowing old responses')
    supplied={r['request_id']:r for r in full_requests}
    if any(r['request_id'] not in supplied or G.identity(supplied[r['request_id']])[0]!=G.identity(r)[0] for r in relevant):
        raise ValueError('Caller request plan differs from frozen supplemental montage identity')
    cache=LedgerReceiptCache(state_dir);kept=[];opened=[]
    for req in relevant:
        if req['page'] in skip:continue
        source=sources[req['request_id']]
        if E.sha(req['canonical_image_path'])!=req['canonical_sha256']:raise ValueError('Montage canonical raster changed')
        payload=cache.get_request(req,verify_input=True)
        words=retry._canonical_response(payload,req).get('words_result') or []
        mapped=A.map_back(words,source['metas'],source['scale'])
        for unit,meta in zip(source['units'],source['metas']):
            x0,y0,x1,y1=meta['src']
            local=[w for w in mapped if x0-2<=w['location']['left']+w['location']['width']/2<=x1+2 and y0-2<=w['location']['top']+w['location']['height']/2<=y1+2]
            local.sort(key=lambda w:(w['location']['top'],w['location']['left']))
            probabilities=[(w.get('probability') or {}).get('average') for w in local if (w.get('probability') or {}).get('average') is not None]
            kept.append({**unit,'r_text':''.join(w['words'] for w in local),'pr':sum(probabilities)/len(probabilities) if probabilities else None,'n_words':len(local)})
        opened.append(req['request_id'])
    data={'thresholds':{'AVG_T':R.AVG_T,'MIN_T':R.MIN_T,'SIM_T':R.SIM_T},'units':kept,'_pre_response_consensus_gate':str(out/'decision_before_reading_reread_responses.json')}
    raw=out/'retained_reread.json';E.write_json(raw,data)
    fusion=[]
    for unit in kept:
        if not (unit.get('r_text') or '').strip():continue
        if not isinstance(unit.get('pr'),(int,float)) or not math.isfinite(unit['pr']):raise ValueError('Retained nonempty reread lacks finite confidence')
        fusion.append(copy.deepcopy(unit))
    fused=out/'retained_reread_fusion.json';E.write_json(fused,{**data,'units':fusion,'_source_sha256':E.sha(raw)})
    newly_dropped=[r for r in relevant if r['page'] in report['new_consensus_skipped_pages']]
    report.update({'drop_reread_ids':[r['request_id'] for r in newly_dropped],
                   'all_dropped_reread_ids':[r['request_id'] for r in relevant if r['page'] in skip],
                   'retained_reread_ids':opened,'dropped_target_receipts_opened':False,'old_aggregate_opened':False,
                   'new_logical_price_saving_fen':sum(G.price_fen(r) for r in newly_dropped),
                   'global_exact_identity_saving_requires_combined_schedule_recompute':True})
    E.write_json(out/'stage_report.json',report)
    return {**segment,'reread_results':str(raw),'fusion_reread_results':str(fused)},report
