"""Executable source-only selector with exact first-risk source short circuit.

Paid B is fully verified first. Every source starts with fresh default-CPU OCR;
its first rejected page proves source fallback regardless of later pages. A
source accepted locally must have passed every configured page. No old local
observation, final prediction, reference or P2/supplemental response is read.
"""
from __future__ import annotations
import builtins,copy,hashlib,importlib.util,io,json,resource,sys,time
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
BASE=ROOT/'test_run/v2_cost_round7/rapid_hybrid';OUT=BASE/'runtime_v1';FRESH=OUT/'selector'

def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def module(p,name):
 s=importlib.util.spec_from_file_location(name,p);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m

@contextmanager
def selector_io_audit(allowed_B_keys):
 logpath=OUT/'selector_access_log.jsonl';logpath.parent.mkdir(parents=True,exist_ok=True)
 original_builtin,original_io=builtins.open,io.open
 stream=original_builtin(logpath,'x',encoding='utf-8');denials=[]
 def check(path,mode):
  if not isinstance(path,(str,bytes,Path)):return
  p=Path(path).resolve();reading=not any(c in str(mode) for c in 'wax+')
  if reading:
   name=str(p);forbidden=(p.name=='prediction.json' and not p.is_relative_to(FRESH)) or any(x in name for x in ['/test_run/reference/','/fullpage_reference/','/blind_reference/','/test_run/scores/','/acceptance/baseline_pages.json','keyfields_'])
   if '/collection/responses/' in name and p.stem not in allowed_B_keys:forbidden=True
   if any(x in name for x in ['/supplemental_full/','/supplemental/api/','/p2_scheme_a/raw/','/reread_results','/vertical_results']):forbidden=True
   event={'stage':'source_only_selector','path':name,'mode':str(mode),'allowed':not forbidden};stream.write(json.dumps(event,ensure_ascii=False)+'\n');stream.flush()
   if forbidden:denials.append(event);raise RuntimeError('Selector forbids historical/future OCR outcome:'+name)
 def ob(path,mode='r',*a,**k):check(path,mode);return original_builtin(path,mode,*a,**k)
 def oi(path,mode='r',*a,**k):check(path,mode);return original_io(path,mode,*a,**k)
 builtins.open,io.open=ob,oi
 try:yield denials
 finally:builtins.open,io.open=original_builtin,original_io;stream.close()

