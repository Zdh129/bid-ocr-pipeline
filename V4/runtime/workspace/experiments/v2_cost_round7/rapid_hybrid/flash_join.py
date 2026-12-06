"""Join deterministic provider-format fallbacks without hiding parent fees.

The parent 167 actual responses always remain dependencies. Only a complete,
strictly parsed actual fallback may replace its incomplete parent view; failed
fallbacks remain explicit and both raw responses are preserved. No API calls.
"""
from __future__ import annotations
import argparse,copy,hashlib,importlib,json,sys
from decimal import Decimal
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
BASE=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_joined_v1'
PARENT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_materialized_v2/full167_v1'
FALLBACK=ROOT/'test_run/v2_cost_round7/deepseek/flash_format_rescue_v1/plan.json'
RULES={'version':'all_parent_fees_retained_strict_Flash_format_join_v1','trigger':'parent actual non-stop finish or syntactically invalid/unsupported JSON, never reference scores',
 'replacement':'use actual fallback only if stop and complete_provider_rendered_scope; otherwise retain explicit incomplete parent view',
 'unchanged_pages':'all parent rows outside fallback selection preserved exactly','source_pixels':'all encoded image URLs and order must equal parent prepared input exactly',
 'provenance':'retain parent and fallback raw receipts/content/usage/request IDs/physical keys on every attempted replacement page',
 'cost':'entire original167 success cost plus every actual fallback attempt; successful subtotals never presented as unknown-attempt total',
 'parser':'frozen loss-preserving materializer v2, no string repair, invented bbox or probability','fields':'unknown','new_API_calls':0}
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def ref(p):return {'path':str(Path(p).resolve()),'sha256':sha(p)}
def images(request):
 assert sha(request['input_file'])==request['input_sha256'];body=read(request['input_file'])
 return [x['image_url']['url'] for m in body['messages'] if isinstance(m.get('content'),list) for x in m['content'] if x['type']=='image_url']
def freeze(parent,fallback):
 target=BASE/'protocol_before_join.json'
 if target.exists():raise ValueError('Join protocol already frozen')
 report=read(Path(parent)/'materialization_report.json');parentplan=report['plan']['path'];original={r['page_id']:r for r in read(parentplan)['requests']};extra=read(fallback)['requests']
 trigger=set(report['incomplete_provider_page_ids'])
 if any(r['page_id'] not in trigger for r in extra):raise ValueError('Fallback includes a parent without source-format failure')
 if len({r['page_id'] for r in extra})!=len(extra):raise ValueError('More than one new fallback per page requires explicit ordered attempt adapter')
 for r in extra:
  old=original[r['page_id']];assert r['source_image_sha256']==old['source_image_sha256'] and r['source_file_sha256']==old['source_file_sha256'];assert images(r)==images(old)
 V=importlib.import_module('experiments.v2_cost_round7.rapid_hybrid.flash_materialize_v2')
 write(target,{'rules':RULES,'code_sha256':sha(__file__),'parser_code_ref':ref(V.__file__),'parent_candidate':ref(Path(parent)/'candidate.jsonl'),
  'parent_report':ref(Path(parent)/'materialization_report.json'),'parent_plan':ref(parentplan),'fallback_plan':ref(fallback),'fallback_page_ids':[r['page_id'] for r in extra],
  'source_image_inputs_identical':True,'quality_or_gold_reads':False,'new_API_calls':0})
 print(json.dumps({'frozen':str(target),'fallback_pages':len(extra)}))
