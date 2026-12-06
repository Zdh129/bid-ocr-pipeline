#!/usr/bin/env python3
"""Validate every candidate handoff against unchanged formal1.2 schemas.
Run with workspace .venv/bin/python (jsonschema installed). No network/API.
This is additional to accept.py's text/source comparator; both gates are needed.
"""
import argparse,hashlib,importlib.util,json,socket
from pathlib import Path
import jsonschema
ROOT=Path(__file__).resolve().parents[3]
HERE=Path(__file__).resolve().parent
OUT=ROOT/'test_run/v2_cost_round7/acceptance'
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def run(candidate,outfile,cost_report=None):
 def denied(*a,**k):raise RuntimeError('Offline contract validation forbids network')
 socket.create_connection=denied;socket.socket.connect=denied
 spec=importlib.util.spec_from_file_location('r7_accept_contract',HERE/'accept.py');acc=importlib.util.module_from_spec(spec);spec.loader.exec_module(acc);acc.verify()
 baseline=read(OUT/'baseline_pages.json');rows=acc.load_candidate(candidate);schema=ROOT/'ocr_suite/export/schemas/recognition_handoff.schema.json';tableschema=ROOT/'ocr_suite/export/table_lineage.schema.json'
 validator=jsonschema.Draft202012Validator(read(schema));tv=jsonschema.Draft202012Validator(read(tableschema));failures=[];audit=[]
 physical=read(OUT/'physical_requests.json');aliases={}
 for k,r in physical.items():
  aliases[r['request_id']]=k
  for rid in r.get('logical_request_aliases',[]):aliases[rid]=k
 cost=read(cost_report) if cost_report else None;charged=set(cost.get('physical_request_union',[])) if cost else set();requested=set()
 def collect(v):
  if isinstance(v,dict):
   for key,x in v.items():
    if isinstance(x,str):
     if key in ('request_id','parent_request_id','logical_request_id') and x in aliases:requested.add(aliases[x])
     if key in ('physical_key','request_key_sha256','physical_request_key','physical_key_sha256') and x in physical:requested.add(x)
    collect(x)
  elif isinstance(v,list):
   for x in v:collect(x)
 for pid,b in baseline.items():
  r=rows.get(pid);errors=[];document=None
  if r is None:errors.append('missing_page')
  elif not isinstance(r.get('handoff_page_ref'),dict):errors.append('missing_full_handoff_page')
  else:
   ref=r['handoff_page_ref'];p=Path(ref.get('path',''));p=p if p.is_absolute() else ROOT/p
   if not p.is_file() or sha(p)!=ref.get('sha256'):errors.append('missing_or_changed_handoff_file')
   else:
    document=read(p)
    # Formal1.2 declares table_lineage as a separately versioned extension.
    # Validate the unchanged base contract without only this known extension,
    # then require and validate the extension below. No arbitrary keys removed.
    base_document=json.loads(json.dumps(document))
    base_document.get('handoff',{}).pop('table_lineage',None)
    for e in sorted(validator.iter_errors(base_document),key=lambda e:str(list(e.absolute_path))):errors.append('formal_schema:'+('/'.join(map(str,e.absolute_path)) or '$')+':'+e.message)
    ho=document.get('handoff',{});bh=read(b['handoff_page_ref']['path'])['handoff']
    # Stable downstream boundaries and review limits must remain explicit.
    for field in ('project_binding','source_binding_policy','generation_pagination','downstream_rules'):
     if ho.get(field)!=bh.get(field):errors.append('downstream_contract_not_retained:'+field)
    tl=ho.get('table_lineage')
    if not isinstance(tl,dict):errors.append('table_lineage_extension_missing')
    else:
     for e in tv.iter_errors(tl):errors.append('table_lineage_schema:'+('/'.join(map(str,e.absolute_path)) or '$')+':'+e.message)
     bt=bh.get('table_lineage',{}).get('tables',[]);ct=tl.get('tables',[])
     if len(ct)<len(bt):errors.append('baseline_table_lineage_lost')
     if tl.get('prediction_page_id')!=pid:errors.append('table_lineage_wrong_page')
    if ho.get('human_review_status') not in ('unreviewed','not_human_reviewed'):errors.append('unexpected_or_missing_human_review_status')
    if ho.get('source')!=bh.get('source') or ho.get('source_page')!=bh.get('source_page'):errors.append('source_identity_changed')
    collect(ho)
  for e in errors:failures.append({'page_id':pid,'reason':e})
  audit.append({'page_id':pid,'formal_schema_pass':not errors,'failure_count':len(errors)})
 if set(rows)-set(baseline):failures.append({'page_id':None,'reason':'unexpected_candidate_pages'})
 uncharged=sorted(requested-charged) if cost else None
 if uncharged:failures.append({'page_id':None,'reason':'export_references_uncharged_API_dependencies','physical_keys':uncharged})
 value={'schema':'r7-full-output-contract-audit:1.0','candidate':{'path':str(Path(candidate).resolve()),'sha256':sha(candidate)},'schemas':{str(schema):sha(schema),str(tableschema):sha(tableschema)},'scope_pages':167,'pages_provided':len(rows),'formal_output_contract_gate_pass':not failures,'failures':failures,'page_audit':audit,'referenced_baseline_physical_keys':sorted(requested),'cost_report':{'path':str(Path(cost_report).resolve()),'sha256':sha(cost_report)} if cost_report else None,'uncharged_referenced_dependencies':uncharged,'cost_closure_gate_pass':not uncharged if cost else None,'promotion_complete':False,'runtime_and_portable_reader_acceptance_still_required':True,'human_gold_pages':0,'new_API_calls':0}
 p=Path(outfile);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x') as f:json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n')
 print(json.dumps({'formal_output_contract_gate_pass':not failures,'failure_count':len(failures),'failure_pages':len({r['page_id'] for r in failures if r['page_id']}),'uncharged_referenced_dependencies':len(uncharged) if uncharged is not None else None}));return value
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--candidate',required=True);p.add_argument('--out',required=True);p.add_argument('--cost-report');a=p.parse_args();run(a.candidate,a.out,a.cost_report)
