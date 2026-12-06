"""Materialize a frozen P2 plan using only successful existing montage receipts."""
from __future__ import annotations
import argparse
import copy
import math
from pathlib import Path
from ocr_suite.core import engine as E
from ocr_suite.core.request_cache import LedgerReceiptCache
from . import router as R


def materialize(report_path, state_dir, source_root, output):
    E.install_offline_guard();E.prepare_modules(source_root)
    import opt2_scheme_a_call as A
    from baidu_ocr.postprocess import reread
    report_path=Path(report_path).resolve();plan=E.read_json(report_path)
    root=report_path.parent;out=Path(output).resolve();out.mkdir(parents=True,exist_ok=True)
    if (out/'execution_contract.json').exists():raise ValueError('Materialized P2 output exists')
    cache=LedgerReceiptCache(state_dir);segments=[];audits=[]
    for item in plan['reports']:
        tag=item['tag'];pending=E.read_json(root/tag/'execution_segment_before_reread_collection.json')
        units=[];opened=[]
        requests=[r for r in plan['new_reread_requests'] if r['segment']==tag]
        for request in requests:
            # Missing/unresolved calls raise, even if the same page had some
            # older montage response. No aggregate is borrowed.
            payload=cache.get_request(request,verify_input=True)
            canonical=R.mapped_response(payload,request)
            mapped=A.map_back(canonical.get('words_result') or [],request['metas'],request['scale'])
            for u,meta in zip(request['units'],request['metas']):
                x0,y0,x1,y1=meta['src']
                mine=[w for w in mapped if x0-2<=w['location']['left']+w['location']['width']/2<=x1+2 and y0-2<=w['location']['top']+w['location']['height']/2<=y1+2]
                mine.sort(key=lambda w:(w['location']['top'],w['location']['left']))
                probabilities=[(w.get('probability') or {}).get('average') for w in mine if (w.get('probability') or {}).get('average') is not None]
                units.append({**u,'r_text':''.join(w.get('words') or '' for w in mine),'pr':sum(probabilities)/len(probabilities) if probabilities else None,'n_words':len(mine)})
            opened.append({'request_id':request['request_id'],'input_sha256':request['input_sha256'],'source_kind':'actual_newly_planned_montage_success_receipt'})
        work=out/tag;work.mkdir(parents=True,exist_ok=True)
        filtered={'thresholds':{'AVG_T':reread.AVG_T,'MIN_T':reread.MIN_T,'SIM_T':reread.SIM_T},'units':units,
                  '_frozen_P2_plan':str(report_path),'_opened_montage_receipts':opened}
        rr=work/'reread_results.json';E.write_json(rr,filtered)
        fusion=[]
        for u in units:
            if not (u.get('r_text') or '').strip():continue
            if not isinstance(u.get('pr'),(float,int)) or not math.isfinite(u['pr']):
                raise ValueError('Nonempty new montage unit lacks finite reported confidence')
            fusion.append(copy.deepcopy(u))
        fp=work/'reread_fusion.json';E.write_json(fp,{**filtered,'units':fusion,'_source_sha256':E.sha(rr)})
        staged={**pending,'reread_results':str(rr),'fusion_reread_results':str(fp),'supplemental_complete':True}
        errors=E.validate_segment(staged)
        if errors:raise ValueError(str(errors))
        segments.append(staged);E.write_json(work/'execution_segment.json',staged)
        audits.append({'tag':tag,'opened_montage_requests':opened,'units':len(units),'fusion_units':len(fusion),'old_aggregate_used':False,'old_montage_metadata_used':False})
    contract={'schema':1,'segments':segments,'derived_from_frozen_P2_plan':str(report_path),'plan_sha256':E.sha(report_path),'mode':plan['mode'],
              'all_new_montage_receipts_success_verified':True,'new_API_calls':0,'recognition_executed':False,'audit':audits}
    E.write_json(out/'execution_contract.json',contract)
    return contract


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--report',required=True);p.add_argument('--state-dir',required=True);p.add_argument('--source-root',required=True);p.add_argument('--out',required=True)
    a=p.parse_args();result=materialize(a.report,a.state_dir,a.source_root,a.out);print({'segments':len(result['segments']),'new_API_calls':0,'recognition_executed':False})
