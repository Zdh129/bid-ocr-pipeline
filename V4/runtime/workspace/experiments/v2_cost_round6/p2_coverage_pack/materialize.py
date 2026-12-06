"""Only new successful P2-coverage pack receipts may yield derived observations."""
from __future__ import annotations
import argparse
from pathlib import Path

from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache,MissingReceipt,UnresolvedRequest
from ocr_suite.rules.retry import _canonical_response
from experiments.v2_cost_round5.cross_page_pack.moat_v2 import split_payload,verify_white_moats,MappingAmbiguity
from .prepare import OUT


def split_P2_payload(payload,placements):
    if payload.get('direction') not in (None,-1,0):raise MappingAmbiguity('Unexpected nonzero direction under direction=false')
    return split_payload(payload,placements,detect_direction='false')


def materialize(plan_path,out,*,state_dir,allow_pending=False):
    path=Path(plan_path).resolve();base=path.parent;out=Path(out).resolve()
    if not out.is_relative_to(OUT.resolve()):raise ValueError('Write R6 P2 pack derivatives only in its own directory')
    plan=E.read_json(path);mapping=E.read_json(base/'mapping.json');report=E.read_json(base/'planning_report.json')
    if E.sha(path)!=report['request_plan_sha256'] or E.sha(base/'mapping.json')!=report['mapping_sha256']:
        raise ValueError('Frozen P2 pack plan/mapping changed')
    if E.sha(plan['protocol_path'])!=plan['protocol_sha256'] or mapping['protocol_sha256']!=plan['protocol_sha256']:
        raise ValueError('Frozen P2-only policy changed')
    for filename,sha in plan['source_files_pinned'].items():
        if E.sha(filename)!=sha:raise ValueError('Source selector input changed')
    byid={}
    for placement in mapping['placements']:byid.setdefault(placement['packed_request_id'],[]).append(placement)
    cache=LedgerReceiptCache(state_dir);responses={};opened=[];pending=[];blocked=[]
    for request in plan['requests']:
        placements=byid[request['request_id']];verify_white_moats(request,placements)
        try:payload=cache.get_request(request,verify_input=True)
        except (MissingReceipt,UnresolvedRequest) as exc:
            pending.append({'request_id':request['request_id'],'status':type(exc).__name__});continue
        opened.append(request['request_id'])
        try:
            split=split_P2_payload(payload,placements)
        except MappingAmbiguity as exc:
            blocked.append({'request_id':request['request_id'],'reason':str(exc),'source_keys':[p['source_key'] for p in placements]});continue
        for placement in placements:
            source=placement['source'];raw=split[placement['source_key']]
            for alias in source['aliases']:
                old=alias['request'];meta=alias['source']
                if old['kind']!='coverage_retry' or '_p2_scheme_a_' not in old['request_id'] or meta['scheme_a']!='p2_scheme_a':
                    raise ValueError('Derived original alias leaked into P2-only source mapping')
                canonical=_canonical_response(raw,old)
                lineage={'provider':'Baidu_accurate_R6_P2_coverage_pack','actual_request_id':request['request_id'],
                         'actual_request_key_sha256':G.identity(request)[0],'source_tile_key':placement['source_key'],
                         'old_same_input_request_key_for_paid_fallback':alias['old_same_input_request_key'],
                         'source_to_mosaic':placement['source_to_mosaic'],'logical_source_role':'actual_P2_coverage',
                         'old_receipt_opened_or_fabricated':False,'actual_pack_detect_direction':'false'}
                target=out/'canonical_canvas'/alias['cohort']/(old['request_id']+'.json')
                E.write_json(target,{**canonical,'_cross_page_pack':lineage})
                key=alias['cohort']+'/'+old['request_id']
                if key in responses:raise ValueError('Duplicate P2 alias')
                responses[key]={'canonical_response':str(target),'packed_request_id':request['request_id'],
                                'source_key':placement['source_key'],'source_metadata':meta,'request':old,
                                'old_mapping_unchanged':True,'old_receipt_used':False,'P2_only_no_original_vote':True}
    result={'schema':1,'responses':responses,'opened_new_receipts':opened,'pending':pending,'blocked':blocked,
            'old_coverage_or_original_A_receipts_opened':False,'P2_only_no_original_aliases':True,
            'new_API_calls':0,'quality_verified':False,'guard_U_and_R_reselection_complete':False,
            'request_plan_sha256':E.sha(path),'mapping_sha256':E.sha(base/'mapping.json')}
    E.write_json(out/'response_index.json',result)
    if (pending or blocked) and not allow_pending:raise ValueError('Missing/ambiguous new P2 pack receipts; no free fallback')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--plan',default=str(OUT/'request_plan.json'));p.add_argument('--out',default=str(OUT/'derived'))
    p.add_argument('--state-dir',default='test_run/collection');p.add_argument('--allow-pending',action='store_true')
    a=p.parse_args();result=materialize(a.plan,a.out,state_dir=a.state_dir,allow_pending=a.allow_pending)
    print({'derived_aliases':len(result['responses']),'pending':len(result['pending']),'blocked':len(result['blocked'])})
