"""Attach root's 37 successful original-A receipts to the frozen source gate.

No routing, ownership, selection or text-order rule changes. Every actual API
payload/hash/input/canonical mapping is bound before complete materialization.
"""
from datetime import datetime,timezone
from pathlib import Path
import copy,hashlib,json
from paid_B_geometry import BASE,ROOT,read,sha,write
from raw_B_consensus_plan import key_for
OLD=BASE/'raw_B_consensus_v2'
OUT=OLD/'complete_boundary'
PAID=ROOT/'test_run/v2_cost_round7/paid_source_control'
def canonical(v):return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def verify_A(p,source_sha):
    q=p['request'];key,identity=key_for(q);rc=read(p['receipt_path']);api=read(q['api_raw_output']);mapped=read(q['canonical_raw_output'])
    assert key==p['physical_key'] and rc['identity']==identity
    assert canonical(rc['payload'])==rc['payload_sha256']
    assert api==rc['payload']
    assert [x['words'] for x in api.get('words_result',[])]==[x['words'] for x in mapped.get('words_result',[])]
    assert q['canonical_sha256']==source_sha and sha(q['image_path'])==q['input_sha256']
    return {'physical_key':key,'request_id':q['request_id'],'receipt_payload_hash_valid':True,'api_raw_exact_receipt_payload':True,
            'mapped_text_exact_API_text':True,'canonical_source_SHA_bound':True,'actual_input_SHA_bound':True,
            'receipt_sha256':sha(p['receipt_path']),'canonical_raw_sha256':sha(q['canonical_raw_output'])}
def main():
    old=read(OLD/'source_gate_pages.json');plan=read(PAID/'plan.json');requests={q['page_id']:q for q in plan['requests']}
    ledger=read(ROOT/'test_run/collection/ledger.json')['requests'];new=[];audits=[];selected={}
    for original in old:
        row=copy.deepcopy(original)
        if row['missing_paid_A_receipt']:
            q=requests[row['page_id']];key,identity=key_for(q);lp=ledger[key];rp=ROOT/'test_run/collection/responses'/f'{key}.json'
            assert lp['status']=='success' and q['canonical_sha256']==row['canonical_raster']['sha256']
            rc=read(rp);assert rc['identity']==identity and rc['payload_sha256']==lp['response_sha256']
            row['existing_paid_A']={'physical_key':key,'request_id':q['request_id'],'endpoint':'accurate','fee_fen':lp['cost_fen'],
                'input_path':q['image_path'],'input_sha256':q['input_sha256'],'canonical_sha256':q['canonical_sha256'],
                'canonical_raw_output':q['canonical_raw_output'],'canonical_raw_sha256':sha(q['canonical_raw_output']),
                'api_raw_output':q['api_raw_output'],'receipt_path':str(rp),'receipt_sha256':sha(rp),
                'actual_success_verified':True,'request_coordinate_transform':q.get('scale_to_canonical'),'request':q,
                'fee_scope':'full actual image request once; root-paid missing-original-A completion'}
            row['missing_paid_A_receipt']=False
        if row['existing_paid_A']:
            selected[row['existing_paid_A']['physical_key']]=row['existing_paid_A']
            audits.append({'page_id':row['page_id'],**verify_A(row['existing_paid_A'],row['canonical_raster']['sha256'])})
        # Every original source-only routing/region field remains byte-equivalent.
        assert {k:v for k,v in row.items() if k not in {'existing_paid_A','missing_paid_A_receipt'}}=={k:v for k,v in original.items() if k not in {'existing_paid_A','missing_paid_A_receipt'}}
        new.append(row)
    assert len(new)==167 and sum(p['requires_paid_A_page'] for p in new)==166
    assert not any(p['missing_paid_A_receipt'] for p in new)
    write(OUT/'source_gate_pages.json',new)
    oldunion=read(OLD/'actual_dependency_union.json');union={p['physical_key']:p for p in oldunion['physical_requests'] if p['endpoint']=='docparser_standard'}
    for key,p in selected.items():union[key]={k:v for k,v in p.items() if k!='request'}
    dep={'physical_requests':list(union.values()),'unique_physical_requests':len(union),
         'B_CNY':sum(v['fee_fen'] for v in union.values() if v['endpoint']=='docparser_standard')/100,
         'A_CNY':sum(v['fee_fen'] for v in union.values() if v['endpoint']=='accurate')/100,
         'actual_existing_boundary_CNY':sum(v['fee_fen'] for v in union.values())/100,
         'missing_receipt_pages':0,'complete_fallback_route_requests_executed':True,
         'whole167_accuracy_or_source_gap_completeness_established':False,'no_region_fractional_billing':True}
    write(OUT/'actual_dependency_union.json',dep)
    write(OUT/'source_plan_freeze.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'source_gate_pages_sha256':sha(OUT/'source_gate_pages.json'),
          'original_source_gate_sha256':sha(OLD/'source_gate_pages.json'),'original_routing_rules_unchanged':True,
          'original_ownership_selection_ordering_code_sha256':sha(Path(__file__).with_name('raw_B_consensus_candidate.py')),
          'root_new37_plan_ref':{'path':str(PAID/'plan.json'),'sha256':sha(PAID/'plan.json')},
          'root_collection_ref':{'path':str(PAID/'collection.json'),'sha256':sha(PAID/'collection.json')},
          'verified_A_bindings':audits,'A_unique_physical_requests':len(selected),
          'dependency_union_sha256':sha(OUT/'actual_dependency_union.json'),'no_reference_or_baseline_text_reads':True,
          'new_API_calls_by_this_script':0,'code_sha256':sha(__file__)})
    print({'pages':167,'A_success_pages':len(audits),'unique_A_keys':len(selected),'cold_API_CNY':dep['actual_existing_boundary_CNY']})
if __name__=='__main__':main()