def join(parent,fallback,out,strict):
 protocol=read(BASE/'protocol_before_join.json');assert protocol['rules']==RULES and protocol['code_sha256']==sha(__file__)
 for key in ['parser_code_ref','parent_candidate','parent_report','parent_plan','fallback_plan']:
  r=protocol[key];assert sha(r['path'])==r['sha256'],key
 out=Path(out).resolve()
 if out.exists():raise ValueError('Fresh immutable joined output required')
 out.mkdir(parents=True);V=importlib.import_module('experiments.v2_cost_round7.rapid_hybrid.flash_materialize_v2');V.BASE=out/'fallback_parser_protocol';V.freeze(fallback);V.materialize(fallback,out/'fallback_observations',False)
 parent_rows=[json.loads(s) for s in (Path(parent)/'candidate.jsonl').read_text().splitlines() if s];extras={r['page_id']:r for r in [json.loads(s) for s in (out/'fallback_observations/candidate.jsonl').read_text().splitlines() if s]};rows=[];replaced=[];failed=[];attempts=[]
 for old in parent_rows:
  pid=old['page_id'];new=extras.get(pid)
  if new is None:rows.append(old);continue
  success=new.get('complete_provider_rendered_scope',False);row=copy.deepcopy(new if success else old)
  if success:replaced.append(pid)
  else:failed.append(pid)
  refs=[];seen=set()
  for r in old['source_refs']+new['source_refs']:
   key=json.dumps(r,sort_keys=True,ensure_ascii=False)
   if key not in seen:refs.append(r);seen.add(key)
  row['source_refs']=refs;row['api_request_ids']=list(dict.fromkeys(old['api_request_ids']+new['api_request_ids']));row['route']='Flash_parent167_plus_actual_format_fallback_both_fees_retained'
  row['provider_attempts']=[{'role':'parent','request_ids':old['api_request_ids'],'model':old.get('provider_model'),'usage':old.get('provider_usage'),'cold_CNY':old.get('cold_peak_uncached_CNY'),
    'complete_provider_rendered_scope':old.get('complete_provider_rendered_scope',False)},
   {'role':'format_fallback','request_ids':new['api_request_ids'],'model':new.get('provider_model'),'usage':new.get('provider_usage'),'cold_CNY':new.get('cold_peak_uncached_CNY'),
    'complete_provider_rendered_scope':new.get('complete_provider_rendered_scope',False)}]
  row['warnings']=list(old.get('warnings',[]))+list(new.get('warnings',[]))+['Both parent and fallback API costs/receipts retained; no per-selected-page discount.']
  attempts.append({'page_id':pid,'parent_request_ids':old['api_request_ids'],'fallback_request_ids':new['api_request_ids'],'replaced_parent_view':success});rows.append(row)
 assert len(rows)==167 and {r['page_id'] for r in rows}=={r['page_id'] for r in parent_rows}
 for before,after in zip(parent_rows,rows):
  if before['page_id'] not in extras:assert before==after
 with (out/'candidate.jsonl').open('x',encoding='utf-8') as f:
  for r in rows:f.write(json.dumps(r,ensure_ascii=False)+'\n')
 a=read(Path(parent)/'materialization_report.json');b=read(out/'fallback_observations/materialization_report.json');known=Decimal(a['known_cold_uncached_API_CNY'])+Decimal(b['known_cold_uncached_API_CNY'])
 allsuccess=not b['missing_page_ids'];complete=[r['page_id'] for r in rows if not r.get('complete_provider_rendered_scope',False)]
 report={'status':'joined_parent167_and_all_actual_format_fallbacks','parent_successful_receipts':a['success_receipts'],'fallback_successful_receipts':b['success_receipts'],
  'all_successful_receipts_count':a['success_receipts']+b['success_receipts'],'scope_pages':167,'replaced_page_ids':replaced,'fallback_failed_or_incomplete_page_ids':failed,
  'incomplete_provider_page_ids':complete,'parent_known_cold_API_CNY':a['known_cold_uncached_API_CNY'],'fallback_known_cold_API_CNY':b['known_cold_uncached_API_CNY'],
  'known_all_successful_cold_subtotal_CNY':str(known),'all_selected_fallbacks_have_success_receipts':allsuccess,'root_shared_attempt_ledger_still_authoritative':True,
  'billing_policy':'Parent167 receipts never removed; every new successful and failed/unknown attempt remains in root ledger. This is successful-receipt subtotal, not invoice confirmation.',
  'attempts':attempts,'candidate_ref':ref(out/'candidate.jsonl'),'unchanged159_parent_rows_exact':all(before==after for before,after in zip(parent_rows,rows) if before['page_id'] not in extras),
  'string_repairs':0,'invented_bboxes':0,'fields':'unknown','human_gold_pages':0,'new_API_calls':0}
 write(out/'join_report.json',report);print(json.dumps({k:report[k] for k in ['all_successful_receipts_count','scope_pages','replaced_page_ids','incomplete_provider_page_ids','known_all_successful_cold_subtotal_CNY']},ensure_ascii=False))
 if strict and complete:raise ValueError('Strict joined scope incomplete; all167 rows/raw parent+fallback evidence and costs retained in output')
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','join']);p.add_argument('--parent',default=str(PARENT));p.add_argument('--fallback-plan',default=str(FALLBACK));p.add_argument('--out');p.add_argument('--require-complete',action='store_true');a=p.parse_args()
 if a.action=='freeze':freeze(a.parent,a.fallback_plan)
 else:
  if not a.out:p.error('--out required')
  join(a.parent,a.fallback_plan,a.out,a.require_complete)
