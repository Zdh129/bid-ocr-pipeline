"""Materialize a new actual-selection coverage plan without old crop receipts."""
from __future__ import annotations
import argparse
import copy
from pathlib import Path
from ocr_suite.core import u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache,MissingReceipt,UnresolvedRequest
from ocr_suite.rules.retry import _canonical_response
from .moat_v2 import split_payload,verify_white_moats,MappingAmbiguity,MOAT_PROTOCOL
from .plan import DEFAULT_OUT,read,write,digest


def materialize(plan_path,mapping_path,state_dir,out):
    out=Path(out).resolve()
    if not out.is_relative_to(DEFAULT_OUT.resolve()):raise ValueError('Write inside SUP experiment only')
    plan_path,mapping_path=Path(plan_path).resolve(),Path(mapping_path).resolve()
    plan,mapping=read(plan_path),read(mapping_path)
    byid={}
    for p in mapping['placements']:byid.setdefault(p['packed_request_id'],[]).append(p)
    for file,sha in plan.get('source_files_pinned',{}).items():
        if digest(file)!=sha:raise ValueError('Source selection input changed')
    cache=LedgerReceiptCache(state_dir);responses={};blocked=[];pending=[];opened=[]
    for req in plan['requests']:
        placements=byid[req['request_id']];verify_white_moats(req,placements)
        try:payload=cache.get_request(req,verify_input=True)
        except (MissingReceipt,UnresolvedRequest) as e:
            pending.append({'request_id':req['request_id'],'status':type(e).__name__});continue
        opened.append(req['request_id'])
        try:raws=split_payload(payload,placements,detect_direction=req['params'].get('detect_direction','false'))
        except MappingAmbiguity as e:
            blocked.append({'request_id':req['request_id'],'reason':str(e),'source_keys':[p['source_key'] for p in placements]});continue
        for placement in placements:
            source=placement['source'];raw=raws[placement['source_key']]
            if digest(source['image_path'])!=source['input_sha256']:raise ValueError('Source canvas changed')
            for alias in source['aliases']:
                original=alias['request']
                if digest(original['canonical_image_path'])!=original['canonical_sha256']:raise ValueError('Source canonical canvas changed')
                key=alias['cohort']+'/'+original['request_id']
                canonical=_canonical_response(raw,original)
                path=out/'canonical'/alias['cohort']/(original['request_id']+'.json')
                write(path,{**canonical,'_actual_coverage_pack':{'actual_request_id':req['request_id'],'new_packed_input_sha256':req['input_sha256'],
                      'new_payload_sha256':G.json_hash(payload),'source_to_mosaic':placement['source_to_mosaic'],
                      'derived_not_single_source_receipt':True,'mapping_protocol':MOAT_PROTOCOL}})
                responses[key]={'canonical_response':str(path),'source_key':placement['source_key'],
                                'packed_request_id':req['request_id'],'source_metadata':alias['source'],'request':original,
                                'old_receipt_used':False,'source_main_selection_actual':True}
    result={'responses':responses,'pending':pending,'blocked':blocked,'opened_new_receipt_ids':opened,
            'request_plan_sha256':digest(plan_path),'mapping_sha256':digest(mapping_path),
            'derived_old_alias_count':len(responses),'actual_new_selection':True,'new_API_calls':0}
    write(out/'response_index.json',result)
    return {'derived':len(responses),'pending':len(pending),'blocked':[(b['request_id'],len(b['source_keys'])) for b in blocked]}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--plan',required=True);parser.add_argument('--mapping',required=True);parser.add_argument('--state-dir',default='test_run/collection');parser.add_argument('--out',required=True)
    args=parser.parse_args();print(materialize(args.plan,args.mapping,args.state_dir,args.out))
