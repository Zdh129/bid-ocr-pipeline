"""Independent standard-library verification of dynamic D333 actual requests."""
from collections import Counter
from datetime import datetime,timezone
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
RUN=ROOT/'test_run/v2_cost_round7/rapid_hybrid/runtime_v1'
OUT=ROOT/'test_run/v2_cost_round7/apple_vision/portable_D_validation'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text())
def canonical(v):return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def main():
    path=RUN/'actual_physical_request_manifest.json';doc=read(path);requests=doc['requests'];ledger=read(ROOT/'test_run/collection/ledger.json')['requests']
    assert len(requests)==len({r['physical_key'] for r in requests})==doc['unique_physical_requests']==333
    assert sum(r['fee_fen'] for r in requests)==1985 and doc['cold_API_CNY']==19.85
    endpoint=Counter();fees=Counter()
    for r in requests:
        key=r['physical_key'];identity={'input_sha256':r['input_sha256'],'endpoint':r['endpoint'],'params':{k:str(v) for k,v in r['params'].items()}}
        assert canonical(identity)==key
        for field in ['input_ref','receipt_ref']:
            assert sha(r[field]['path'])==r[field]['sha256'],(key,field)
        assert sha(r['input_ref']['path'])==r['input_sha256']
        receipt=read(r['receipt_ref']['path']);assert receipt['identity']==identity
        assert canonical(receipt['payload'])==receipt['payload_sha256']==ledger[key]['response_sha256']
        assert ledger[key]['status']=='success' and ledger[key]['cost_fen']==r['fee_fen']
        endpoint[r['endpoint']]+=1;fees[r['endpoint']]+=r['fee_fen']
    excluded=[];plan=read(ROOT/'test_run/request_plan.json')['requests']
    for pid in ['F12_P001','F25_P001']:
        q=next(q for q in plan if q.get('page_id')==pid and q.get('kind')=='scheme_a_main' and '_p2_scheme_a_' in q['request_id'])
        identity={'input_sha256':q['input_sha256'],'endpoint':q['endpoint'],'params':{k:str(v) for k,v in q['params'].items()}}
        key=canonical(identity);assert key not in {r['physical_key'] for r in requests};excluded.append({'page_id':pid,'request_id':q['request_id'],'physical_key':key})
    result={'status':'passed_independent_actual_request_identity_input_receipt_payload_ledger_union',
            'checked_utc':datetime.now(timezone.utc).isoformat(),'manifest_ref':{'path':str(path),'sha256':sha(path)},
            'unique_physical_requests':333,'cold_modeled_API_CNY':19.85,'endpoint_request_counts':dict(endpoint),
            'endpoint_fees_fen':dict(fees),'two_unconsumed_P2_main_keys_excluded':excluded,
            'actual_fee_is_not_research_spending_total':True,'model_API_fee_not_final_vendor_bill':True,
            'input_and_receipt_hashes_verified':True,'receipt_payloads_rehashed':True,'ledger_success_costs_verified':True,
            'new_API_calls':0,'code_sha256':sha(__file__)}
    OUT.mkdir(parents=True,exist_ok=True)
    with (OUT/'physical_dependency_union_independent.json').open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2)
    print({k:result[k] for k in ['status','unique_physical_requests','cold_modeled_API_CNY','endpoint_request_counts']})
if __name__=='__main__':main()
