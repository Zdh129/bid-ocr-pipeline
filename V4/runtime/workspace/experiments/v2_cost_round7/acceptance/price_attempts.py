#!/usr/bin/env python3
"""Price exact DeepSeek network attempts, never cache logical jobs or zero unknowns.
This is a frozen-tariff cost-model audit, not a provider invoice calculator.
"""
import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path

FLASH={'deepseek-flash','deepseek-v4.1-flash-1017'}
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def money(x):return str(x.quantize(Decimal('0.000000001')).normalize())
def run(path,out):
 obj=json.loads(Path(path).read_text());rows=obj if isinstance(obj,list) else obj['attempts'];seen=set();unknown=[];priced=[];subtotal=Decimal(0)
 for r in rows:
  aid=r.get('attempt_id')
  if not aid or aid in seen:raise ValueError('Unique attempt_id required for each real network attempt/retry')
  seen.add(aid);errors=[];fee=None;usage=r.get('usage',{});model=r.get('model');kind=r.get('kind')
  if r.get('raw_response_ref'):
   ref=r['raw_response_ref'];p=Path(ref['path'])
   if not p.is_file() or digest(p)!=ref.get('sha256'):errors.append('raw_response_hash_mismatch')
  if kind=='deepseek_ocr':
   n=r.get('physical_pages')
   if not isinstance(n,int) or n<=0:errors.append('physical_page_count_missing_or_invalid')
   elif r.get('purpose') not in ('text_recognition','rich_layout_recognition'):errors.append('unsupported_OCR_purpose')
   else:fee=Decimal(n)*Decimal('0.0015')
  elif kind=='deepseek_chat':
   if not isinstance(model,str) or model.lower() not in FLASH:errors.append('returned_model_not_frozen_Flash_tariff')
   it=usage.get('prompt_tokens');ot=usage.get('completion_tokens');rt=(usage.get('completion_tokens_details') or {}).get('reasoning_tokens',usage.get('reasoning_tokens'))
   if not isinstance(it,int) or it<0 or not isinstance(ot,int) or ot<0:errors.append('missing_or_invalid_prompt_completion_usage')
   if rt is not None and (not isinstance(rt,int) or rt<0):errors.append('invalid_reasoning_usage')
   if rt and r.get('completion_includes_reasoning') is not True:errors.append('reasoning_inclusion_unknown')
   if rt is not None and isinstance(ot,int) and r.get('completion_includes_reasoning') is True and rt>ot:errors.append('reasoning_exceeds_completion_tokens')
   hit=usage.get('prompt_cache_hit_tokens');miss=usage.get('prompt_cache_miss_tokens')
   if hit is not None and miss is not None and isinstance(it,int) and hit+miss!=it:errors.append('cache_hit_plus_miss_not_prompt_total')
   total=usage.get('total_tokens')
   if total is not None and isinstance(it,int) and isinstance(ot,int) and total!=it+ot:errors.append('usage_total_not_prompt_plus_completion')
   if not errors:fee=(Decimal(it)*Decimal(2)+Decimal(ot)*Decimal(8))/Decimal(1000000)
  else:errors.append('unsupported_attempt_kind')
  if r.get('status') not in ('success','failed','unknown','error'):errors.append('attempt_outcome_not_recorded')
  if r.get('status')!='success' and fee is None:errors.append('failed_or_unknown_attempt_not_proven_free')
  if errors:unknown.append({'attempt_id':aid,'reasons':errors})
  elif fee is not None:subtotal+=fee
  priced.append({'attempt_id':aid,'model':model,'kind':kind,'status':r.get('status'),'retry_of':r.get('retry_of'),'usage':usage,'physical_pages':r.get('physical_pages'),'cold_CNY':money(fee) if fee is not None and not errors else None,'cache_discount_applied':False,'free_quota_applied':False,'low_peak_discount_applied':False,'reasoning_double_counted':False})
 value={'schema':'r7-DeepSeek-attempt-pricing:1.0','input':{'path':str(Path(path).resolve()),'sha256':digest(path)},'attempts':priced,'attempt_count':len(rows),'known_cold_subtotal_CNY':money(subtotal),'cold_total_CNY':money(subtotal) if not unknown else None,'unaccounted_attempts':unknown,'status':'complete_frozen_cold_model' if not unknown else 'incomplete_unknown_fees','pricing':{'Flash_input_cache_miss_CNY_per_M':'2','Flash_output_including_reasoning_CNY_per_M':'8','OCR_CNY_per_physical_page':'0.0015','frozen_models':sorted(FLASH)},'source_urls':['https://api-docs.deepseek.com/zh-cn/quick_start/pricing/','https://api-docs.deepseek.com/zh-cn/guides/ocr'],'provider_invoice_verified':False,'local_compute_CNY':None,'new_API_calls':0}
 p=Path(out);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x') as f:json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n')
 print(json.dumps({k:value[k] for k in ('status','attempt_count','cold_total_CNY','unaccounted_attempts')}));return value
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--attempts',required=True);p.add_argument('--out',required=True);a=p.parse_args();run(a.attempts,a.out)
