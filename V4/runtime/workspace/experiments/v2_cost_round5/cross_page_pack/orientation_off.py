"""Prepare a distinct parameter-variant request for geometry-blocked packs."""
from __future__ import annotations
import copy
from pathlib import Path
from .plan import DEFAULT_OUT,read,write,digest,form_bytes


def prepare(index_path=DEFAULT_OUT/'derived_moat_v2/response_index.json'):
    original=read(DEFAULT_OUT/'request_plan.json');mapping=read(DEFAULT_OUT/'mapping.json');index=read(index_path)
    blocked={b['request_id'] for b in index['blocked']}
    out=DEFAULT_OUT/'orientation_off'
    if (out/'request_plan.json').exists():raise ValueError('Orientation-variant plan already frozen')
    protocol={'name':'packed_geometry_fallback_orientation_off:1.0','development_revision_after_new_receipt_geometry_review':True,
              'trigger':'Original pack has nonzero full-image orientation or unique-white-halo geometry assignment fails',
              'reads_references_or_final_predictions':False,'image_bytes_changed':False,'other_params_changed':False,
              'changed_param':{'detect_direction':'false'},'orientation_and_geometry_failures_remain_in_original_reports':True,
              'expense':'Original packed probe plus this new parameter identity are both payable, plus any retained individual fallback',
              'mapping':'Same source pixels/translations, full word/char/vertex unique32px white-halo ownership still required'}
    write(out/'protocol_before_receipts.json',protocol)
    requests=[];replace={}
    for req in original['requests']:
        if req['request_id'] not in blocked:continue
        new=copy.deepcopy(req);new['request_id']=req['request_id'].replace('R5_XPACK_','R5_XPACK_OFF_')
        new['params']={**req['params'],'detect_direction':'false'}
        new['api_raw_output']=str(out/'api_raw'/(new['request_id']+'.json'))
        new['original_packed_probe_id']=req['request_id']
        new['form_encoded_bytes']=form_bytes(Path(new['image_path']).read_bytes(),new['params'])
        requests.append(new);replace[req['request_id']]=new['request_id']
    plan={**original,'protocol_path':str(out/'protocol_before_receipts.json'),'protocol_sha256':digest(out/'protocol_before_receipts.json'),'requests':requests}
    new_mapping={'schema':1,'protocol_sha256':plan['protocol_sha256'],'placements':[{**copy.deepcopy(p),'packed_request_id':replace[p['packed_request_id']]} for p in mapping['placements'] if p['packed_request_id'] in blocked]}
    write(out/'request_plan.json',plan);write(out/'mapping.json',new_mapping)
    write(out/'planning_report.json',{'request_plan_sha256':digest(out/'request_plan.json'),'mapping_sha256':digest(out/'mapping.json'),
                                     'parent_plan_sha256':digest(DEFAULT_OUT/'request_plan.json'),'trigger_geometry_index_sha256':digest(index_path),
                                     'original_probe_ids':sorted(blocked),'new_requests':len(requests),'new_collection_upper_CNY':.04*len(requests),'new_API_calls':0})
    return {'plan':str(out/'request_plan.json'),'sha256':digest(out/'request_plan.json'),'new_requests':len(requests),'new_collection_upper_CNY':.04*len(requests)}


if __name__=='__main__':print(prepare())
