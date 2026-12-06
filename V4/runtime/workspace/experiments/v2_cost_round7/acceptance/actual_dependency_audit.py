#!/usr/bin/env python3
"""Independently price/hash-verify actual existing/new Baidu physical unions.
No per-region prorating. Missing required receipts remain incomplete.
"""
import argparse,hashlib,json
from decimal import Decimal
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];OUT=ROOT/'test_run/v2_cost_round7/acceptance'
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def canonical(v):return hashlib.sha256(json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def run(path,out,expect=None):
 obj=read(path);rows=obj.get('physical_requests',obj.get('requests'));ledger=read(ROOT/'test_run/collection/ledger.json')['requests'];baseline=read(OUT/'physical_requests.json');records={};pins={};issues=[]
 for r in rows:
  k=r['physical_key']
  if k in records:raise ValueError('Duplicate physical key')
  entry=ledger[k]
  if entry['status']!='success':raise ValueError('No actual successful receipt:'+k)
  rp=Path(r.get('receipt_path',(r.get('receipt_ref') or {}).get('path')));receipt=read(rp);ident=receipt['identity'];payloadhash=canonical(receipt['payload'])
  if ident['input_sha256']!=r['input_sha256'] or ident['endpoint']!=r['endpoint'] or payloadhash!=entry['response_sha256'] or payloadhash!=receipt['payload_sha256']:raise ValueError('Actual receipt payload or identity mismatch:'+k)
  if canonical(ident)!=k:raise ValueError('Physical identity key mismatch:'+k)
  pins[str(rp.resolve())]=sha(rp);endpoint=r['endpoint'];units=entry['units'];expected=units*({'docparser_standard':5,'docparser_unlimited':2,'accurate':4,'general':1}[endpoint])
  if expected!=r['fee_fen'] or expected!=entry['cost_fen']:raise ValueError('Fee/physical units mismatch:'+k)
  ip=r.get('input_path',(r.get('input_ref') or {}).get('path')) or baseline.get(k,{}).get('input_path')
  if not ip or sha(ip)!=r['input_sha256']:raise ValueError('Actual submitted input bytes mismatch:'+k)
  pins[str(Path(ip).resolve())]=r['input_sha256']
  if r.get('canonical_raw_output'):
   if sha(r['canonical_raw_output'])!=r['canonical_raw_sha256']:raise ValueError('Mapped raw output hash changed:'+k)
   pins[r['canonical_raw_output']]=r['canonical_raw_sha256']
  if r.get('receipt_sha256') and sha(rp)!=r['receipt_sha256']:raise ValueError('Receipt file SHA mismatch:'+k)
  records[k]={'endpoint':endpoint,'request_id':r['request_id'],'fee_fen':expected,'billable_units':units,'input_ref':{'path':str(Path(ip).resolve()),'sha256':r['input_sha256']},'receipt_ref':{'path':str(rp.resolve()),'sha256':sha(rp)},'payload_sha256':payloadhash}
 fee=sum(r['fee_fen'] for r in records.values());amount=Decimal(fee)/100
 if expect is not None and amount!=Decimal(expect):raise ValueError('Actual physical union amount differs from expected')
 missing=obj.get('missing_receipt_pages',0);missing=len(missing) if isinstance(missing,list) else missing
 result={'schema':'r7-actual-physical-union-independent:1.0','status':'actual_physical_union_verified' if not missing else 'actual_partial_union_verified_missing_receipts','input':{'path':str(Path(path).resolve()),'sha256':sha(path)},'physical_request_union':sorted(records),'unique_physical_requests':len(records),'actual_known_API_CNY':str(amount),'total_full_cold_API_CNY':str(amount) if not missing else None,'missing_required_receipt_pages':missing,'endpoint_counts':{e:sum(r['endpoint']==e for r in records.values()) for e in sorted({r['endpoint'] for r in records.values()})},'source_quality_and_full_output_established':False,'actual_receipts_inputs_payloads_and_units_verified':True,'per_region_prorating':False,'free_quota_or_warm_cache_discount':False,'provider_invoice_verified':False,'local_compute_CNY':None,'new_API_calls_by_auditor':0,'verified_records':records,'artifact_sha256':pins}
 with Path(out).open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2);f.write('\n')
 print(json.dumps({k:result[k] for k in ('status','unique_physical_requests','actual_known_API_CNY','total_full_cold_API_CNY','missing_required_receipt_pages','endpoint_counts')}));return result
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--manifest',required=True);p.add_argument('--out',required=True);p.add_argument('--expect-cny');a=p.parse_args();run(a.manifest,a.out,a.expect_cny)
