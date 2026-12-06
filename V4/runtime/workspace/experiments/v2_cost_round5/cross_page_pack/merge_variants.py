"""Select successful orientation-variant observations, retain all attempted fees."""
from __future__ import annotations
import copy
from pathlib import Path
from .plan import DEFAULT_OUT,read,write,digest


def merge(primary=DEFAULT_OUT/'derived_moat_v2/response_index.json',alternate=DEFAULT_OUT/'orientation_off/derived/response_index.json',out=DEFAULT_OUT/'derived_orientation_cascade/response_index.json'):
    first,second=read(primary),read(alternate)
    plan=read(DEFAULT_OUT/'orientation_off/request_plan.json')
    previous={r['request_id']:r['original_packed_probe_id'] for r in plan['requests']}
    result=copy.deepcopy(first)
    for key,record in second['responses'].items():
        accepted=record['packed_request_id']
        result['responses'][key]={**record,'attempted_packed_request_ids':[previous[accepted],accepted],
                                  'parameter_variant_admission':'Only geometry-valid actual variant receipt, not quality/oracle selection'}
    unresolved={r['request_id']:r for r in first['blocked']}
    accepted_ids={r['packed_request_id'] for r in second['responses'].values()}
    for rid in accepted_ids:unresolved.pop(previous[rid],None)
    for row in second['blocked']:
        row={**row,'original_packed_probe_id':previous[row['request_id']]};unresolved[row['request_id']]=row
    result.update(blocked=list(unresolved.values()),pending=second['pending'],
                  original_blocked_preserved_in=str(primary),variant_blocked_preserved_in=str(alternate),
                  cascade_sources_sha256={str(primary):digest(primary),str(alternate):digest(alternate)},
                  opened_new_receipt_ids=first['opened_new_receipt_ids']+second['opened_new_receipt_ids'],
                  derived_old_alias_count=len(result['responses']),
                  fixed_selected_input_receipts_complete=not unresolved and not second['pending'],
                  real_probe_requests_always_payable=True)
    # Blocked new variants still cost money even when reverting to single-source
    # calls. A later runner must include these explicit attempts.
    result['extra_attempts_for_fallback']={}
    for row in second['blocked']:
        rid=row['request_id']
        for placement in read(DEFAULT_OUT/'orientation_off/mapping.json')['placements']:
            if placement['packed_request_id']!=rid:continue
            for alias in placement['source']['aliases']:
                key=alias['cohort']+'/'+alias['request']['request_id']
                result['extra_attempts_for_fallback'][key]=[previous[rid],rid]
    write(out,result)
    return {'responses':len(result['responses']),'blocked':len(result['blocked']),'out':str(out)}


if __name__=='__main__':print(merge())
