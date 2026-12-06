"""Independently finalize the newly completed late-fallback physical schedule."""
from __future__ import annotations
import hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT));OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/runtime_v1'
from ocr_suite.core import u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def main():
 selector=read(OUT/'selector_completion.json');dp=OUT/'selector_decisions_before_fallback.json';assert sha(dp)==selector['decision_file']['sha256'];decision=read(dp)
 protocol=read(OUT/'fallback_protocol_before_receipts.json');assert protocol['selector_decision']['sha256']==sha(dp)
 expected=set(protocol['expected_physical_keys']);physical=read(ROOT/'test_run/v2_cost_round7/acceptance/physical_requests.json');known={};selected={r['physical_key'] for r in decision['paid_B_receipts']};endtimes=[]
 for cohort in ['original','external','holdout']:
  cfg=read(OUT/'fallback_configs'/f'{cohort}.json');result=read(OUT/'recognition'/cohort/'recognition_result.json');assert result['new_API_calls']==0
  assert Path(result['prediction']).resolve().is_relative_to(OUT/'recognition')
  endtimes.append((OUT/'recognition'/cohort/'recognition_result.json').stat().st_mtime)
  selected.update(read(OUT/'recognition'/cohort/'coverage/request_schedule.json')['request_key_sha256s'])
  for name in ['request_plan','supplemental_plan','u_plan','coverage_plan','vertical_plan']:
   for req in G.load_request_plan(cfg[name]):known[G.identity(req)[0]]=req
 assert selected==expected,selected^expected
 cache=LedgerReceiptCache(ROOT/'test_run/collection');actual=[]
 for key in sorted(selected):
  r=known[key];cache.get_request(r,verify_input=True);receipt=ROOT/'test_run/collection/responses'/f'{key}.json'
  actual.append({'physical_key':key,'request_id':r['request_id'],'endpoint':r['endpoint'],'params':r.get('params',{}),'kind':r['kind'],
    'input_sha256':r['input_sha256'],'input_ref':{'path':r.get('pdf_path') if r['kind']=='docparser' else r['image_path'],'sha256':r['input_sha256']},
    'receipt_ref':{'path':str(receipt),'sha256':sha(receipt)},'billable_units':r.get('page_count',1) if r['kind']=='docparser' else 1,
    'fee_fen':G.price_fen(r),'page_ids':physical[key]['page_ids']})
 write(OUT/'actual_physical_request_manifest.json',{'schema':'R7_dynamic_actual_physical_union_v1','requests':actual,'unique_physical_requests':len(actual),
   'cold_API_CNY':sum(r['fee_fen'] for r in actual)/100,'selector_decision_sha256':sha(dp),'all_actual_receipts_verified':True,'new_API_calls':0})
 reads=set();violations=[];events=0
 for p in (OUT/'fallback_access_logs').glob('*.jsonl'):
  for line in p.read_text().splitlines():
   r=json.loads(line);events+=1
   if not r['allowed']:violations.append(r)
   if '/collection/responses/' in r['path']:reads.add(Path(r['path']).stem)
 assert not violations and not reads-expected
 elapsed=max(endtimes)-(OUT/'fallback_protocol_before_receipts.json').stat().st_mtime
 write(OUT/'fallback_completion.json',{'status':'fresh_dynamic_late_fallback_completed','fallback_pages':len(decision['fallback_page_ids']),
  'actual_union_keys':len(actual),'cold_API_CNY':sum(r['fee_fen'] for r in actual)/100,
  'child_stage_elapsed_from_file_times_sec':elapsed,'access_log_events_checked':events,'new_API_calls':0,'historical_final_reads':0,
  'read_unpaid_response_keys':sorted(reads-expected),'selector_decision_unchanged':True,'actual_manifest_sha256':sha(OUT/'actual_physical_request_manifest.json'),
  'note':'Recognition child phases completed fresh. Separate finalize fixes parent-only Python import path; no recognition output or route was changed.'})
 print(json.dumps(read(OUT/'fallback_completion.json'),ensure_ascii=False))
if __name__=='__main__':main()
