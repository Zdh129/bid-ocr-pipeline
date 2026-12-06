#!/usr/bin/env python3
"""Actual DeepSeek plan union accounting: all success/unknown attempts, no quota/cache discount.
Add repeated --plan arguments to include original parents and format/crop fallbacks.
"""
import argparse,hashlib,json
from decimal import Decimal,ROUND_CEILING
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def canon(v):return hashlib.sha256(json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def run(plans,out):
 ledger=read(ROOT/'test_run/collection/ledger.json')['requests'];identities={};planpins={};records=[];unknown=[];known=Decimal(0);liability=0
 for path in plans:
  p=Path(path).resolve();planpins[str(p)]=sha(p)
  for req in read(p)['requests']:
   ident={'provider':'deepseek','official_host':'api.deepseek.com','endpoint':req['endpoint'],'input_sha256':req['input_sha256'],'params':req['params']};key=canon(ident)
   if sha(req['input_file'])!=req['input_sha256']:raise ValueError('Submitted input changed:'+req['request_id'])
   identities.setdefault(key,(ident,req))
 for key,(ident,req) in identities.items():
  entry=ledger.get(key)
  if not entry or entry.get('status') not in ('success','over_bound_success'):
   unknown.append({'key':key,'request_id':req['request_id'],'status':entry.get('status') if entry else 'not_started','reserved_fen':entry.get('reserved_fen') if entry else None,'actual_fee_unknown':True})
   if entry:liability+=entry.get('committed_fen',0)+entry.get('reserved_fen',0)
   continue
  rp=Path(entry.get('response_file',ROOT/'test_run/collection/responses'/(key+'.json')));receipt=read(rp)
  if sha(rp)!=entry['response_sha256'] or receipt['identity']!=ident:raise ValueError('Actual receipt hash/identity mismatch')
  response=receipt['response'];usage=response.get('usage') or {};model=response.get('model');reasoning=None
  if req['kind']=='deepseek_ocr':
   n=req['page_count']
   if response['object']!='ocr.result' or response['page_count']!=n or len(response['pages'])!=n or [p['index'] for p in response['pages']]!=list(range(n)):raise ValueError('OCR physical page count/index mismatch')
   fee=Decimal(n)*Decimal('.0015')
  elif req['kind']=='deepseek_chat':
   if not isinstance(model,str) or model.lower() not in ('deepseek-flash','deepseek-v4.1-flash-1017'):raise ValueError('Returned model has no frozen tariff')
   pt,ct=usage.get('prompt_tokens'),usage.get('completion_tokens')
   if type(pt)is not int or type(ct)is not int or min(pt,ct)<0:raise ValueError('Missing/invalid actual token usage')
   total=usage.get('total_tokens')
   if total is not None and total!=pt+ct:raise ValueError('Token total inconsistency')
   hit,miss=usage.get('prompt_cache_hit_tokens'),usage.get('prompt_cache_miss_tokens')
   if hit is not None and miss is not None and hit+miss!=pt:raise ValueError('Prompt cache split inconsistent')
   reasoning=(usage.get('completion_tokens_details')or{}).get('reasoning_tokens',usage.get('reasoning_tokens'))
   if reasoning is not None and (type(reasoning)is not int or reasoning<0 or reasoning>ct):raise ValueError('Reasoning-token inclusion inconsistent')
   fee=(Decimal(pt)*2+Decimal(ct)*8)/1_000_000
  else:raise ValueError('Unpriced request kind')
  if fee!=Decimal(receipt['modeled_peak_uncached_cost_CNY']) or fee!=Decimal(entry['actual_model_cost_CNY_decimal']):raise ValueError('Actual fee differs from raw usage/tariff')
  ceiling=int((fee*100).to_integral_value(rounding=ROUND_CEILING))
  if entry['committed_fen']!=ceiling or entry['reserved_fen']!=0:raise ValueError('Budget ceiling accounting inconsistent')
  liability+=ceiling;known+=fee;records.append({'key':key,'request_id':req['request_id'],'kind':req['kind'],'physical_PDF_pages':req.get('page_count'),'page_id':req.get('page_id'),'provider_model':model,'usage':usage,'reasoning_tokens':reasoning,'reasoning_counted_once_in_completion':True,'exact_cold_peak_uncached_CNY':str(fee),'budget_ceiling_fen':ceiling,'receipt_ref':{'path':str(rp.resolve()),'sha256':sha(rp)},'input_ref':{'path':str(Path(req['input_file']).resolve()),'sha256':req['input_sha256']}})
 value={'schema':'r7-DeepSeek-actual-batch-price-audit:1.0','status':'all_planned_physical_receipts_and_usage_verified' if not unknown else 'known_subtotal_with_unknown_or_unstarted_attempts','plan_sha256':planpins,'unique_physical_requests':len(identities),'verified_successes':len(records),'known_exact_frozen_model_CNY':str(known),'total_full_cold_API_CNY':str(known) if not unknown else None,'budget_ceiling_liability_fen':liability,'unknown_attempts':unknown,'verified_records':records,'pricing_basis':'Frozen peak all actual prompt tokens at cache-miss2/M plus all completion including reasoning8/M. OCRphysicalpage.0015; no cache/free quota/prepaid/offpeak discount.','scope_warning':'Plan union only. Include all original parents/probes/fallback plans explicitly. Failure/unknown billing is not inferred free; research failures outside these adopted frozen plans remain in shared ledger.','local_compute_CNY':None,'provider_invoice_verified':False,'new_API_calls_by_auditor':0}
 with Path(out).open('x') as f:json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n')
 print(json.dumps({k:value[k] for k in ('status','unique_physical_requests','verified_successes','known_exact_frozen_model_CNY','budget_ceiling_liability_fen','unknown_attempts')}));return value
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--plan',action='append',required=True);p.add_argument('--out',required=True);a=p.parse_args();run(a.plan,a.out)