def main():
 if FRESH.exists():raise ValueError('Fresh selector output required')
 M=module(Path(__file__).parent/'run.py','fresh_runtime_base');P=module(Path(__file__).parent/'paid_support.py','fresh_runtime_paid_support')
 from ocr_suite.core import u_gate as G
 from ocr_suite.core.request_cache import LedgerReceiptCache
 definitions=[r for cohort,(_,_,rp) in M.COHORTS.items() for r in G.load_request_plan(ROOT/rp) if r['endpoint']=='docparser_standard']
 Bkeys={G.identity(r)[0] for r in definitions}
 code={str(Path(__file__).resolve()):sha(__file__),str(Path(M.__file__).resolve()):sha(M.__file__),str(Path(P.__file__).resolve()):sha(P.__file__)}
 write(OUT/'runtime_protocol_before_selector.json',{'schema':'generic_paid_B_local_first_risk_runtime_v1','created_utc':datetime.now(timezone.utc).isoformat(),
  'selector_rules':P.RULES,'source_short_circuit':'page-independent any-risk source rejection, natural configured page order; all pages required for accepting a source',
  'code_sha256':code,'paid_B_physical_keys':sorted(Bkeys),'source_page_selection_hardcoded':False,
  'selector_reads_baseline_final_gold_or_P2':False,'new_API_calls':0})
 start=time.perf_counter();accepted=[];fallback=[];sources=[];inferred=[];skipped=[];paid_B=[]
 with selector_io_audit(Bkeys) as denied:
  M.OUT=FRESH;M.prepare();P.OUT=FRESH;P.freeze()
  cache=LedgerReceiptCache(ROOT/'test_run/collection')
  for req in definitions:
   cache.get_request(req,verify_input=True);key,_=G.identity(req)
   receipt=ROOT/'test_run/collection/responses'/f'{key}.json';paid_B.append({'physical_key':key,'request_id':req['request_id'],'receipt_ref':{'path':str(receipt),'sha256':sha(receipt)}})
  grouped=OrderedDict()
  for c,p,mp,sg,requests in M.rows():grouped.setdefault((c,p['file_id']),[]).append((c,p,mp,sg,requests))
  protocol=read(FRESH/'protocol_before_inference.json');inputmap={p['page_id']:p for p in protocol['inputs']}
  for (cohort,file_id),items in grouped.items():
   source_rows=[];failed=False;tested=[]
   for c,p,mp,sg,requests in items:
    pid=p['page_id']
    if failed:skipped.append({'cohort':c,'page_id':pid,'file_id':file_id,'reason':'earlier_page_rejected_whole_source'});continue
    info=inputmap[pid];pageout=FRESH/'pages'/pid;pageout.mkdir(parents=True)
    obs=M.L.recognize_local(info['raster_path'],'default_cpu',expected_sha256=info['raster_sha256'],runtime=M.RUNTIME)
    obs.update({'page_id':pid,'cohort':cohort,'source_id':file_id,'source_file_sha256':info['source_sha256'],
      'original_page_number':info['original_page_number'],'execution_page_number':p['page_number'],'source_original':info,
      'fresh_inference':True,'inference_reused':False})
    write(pageout/'raw'/f'{pid}.json',obs)
    doc=read(info['B_normalized_path']);q=p['page_number'];B=[b for b in doc['blocks'] if b['page']==q]
    ev=M.L.export_evidence(obs,source_id=file_id,page_number=q,image_path=info['raster_path'],source_file_sha256=info['source_sha256'],
      original_page_number=info['original_page_number'],B_doc=doc,B_doc_sha256=info['B_normalized_sha256'])
    pred=ev['hybrid_rendered_view'];pred['seal']='\n'.join(b.get('text','') for b in B if b['type']=='seal');write(pageout/'hybrid_evidence'/f'{pid}.json',ev)
    apiids=[r['request_id'] for r in requests if r['endpoint']=='docparser_standard' and pid in r.get('page_map',{}).values()]
    row={'cohort':cohort,'page_id':pid,'document_id':file_id,'page_number':info['original_page_number'],'execution_page_number':q,
     'route':'generic_fresh_local_paid_B_candidate','text':pred['text'],'sections':pred['sections'],'seal':pred['seal'],
     'tables':ev['tables'],'seals':[b for b in B if b['type']=='seal'],'regions':ev['text_blocks'],'fields':None,
     'source_refs':[{'path':info['source_path'],'sha256':info['source_sha256']},{'path':info['raster_path'],'sha256':info['raster_sha256']},
      {'path':info['B_normalized_path'],'sha256':info['B_normalized_sha256']},{'path':str(pageout/'raw'/f'{pid}.json'),'sha256':sha(pageout/'raw'/f'{pid}.json')}],
     'api_request_ids':apiids,'hybrid_ownership_audit':ev['hybrid_ownership_audit'],'B_body_or_table_text_borrowed':False,
     'local_latency_ms':obs['wall_seconds_including_first_model_load']*1000,'capabilities':{'structure':'retained_baseline','tables':'supported','seals':'retained_baseline','fields':'unsupported','source_provenance':'supported'}}
    (pageout/'candidate_B.jsonl').write_text(json.dumps(row,ensure_ascii=False)+'\n',encoding='utf-8')
    for name in ['protocol_before_inference.json','paid_support_rules_before_scoring.json']:(pageout/name).write_bytes((FRESH/name).read_bytes())
    g=M.risk_gate(obs,{**p,'_raster_path':info['raster_path']},B)
    write(pageout/'fallback_plan_before_scoring.json',{'gate_pages':[{'cohort':cohort,'page_id':pid,'file_id':file_id,**g}]})
    P.OUT=pageout;P.run();decision=read(pageout/'paid_B_literal_fallback_plan_before_scoring.json')['gate_pages'][0]
    tested.append({'page_id':pid,'decision':decision,'decision_ref':{'path':str(pageout/'paid_B_literal_fallback_plan_before_scoring.json'),'sha256':sha(pageout/'paid_B_literal_fallback_plan_before_scoring.json')}})
    inferred.append({'cohort':cohort,'page_id':pid,'file_id':file_id,'local_latency_ms':row['local_latency_ms']});source_rows.append(row)
    if not decision['candidate_allow_without_1_2_fallback']:failed=True
    print(json.dumps({'source':file_id,'page_id':pid,'inferred':len(inferred),'source_risk':failed},ensure_ascii=False),flush=True)
   if failed:fallback.extend({'cohort':c,'page_id':p['page_id'],'file_id':file_id} for c,p,mp,sg,rs in items)
   else:accepted.extend(source_rows)
   sources.append({'cohort':cohort,'file_id':file_id,'fallback':failed,'configured_pages':[p['page_id'] for c,p,mp,sg,rs in items],
    'tested_pages':tested,'all_pages_tested_for_acceptance':not failed and len(tested)==len(items)})
  for path,d in code.items():assert sha(path)==d,path
  assert not denied
  decision={'schema':'generic_local_paid_B_runtime_decisions_v1','frozen_utc':datetime.now(timezone.utc).isoformat(),'source_decisions':sources,
   'accepted_local_page_ids':[r['page_id'] for r in accepted],'fallback_page_ids':fallback,'inferred_pages':inferred,'short_circuit_skipped_pages':skipped,
   'paid_B_receipts':paid_B,'fallback_started':False,'gold_or_baseline_final_reads':0,'future_P2_or_supplemental_reads':0,
   'selector_wall_seconds':time.perf_counter()-start,'peak_RSS_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'new_API_calls':0}
  write(OUT/'selector_decisions_before_fallback.json',decision)
  with (OUT/'accepted_local_rows.jsonl').open('x',encoding='utf-8') as f:
   for r in accepted:f.write(json.dumps(r,ensure_ascii=False)+'\n')
 write(OUT/'selector_completion.json',{'status':'source_only_dynamic_selector_completed','accepted_local_pages':len(accepted),'fallback_pages':len(fallback),
  'actual_fresh_inference_pages':len(inferred),'short_circuit_skipped_pages':len(skipped),'wall_seconds':time.perf_counter()-start,
  'decision_file':{'path':str(OUT/'selector_decisions_before_fallback.json'),'sha256':sha(OUT/'selector_decisions_before_fallback.json')},'new_API_calls':0})
 print(json.dumps(read(OUT/'selector_completion.json'),ensure_ascii=False))

if __name__=='__main__':main()
