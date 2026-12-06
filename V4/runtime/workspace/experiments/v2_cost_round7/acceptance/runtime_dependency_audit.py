#!/usr/bin/env python3
"""Audit dynamic selector stage separation and full actual physical cost closure.
--selector-only is useful while late fallback is still running. No network/API.
"""
import argparse,ast,hashlib,importlib.util,json,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];HERE=Path(__file__).resolve().parent;OUT=ROOT/'test_run/v2_cost_round7/acceptance'
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def canonical(v):return hashlib.sha256(json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def logs(p):
 for line in Path(p).read_text().splitlines():
  if line.strip():yield json.loads(line)
def run(runtime,out,selector_only=False,candidate=None):
 spec=importlib.util.spec_from_file_location('r7_rt_accept',HERE/'accept.py');acc=importlib.util.module_from_spec(spec);spec.loader.exec_module(acc);acc.offline();acc.verify()
 r=Path(runtime).resolve();proto=read(r/'runtime_protocol_before_selector.json');dp=r/'selector_decisions_before_fallback.json';d=read(dp);done=read(r/'selector_completion.json');physical=read(OUT/'physical_requests.json');base=read(OUT/'baseline_pages.json');issues=[];pins={}
 def pin(p):pins[str(Path(p).resolve())]=sha(p)
 for p in (r/'runtime_protocol_before_selector.json',dp,r/'selector_completion.json',r/'selector_access_log.jsonl'):pin(p)
 if sha(dp)!=done['decision_file']['sha256']:issues.append('selector_decision_changed')
 code_literals=[]
 for p,digest in proto['code_sha256'].items():
  if sha(p)!=digest:issues.append('selector_code_changed:'+p)
  pin(p)
  for n in ast.walk(ast.parse(Path(p).read_text())):
   if isinstance(n,ast.Constant) and isinstance(n.value,str) and re.fullmatch(r'F\d+_P\d+',n.value):code_literals.append({'path':p,'page_literal':n.value})
 if code_literals:issues.append('page_ID_literal_in_selector_code_requires_review')
 fallback={x if isinstance(x,str) else x['page_id'] for x in d['fallback_page_ids']};accepted=set(d['accepted_local_page_ids']);inferred={x['page_id'] for x in d['inferred_pages']};skipped={x['page_id'] for x in d['short_circuit_skipped_pages']}
 if fallback&accepted or fallback|accepted!=set(base):issues.append('accepted_fallback_not_exact167_partition')
 if inferred&skipped or inferred|skipped!=set(base):issues.append('inferred_shortcircuit_not_exact167_partition')
 if not accepted<=inferred:issues.append('accepted_page_has_no_actual_fresh_inference')
 for source in d['source_decisions']:
  configured=source['configured_pages'];tested=[x['page_id'] for x in source['tested_pages']]
  if tested!=configured[:len(tested)]:issues.append('selector_did_not_test_natural_page_prefix:'+source['file_id'])
  decisions=[x['decision']['candidate_allow_without_1_2_fallback'] for x in source['tested_pages']]
  if source['fallback']:
   if not decisions or decisions[-1] is not False or not all(decisions[:-1]):issues.append('fallback_shortcircuit_not_first_risk:'+source['file_id'])
  elif tested!=configured or not all(decisions):issues.append('accepted_source_not_all_pages_tested_pass:'+source['file_id'])
  for t in source['tested_pages']:
   ref=t['decision_ref']
   if sha(ref['path'])!=ref['sha256']:issues.append('selector_page_decision_changed:'+t['page_id'])
 B={k for k,x in physical.items() if x['endpoint']=='docparser_standard'};selector_reads=set();violations=[];read_count=0
 for event in logs(r/'selector_access_log.jsonl'):
  read_count+=1;p=Path(event['path']);name=str(p);bad=event.get('allowed') is not True
  if p.name=='prediction.json' and not p.is_relative_to(r/'selector'):bad=True
  if any(x in name for x in ('/test_run/reference/','/fullpage_reference/','/blind_reference/','/test_run/scores/','/acceptance/baseline_pages.json','keyfields_')):bad=True
  if '/collection/responses/' in name:
   selector_reads.add(p.stem)
   if p.stem not in B:bad=True
  if bad:violations.append(event)
 if violations:issues.append('forbidden_selector_reads')
 if selector_reads!=B:issues.append('all_B_receipts_not_observed_in_selector_access_trace')
 expected={k for k,x in physical.items() if set(x['page_ids'])&fallback or k in B};omitted=set(physical)-expected;expected_fen=sum(physical[k]['fee_fen'] for k in expected)
 actual=None;late_reads=set();late_violations=[]
 if not selector_only:
  manifest=r/'actual_physical_request_manifest.json';late=r/'fallback_completion.json'
  if not manifest.exists() or not late.exists():issues.append('fallback_not_completed')
  else:
   pin(manifest);pin(late);m=read(manifest);late_done=read(late);actual={x['physical_key']:x for x in m['requests']}
   if set(actual)!=expected:issues.append('actual_fallback_union_differs_from_dynamic_page_dependency_closure')
   if m['selector_decision_sha256']!=sha(dp):issues.append('actual_manifest_decision_hash_changed')
   for k,x in actual.items():
    if k not in physical:issues.append('unexpected_actual_key:'+k);continue
    old=physical[k]
    if x['fee_fen']!=old['fee_fen'] or x['billable_units']!=old['billable_units']:issues.append('physical_fee_or_units_mismatch:'+k)
    for field,known in [('input_ref',old['input_sha256']),('receipt_ref',old['receipt_file_sha256'])]:
     ref=x[field]
     if sha(ref['path'])!=ref['sha256'] or ref['sha256']!=known:issues.append('actual_input_or_receipt_hash_mismatch:'+k)
    receipt=read(x['receipt_ref']['path'])
    if canonical(receipt['payload'])!=old['payload_sha256']:issues.append('actual_payload_hash_mismatch:'+k)
   if sum(x['fee_fen'] for x in actual.values())!=expected_fen:issues.append('actual_cold_API_union_sum_mismatch')
   for lp in (r/'fallback_access_logs').glob('*.jsonl'):
    pin(lp)
    for e in logs(lp):
     p=Path(e['path']);name=str(p);bad=e.get('allowed') is not True
     if p.name=='prediction.json' and not p.is_relative_to(r/'recognition'):bad=True
     if any(x in name for x in ('/test_run/reference/','/fullpage_reference/','/blind_reference/','/test_run/scores/','/acceptance/baseline_pages.json','keyfields_')):bad=True
     if '/collection/responses/' in name:
      late_reads.add(p.stem)
      if p.stem not in expected:bad=True
     if bad:late_violations.append(e)
   if late_violations:issues.append('forbidden_late_fallback_reads')
 # Active candidate export must not refer to the omitted P2 keys or aliases.
 export_unpaid=[]
 if candidate:
  aliases={x['request_id']:k for k,x in physical.items()};candidate_rows=acc.load_candidate(candidate);pin(candidate)
  omitted_response_paths={physical[k]['receipt_path'] for k in omitted};omitted_observation_hashes=set()
  for k in omitted:
   target=physical[k]
   for pid in target['page_ids']:
    old_handoff=read(base[pid]['handoff_page_ref']['path']).get('handoff',{})
    for obs in old_handoff.get('ocr_observations',[]):
     if obs.get('variant')=='P2_processed' and obs.get('source_role')=='main':
      raw=obs.get('raw_file',{});omitted_response_paths.add(raw.get('path',''));omitted_observation_hashes.add(raw.get('sha256',''))
  omitted_response_paths.discard('');omitted_observation_hashes.discard('')
  def scan(v,path):
   if isinstance(v,dict):
    for key,x in v.items():
     if isinstance(x,str) and ((x in omitted and key not in ('omitted_physical_keys','excluded_physical_keys')) or x in aliases and aliases[x] in omitted or x in omitted_response_paths or key=='sha256' and x in omitted_observation_hashes):export_unpaid.append({'path':path+'.'+key,'reference':x})
     scan(x,path+'.'+key)
   elif isinstance(v,list):
    for i,x in enumerate(v):scan(x,path+f'[{i}]')
  for pid,row in candidate_rows.items():
   scan(row,'candidate.'+pid)
   ref=row.get('handoff_page_ref')
   if ref:
    hp=Path(ref['path']);pin(hp);scan(read(hp),'handoff.'+pid)
  if export_unpaid:issues.append('active_export_references_omitted_unpaid_P2_keys')
 for p,digest in pins.items():
  if sha(p)!=digest:issues.append('artifact_changed_during_audit:'+p)
 value={'schema':'r7-runtime-independent-dependency-audit:1.0','runtime':str(r),'stage':'selector_only' if selector_only else 'selector_and_actual_late_fallback','status':'passed' if not issues else 'failed_or_pending','issues':issues,'source_files':len(d['source_decisions']),'accepted_pages':sorted(accepted),'fallback_pages':len(fallback),'actual_fresh_inference_pages':len(inferred),'short_circuit_pages':len(skipped),'selector_wall_seconds':done['wall_seconds'],'selector_access_events':read_count,'selector_receipts_read':len(selector_reads),'selector_forbidden_reads':violations,'page_ID_constants_in_selector_code':code_literals,'expected_physical_union':sorted(expected),'expected_unique_physical_requests':len(expected),'expected_cold_API_CNY':str(expected_fen/100),'omitted_physical_keys':sorted(omitted),'omitted_request_ids':[physical[k]['request_id'] for k in sorted(omitted)],'actual_physical_union_verified':actual is not None and set(actual)==expected and not issues,'late_fallback_receipt_reads':len(late_reads),'late_fallback_violations':late_violations,'active_export_unpaid_refs':export_unpaid,'artifact_sha256':pins,'local_compute_CNY':None,'provider_invoice_verified':False,'human_gold_pages':0,'new_API_calls_by_auditor':0}
 with Path(out).open('x') as f:json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n')
 print(json.dumps({k:value[k] for k in ('status','stage','issues','expected_unique_physical_requests','expected_cold_API_CNY','actual_fresh_inference_pages','short_circuit_pages')}));return value
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--runtime',required=True);p.add_argument('--out',required=True);p.add_argument('--selector-only',action='store_true');p.add_argument('--candidate');a=p.parse_args();run(a.runtime,a.out,a.selector_only,a.candidate)
