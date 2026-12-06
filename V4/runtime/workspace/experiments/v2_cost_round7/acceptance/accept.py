#!/usr/bin/env python3
"""Offline R7 frozen 1.2 comparator and physical dependency-union cost model.
No network, recognition calls, production writes, reference writes or fee-ledger writes.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import socket
import sys

ROOT=Path(__file__).resolve().parents[3]
HERE=Path(__file__).resolve().parent
OUT=ROOT/'test_run/v2_cost_round7/acceptance'
PUBLIC=ROOT/'test_run/v2_cost_round6/promotion_draft/public_cli_full167_v1'
LINEAGE=ROOT/'test_run/v2_cost_round6/p2_shared_view/adaptive_original_recovery/sequential_final_v1/all_alnum_or_tax/main_plus_coverage/every_physical_receipt_lineage.json'
LEDGER=ROOT/'test_run/collection/ledger.json'
COHORTS=('original','external','holdout')
MANIFESTS={
 'original':ROOT/'test_materials/page_manifest.json',
 'external':ROOT/'test_run/v2_round2/new_materials/page_manifest.json',
 'holdout':ROOT/'test_run/v2_round3/holdout/materials/page_manifest.json'}
QPATH=ROOT/'tests/consolidation/acceptance/quality.py'
R4=ROOT/'experiments/v2_cost_round4/audit/acceptance_v11/quality.py'
REVIEWED=ROOT/'test_run/score_reviewed_samples.py'
OFFICIAL=ROOT/'repo_fixed/src/baidu_ocr/score.py'


def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):
 h=hashlib.sha256()
 with Path(p).open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def canonical(o):return hashlib.sha256(json.dumps(o,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def now():return datetime.now(timezone.utc).isoformat()
def write(p,o):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x',encoding='utf-8') as f:json.dump(o,f,ensure_ascii=False,indent=2);f.write('\n')
def module(p,label):
 spec=importlib.util.spec_from_file_location(label,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def offline():
 def denied(*a,**k):raise RuntimeError('Acceptance is offline; network is forbidden')
 socket.create_connection=denied;socket.socket.connect=denied

def identity(q):return canonical({'input_sha256':q['input_sha256'],'endpoint':q['endpoint'],'params':{k:str(v) for k,v in q.get('params',{}).items()}})

def request_pages(q):
 if q.get('page_id'):return {q['page_id']}
 if q.get('page_map'):return set(q['page_map'].values())
 tag=q.get('segment',q.get('file_id'));n=q.get('page')
 if tag and re.fullmatch(r'F\d+',tag) and n:return {f'{tag}_P{int(n):03d}'}
 return set()

def physical_model(pins):
 records=read(LINEAGE)['records'];defs={};cohorts=defaultdict(set)
 for c in COHORTS:
  cfg=read(PUBLIC/f'recognition/{c}/coverage/config.json')
  schedule=read(PUBLIC/f'recognition/{c}/coverage/request_schedule.json')
  for k in schedule['request_key_sha256s']:cohorts[k].add(c)
  for key in ('request_plan','supplemental_plan','u_plan','coverage_plan','vertical_plan'):
   p=Path(cfg[key]);pins[str(p)]=sha(p)
   plan=read(p);rows=plan.get('requests',[]) if isinstance(plan,dict) else plan
   for q in rows:
    k=identity(q)
    if k in records:
     if k in defs and request_pages(q)!=request_pages(defs[k]) and request_pages(q):
      # Physical aliases may be reused across pages; accumulate below.
      defs[k]['_all_pages']=sorted(set(defs[k].get('_all_pages',[]))|request_pages(q))
     else:defs.setdefault(k,dict(q))
  for key in ('coverage_mapping','vertical_mapping'):
   p=Path(cfg[key]);pins[str(p)]=sha(p)
   for placement in read(p).get('placements',[]):
    packed_id=placement['packed_request_id']
    for k,q in defs.items():
     if q['request_id']==packed_id:
      pages=set(q.get('_all_pages',[]))
      for alias in placement['source'].get('aliases',[]):pages|=request_pages(alias['request'])
      q['_all_pages']=sorted(pages)
 if set(records)-set(defs):raise ValueError('Missing actual physical request definitions:'+str(set(records)-set(defs)))
 result={}
 for k,r in records.items():
  q=defs[k];pages=request_pages(q)|set(q.get('_all_pages',[]))
  if not pages:raise ValueError('Physical request missing page dependency: '+r['request_id'])
  for field in ('input_path','receipt_path'):
   p=Path(r[field]);pins[str(p)]=sha(p)
  if sha(r['input_path'])!=r['input_sha256']:raise ValueError('Actual request input hash mismatch')
  receipt=read(r['receipt_path'])
  if canonical(receipt['payload'])!=r['payload_sha256']:raise ValueError('Actual receipt hash mismatch')
  result[k]={**r,'page_ids':sorted(pages),'cohorts':sorted(cohorts[k]),'params':q.get('params',{}),
             'page_dependency_policy':'full physical submitted request; no per-tile discount; all actual parents/fallbacks retained'}
 if len(result)!=335 or sum(r['fee_fen'] for r in result.values())!=1993:raise ValueError('Baseline full cold model mismatch')
 return result

def freeze():
 offline();sys.path.insert(0,str(ROOT));q=module(QPATH,'r7_q');r4=module(R4,'r7_r4');review=module(REVIEWED,'r7_review')
 pins={};baseline={};manifest_rows={};scopes=[];refs=[]
 for p in (QPATH,R4,REVIEWED,OFFICIAL,Path(__file__).resolve(),HERE/'candidate.schema.json',ROOT/'outputs/ocr_cost_round6_20261125/cost_quality_report_final.json',ROOT/'outputs/ocr_cost_round6_20261125/release_complete.json',LINEAGE):pins[str(p)]=sha(p)
 # Freeze all existing original references/selections, including explicit exclusions.
 old=read(ROOT/'test_run/scores/reviewed_20261124_utf8_corrected_v2.freeze.json')
 for p,d in {**old['references'],**old['selections']}.items():
  if sha(p)!=d:raise ValueError('Historical reference drift: '+p)
  pins[p]=d
 for p in (ROOT/'test_run/scores/reviewed_20261124_utf8_corrected_v2.freeze.json',ROOT/'test_run/v2_round2/fullpage_reference/reference_frozen.json',ROOT/'test_run/v2_round3/blind_reference/reference_frozen.json',ROOT/'test_run/v2_round2/context_holdout/keyfields_model_silver_frozen.json',ROOT/'test_run/v2_round3/blind_reference/keyfields_silver_frozen.json'):
  pins[str(p)]=sha(p)
 for c in COHORTS:
  mp=MANIFESTS[c];pins[str(mp)]=sha(mp);manifest={r['page_id']:r for r in read(mp)}
  predp=PUBLIC/f'recognition/{c}/coverage/prediction.json';pins[str(predp)]=sha(predp);pages=read(predp)['pages']
  if set(pages)!=set(manifest):raise ValueError('Baseline scope mismatch')
  for p in (PUBLIC/f'recognition/{c}/coverage').rglob('*.json'):pins[str(p)]=sha(p)
  for p in (PUBLIC/f'bundle/{c}').rglob('*'):
   if p.is_file():pins[str(p)]=sha(p)
  corpus=[json.loads(line) for line in (PUBLIC/f'bundle/{c}/handoff/corpus.jsonl').read_text().splitlines()]
  corp={r['page_id']:r for r in corpus}
  source_pages=read(PUBLIC/f'bundle/{c}/handoff/source_page_map.json')['pages'];src={r['page_id']:r for r in source_pages}
  for pid,row in manifest.items():
   rp=Path(row['raster_path']);rp=rp if rp.is_absolute() else mp.parent/rp
   if sha(rp)!=row['raster_sha256']:raise ValueError('Canonical raster drift: '+pid)
   pins[str(rp)]=row['raster_sha256']
   original=src[pid]['original_file'];pins[original['path']]=sha(original['path'])
   if pins[original['path']]!=original['sha256']:raise ValueError('Original source drift')
   baseline[pid]={'cohort':c,'prediction':pages[pid],'corpus':corp[pid],
     'handoff_page_ref':{'path':str(PUBLIC/f'bundle/{c}/handoff'/corp[pid]['page_json']),'sha256':sha(PUBLIC/f'bundle/{c}/handoff'/corp[pid]['page_json'])},
     'source':src[pid],'raster_ref':{'path':str(rp),'sha256':row['raster_sha256']}}
   manifest_rows[pid]={'cohort':c,**row}
  for ref in r4.references_for(c):
   q.source_check(ref,mp,manifest)
   refs.append({'cohort':c,'reference':ref})
   for scope in (('body_and_tables','all_visible_text') if c=='original' else ('body_and_tables',)):
    target,reason=review.scope_reference(ref,scope) if c=='original' else (ref.get('reference_text') if ref.get('complete_for_scope') is True else None,None if ref.get('complete_for_scope') is True else 'incomplete_reference_no_whole_page_CER')
    scopes.append({'cohort':c,'page_id':ref['page_id'],'scope':scope,'reference_text':target,'excluded_reason':reason})
 # Pin R2/R3 individual reference records against their historical frozen digests.
 for item in read(ROOT/'test_run/v2_round2/fullpage_reference/reference_frozen.json')['references']:
  p=ROOT/'test_run/v2_round2/fullpage_reference'/item['path']
  if sha(p)!=item['sha256']:raise ValueError('R2 reference drift')
  pins[str(p)]=item['sha256']
 for item in read(ROOT/'test_run/v2_round3/blind_reference/reference_frozen.json')['files']:
  p=Path(item['path'])
  if sha(p)!=item['sha256']:raise ValueError('R3 reference drift')
  pins[str(p)]=item['sha256']
 physical=physical_model(pins)
 ledger=read(LEDGER)['requests'];legacy={k:canonical(v) for k,v in ledger.items() if v.get('status')=='success'}
 count=Counter(x['cohort'] for x in baseline.values());complete=Counter(x['cohort'] for x in scopes if x['scope']=='body_and_tables' and x['reference_text'] is not None)
 if len(baseline)!=167 or dict(complete)!={'original':37,'external':3,'holdout':2}:raise ValueError('Frozen scope cardinalities changed')
 write(OUT/'baseline_pages.json',baseline);write(OUT/'reference_scopes.json',scopes);write(OUT/'physical_requests.json',physical)
 for p in (OUT/'baseline_pages.json',OUT/'reference_scopes.json',OUT/'physical_requests.json'):pins[str(p)]=sha(p)
 value={'schema':'r7-independent-freeze:1.0','frozen_utc':now(),'baseline_version':'1.2.0','baseline_cold_API_CNY':'19.93','pages':167,'source_files':48,'cohort_pages':dict(count),
  'complete_body_reference_pages':dict(complete),'human_gold_pages':0,'new_blind_test':False,'true_accuracy_all167_established':False,
  'files':pins,'legacy_successful_ledger_records':legacy,'ledger_path':str(LEDGER),'ledger_policy':'Frozen successful historical records immutable; authorized new records may append; no ledger writes by acceptance',
  'cost_scope':'Same167 full cold API tariff physical request union; whole packed parents, probes, U physical PDF pages and fallbacks; no cache/free quota/prepaid offsets',
  'unknown_costs':{'local_compute_CNY':None,'human_review_CNY':None,'provider_invoice_verified':False},'new_API_calls':0}
 write(OUT/'freeze.json',value)
 print(json.dumps({k:value[k] for k in ('baseline_version','pages','source_files','cohort_pages','complete_body_reference_pages','baseline_cold_API_CNY','human_gold_pages')},ensure_ascii=False))

def verify():
 pin=read(OUT/'freeze.json')
 for p,d in pin['files'].items():
  if sha(p)!=d:raise ValueError('Frozen evidence changed: '+p)
 ledger=read(pin['ledger_path'])['requests']
 for k,d in pin['legacy_successful_ledger_records'].items():
  if k not in ledger or canonical(ledger[k])!=d:raise ValueError('Historical successful ledger row changed: '+k)
 return pin

def load_candidate(path):
 path=Path(path)
 if path.suffix=='.jsonl':rows=[json.loads(line) for line in path.read_text().splitlines() if line.strip()]
 else:
  obj=read(path)
  if isinstance(obj,list):rows=obj
  elif isinstance(obj.get('pages'),list):rows=obj['pages']
  elif isinstance(obj.get('pages'),dict):rows=[dict(v,page_id=k) for k,v in obj['pages'].items()]
  else:raise ValueError('Candidate requires JSONL objects or pages list/map')
 out={}
 for r in rows:
  for key in ('cohort','page_id','text','route','source_refs','api_request_ids'):
   if key not in r:raise ValueError('Missing candidate field '+key)
  pid=r['page_id']
  if pid in out:raise ValueError('Duplicate candidate page '+pid)
  if not isinstance(r['text'],str) or not isinstance(r['source_refs'],list) or not isinstance(r['api_request_ids'],list):raise ValueError('Invalid candidate types')
  sections=r.get('sections')
  if sections is None:sections=[{'section':'body','text':r['text']}]
  if not isinstance(sections,list) or any(not isinstance(x.get('text'),str) or x.get('section','').lower() in {'seal','stamp'} for x in sections):raise ValueError('Invalid body/table sections or duplicate seal partition')
  r['_prediction']={'sections':sections,'seal':r.get('seal') if isinstance(r.get('seal'),str) else '', 'text':r['text']}
  out[pid]=r
 return out

def score(candidate,outdir):
 offline();pin=verify();sys.path.insert(0,str(ROOT));q=module(QPATH,'r7_q_score');review=module(REVIEWED,'r7_review_score');official=module(OFFICIAL,'r7_official')
 candidate=Path(candidate).resolve();candidate_sha=sha(candidate);rows=load_candidate(candidate);base=read(OUT/'baseline_pages.json');scopes=read(OUT/'reference_scopes.json');outdir=Path(outdir).resolve()
 if outdir.exists():raise ValueError('Use a fresh output directory')
 missing=sorted(set(base)-set(rows));extra=sorted(set(rows)-set(base));cohort_errors=[p for p in rows if p in base and rows[p]['cohort']!=base[p]['cohort']]
 report={'candidate':{'path':str(candidate),'sha256':candidate_sha},'baseline':'frozen_formal_1.2.0','freeze_sha256':sha(OUT/'freeze.json'),
  'human_gold_pages':0,'new_blind_test':False,'true_accuracy_all167_established':False,'pages_provided':len(rows),'missing_pages':missing,'extra_pages':extra,'cohort_errors':cohort_errors,
  'cohorts':{},'quality_failures':[],'source_review_required':[],'source_ref_errors':[],'structure_failures':[],'seal_changes':[],'new_API_calls':0}
 for pid,r in rows.items():
  if pid not in base:continue
  if not r['source_refs']:report['source_ref_errors'].append({'page_id':pid,'reason':'no_raw_or_source_provenance'})
  for ref in r['source_refs']:
   if isinstance(ref,dict) and ref.get('path') and ref.get('sha256'):
    p=Path(ref['path']);p=p if p.is_absolute() else ROOT/p
    if not p.exists() or sha(p)!=ref['sha256']:report['source_ref_errors'].append({'page_id':pid,'reason':'source_reference_hash_mismatch','path':str(p)})
   elif not isinstance(ref,dict) or not any(ref.get(k) for k in ('request_id','physical_key')):report['source_ref_errors'].append({'page_id':pid,'reason':'unverifiable_source_ref'})
  b=base[pid];bp=b['prediction'];cp=r['_prediction'];baseline_body=review.prediction_text(bp,'body_and_tables');candidate_body=review.prediction_text(cp,'body_and_tables')
  if official.normalize(baseline_body)!=official.normalize(candidate_body):report['source_review_required'].append({'page_id':pid,'scope':'body_and_tables','baseline_text_sha256':canonical(baseline_body),'candidate_text_sha256':canonical(candidate_body),'reason':'changed_full_source_content_requires_independent_source_review'})
  if r.get('seal') is None:report['structure_failures'].append({'page_id':pid,'reason':'seal_support_unknown_or_unsupported'})
  elif bp.get('seal','')!=r['seal']:report['seal_changes'].append(pid)
  caps=r.get('capabilities',{})
  for cap in ('structure','tables','source_provenance'):
   if caps.get(cap) not in ('supported','retained_baseline'):report['structure_failures'].append({'page_id':pid,'reason':cap+'_not_established'})
  h=r.get('handoff_page_ref')
  if not isinstance(h,dict) or not h.get('path') or not h.get('sha256'):report['structure_failures'].append({'page_id':pid,'reason':'complete_handoff_export_not_supplied'})
  else:
   hp=Path(h['path']);hp=hp if hp.is_absolute() else ROOT/hp
   if not hp.exists() or sha(hp)!=h['sha256']:report['structure_failures'].append({'page_id':pid,'reason':'handoff_hash_mismatch'})
   else:
    ho=read(hp).get('handoff',{});final=ho.get('final_output',{})
    if official.normalize(final.get('text',''))!=official.normalize(candidate_body) or final.get('seal_text','')!=cp['seal']:report['structure_failures'].append({'page_id':pid,'reason':'handoff_does_not_match_candidate_text_or_seal'})
    bh=read(b['handoff_page_ref']['path']).get('handoff',{})
    for field in ('source','source_page','canonical_image'):
     if ho.get(field)!=bh.get(field):report['structure_failures'].append({'page_id':pid,'reason':field+'_not_retained'})
    if ho.get('tables')!=bh.get('tables'):report['structure_failures'].append({'page_id':pid,'reason':'table_structure_change_requires_source_cell_review'})
 for c in COHORTS:
  scored={scope:{'baseline':[],'candidate':[]} for scope in (('body_and_tables','all_visible_text') if c=='original' else ('body_and_tables',))};excluded=[]
  for ref in scopes:
   if ref['cohort']!=c:continue
   pid=ref['page_id'];target=ref['reference_text'];scope=ref['scope']
   if target is None:excluded.append({k:v for k,v in ref.items() if k!='reference_text'});continue
   if pid not in rows:continue
   for name,pred in [('baseline',base[pid]['prediction']),('candidate',rows[pid]['_prediction'])]:scored[scope][name].append({'page_id':pid,**official.score_text(review.prediction_text(pred,scope),target,section=scope)})
  regressions=[]
  for scope,vals in scored.items():
   bm={r['page_id']:r for r in vals['baseline']}
   for r in vals['candidate']:
    b=bm[r['page_id']]
    if r['edit_distance']>b['edit_distance'] or r['matches']<b['matches']:
     regressions.append({'page_id':r['page_id'],'scope':scope,'baseline_errors':b['edit_distance'],'candidate_errors':r['edit_distance'],'baseline_matches':b['matches'],'candidate_matches':r['matches']})
  cr={'dataset_pages':sum(v['cohort']==c for v in base.values()),'aggregate':{scope:{name:q.aggregate(rs) for name,rs in vals.items()} for scope,vals in scored.items()},'per_page':scored,'excluded_incomplete_reference_scopes':excluded,'per_page_regressions':regressions}
  report['quality_failures']+=regressions
  if c in ('external','holdout') and all(pid in rows for pid,b in base.items() if b['cohort']==c):
   refs=read(ROOT/('test_run/v2_round2/context_holdout/keyfields_model_silver_frozen.json' if c=='external' else 'test_run/v2_round3/blind_reference/keyfields_silver_frozen.json'))
   manifest={r['page_id']:r for r in read(MANIFESTS[c])};preds={pid:rows[pid]['_prediction'] for pid,b in base.items() if b['cohort']==c};bps={pid:b['prediction'] for pid,b in base.items() if b['cohort']==c}
   cr['keyfields']={'baseline':q.score_keyfields(refs,bps,review,manifest,fresh=c=='holdout'),'candidate':q.score_keyfields(refs,preds,review,manifest,fresh=c=='holdout')}
   before={r['field_id']:r for r in cr['keyfields']['baseline']['details']};lost=[r for r in cr['keyfields']['candidate']['details'] if before[r['field_id']]['all_values_present'] and not r['all_values_present']]
   cr['previously_present_keyfields_lost']=lost;report['quality_failures'] += [{'reason':'previously_present_keyfield_lost',**r} for r in lost]
  report['cohorts'][c]=cr
 complete=not missing and not extra and not cohort_errors
 report['measured_text_nonregression']=complete and not report['quality_failures']
 report['same167_full_output_gate_pass']=report['measured_text_nonregression'] and not any(report[k] for k in ('source_ref_errors','structure_failures','seal_changes','source_review_required'))
 report['status']='same167_full_output_equivalent_pass' if report['same167_full_output_gate_pass'] else 'reject_measured_quality_regression' if report['quality_failures'] else 'research_only_incomplete_output_or_source_review_pending'
 report['admission_rules']={'quality_cannot_be_compensated_by_cost':True,'no_per_page_CER_or_readout_regression':True,'critical_values_and_conflicting_values_retained':True,'full167_structure_seals_source_provenance_required':True,'unscored_changed_pages_require_independent_source_review':True,'human_gold0_not_new_blind100percent':True}
 lat=[r['local_latency_ms'] for r in rows.values() if isinstance(r.get('local_latency_ms'),(int,float))]
 report['local_runtime']={'measured_pages':len(lat),'sum_page_latency_ms':sum(lat),'wall_clock_ms':None,'local_compute_CNY':None,'human_review_CNY':None,'note':'Summed page latency is not wall clock, throughput or API charge; missing values remain unknown.'}
 verify()
 if sha(candidate)!=candidate_sha:raise ValueError('Candidate changed while scored')
 write(outdir/'acceptance.json',report)
 print(json.dumps({'status':report['status'],'pages':len(rows),'regressions':len(report['quality_failures']),'seal_changes':len(report['seal_changes']),'structure_failures':len(report['structure_failures']),'source_review_pages':len(report['source_review_required']),'quality':{c:report['cohorts'][c]['aggregate']['body_and_tables'] for c in COHORTS}},ensure_ascii=False))
 return report

def cost(fallback_pages,include_all_b,outfile,physical_keys=None,attempts=None):
 offline();verify();records=read(OUT/'physical_requests.json');base=read(OUT/'baseline_pages.json');selected=set()
 if fallback_pages:
  obj=read(fallback_pages)
  if isinstance(obj,dict):obj=obj.get('fallback_page_ids',obj.get('page_ids',obj.get('pages',[])))
  for v in obj:selected.add(v if isinstance(v,str) else v['page_id'])
 if selected-set(base):raise ValueError('Unknown fallback pages')
 keys={k for k,r in records.items() if set(r['page_ids'])&selected or include_all_b and r['endpoint']=='docparser_standard'}
 if physical_keys:
  obj=read(physical_keys);chosen=obj if isinstance(obj,list) else obj['physical_keys']
  if set(chosen)-set(records):raise ValueError('Unknown baseline physical key')
  keys.update(chosen)
 groups=defaultdict(lambda:{'requests':0,'billable_units':0,'fen':0})
 for k in keys:
  r=records[k];g=r['endpoint'] if r['endpoint'].startswith('docparser') else r['kind'];groups[g]['requests']+=1;groups[g]['billable_units']+=r['billable_units'];groups[g]['fen']+=r['fee_fen']
 attempt_info=account_attempts(read(attempts)) if attempts else {'status':'not_supplied_unknown','cold_API_CNY':None,'actual_model_CNY':None,'unaccounted_attempts':None}
 fen=sum(records[k]['fee_fen'] for k in keys)
 value={'schema':'r7-full-cold-counterfactual:1.0','status':'counterfactual_fixed_page_routing_not_observed_new_run','fallback_pages':sorted(selected),'include_all_B_structure':include_all_b,
  'physical_request_union':sorted(keys),'unique_physical_requests':len(keys),'baseline_dependency_CNY':str(Decimal(fen)/100),'components':dict(groups),'attempts':attempt_info,
  'total_full_cold_API_CNY':str(Decimal(fen)/100+Decimal(attempt_info['cold_API_CNY'])) if attempt_info.get('cold_API_CNY') is not None else None,
  'partial_API_lower_bound_CNY':str(Decimal(fen)/100),'unknown_costs':{'local_compute_CNY':None,'human_review_CNY':None,'unrecorded_or_unknown_retries':attempt_info.get('unaccounted_attempts')},
  'cost_policy':'Each real submitted packed parent once, every real fallback/retry attempt charged, entire parser PDF physical page_count charged. Never prorate by logical page/tile/exported observations. B already needed by route is union-deduplicated.',
  'routing_policy_warning':'Full baseline per-page dependency closure uses frozen baseline selected requests. New dynamic routing must supply actual request trace; no observed speed/quality claim follows from this fixed-routing counterfactual.',
  'warm_cache_free_quota_discounts':False,'new_API_calls':0}
 write(outfile,value);print(json.dumps({k:value[k] for k in ('status','unique_physical_requests','baseline_dependency_CNY','total_full_cold_API_CNY')},ensure_ascii=False));return value

def account_attempts(obj):
 rows=obj if isinstance(obj,list) else obj.get('attempts',[]);cold=Decimal(0);actual=Decimal(0);unknown=[];details=[];seen=set()
 for i,r in enumerate(rows):
  aid=r.get('attempt_id')
  if not aid or aid in seen:raise ValueError('Each retry/network attempt needs a unique attempt_id')
  seen.add(aid);kind=r.get('kind');fee=None;actual_fee=r.get('actual_model_cost_CNY_decimal')
  if kind=='deepseek_ocr':
   if r.get('physical_pages') is None:unknown.append(aid)
   else:fee=Decimal(str(r['physical_pages']))*Decimal('0.0015')
  elif kind=='deepseek_chat':
   usage=r.get('usage') or {};prompt=usage.get('prompt_tokens');completion=usage.get('completion_tokens');reasoning=(usage.get('completion_tokens_details') or {}).get('reasoning_tokens',usage.get('reasoning_tokens'))
   if not r.get('model') or prompt is None or completion is None:unknown.append(aid)
   elif reasoning and r.get('completion_includes_reasoning') is not True:unknown.append(aid)
   else:fee=(Decimal(prompt)*Decimal('2')+Decimal(completion)*Decimal('8'))/Decimal(1000000)
  elif r.get('cold_cost_CNY_decimal') is not None:fee=Decimal(str(r['cold_cost_CNY_decimal']))
  else:unknown.append(aid)
  # Failure/unknown outcomes are never silently declared free. Supply reliable
  # usage/billability evidence; no usage => unknown, not cost zero.
  if fee is not None:cold+=fee
  if actual_fee is not None:actual+=Decimal(str(actual_fee))
  else:actual_fee=None
  details.append({'attempt_id':aid,'kind':kind,'cold_model_CNY':str(fee) if fee is not None else None,'actual_model_CNY':actual_fee,'retry_of':r.get('retry_of'),'status':r.get('status'),'model':r.get('model'),'usage':r.get('usage')})
 return {'status':'complete' if not unknown else 'unknown_usage_or_billability','attempt_count':len(rows),'cold_API_CNY':str(cold) if not unknown else None,'known_cold_API_subtotal_CNY':str(cold),'actual_model_CNY':str(actual) if all(r.get('actual_model_cost_CNY_decimal') is not None for r in rows) else None,'unaccounted_attempts':unknown,'attempt_details':details,'pricing':'DeepSeek Flash peak all-input-cache-miss 2 CNY/M input + 8 CNY/M output; OCR1.5/1000 physical pages; all attempts/reasoning included; other models require explicit tariff adapter'}

def selfcheck(outdir):
 # Executable acceptance smoke test: frozen baseline must pass, full physical
 # closure must be 335/19.93, and missing scope cannot enter the Pareto set.
 verify();base=read(OUT/'baseline_pages.json');p=Path(outdir);rows=[]
 for pid,b in base.items():
  bp=b['prediction'];rows.append({'cohort':b['cohort'],'page_id':pid,'text':'\n'.join(s['text'] for s in bp['sections']),'sections':bp['sections'],'seal':bp.get('seal',''),'tables':b['corpus']['tables'],'route':'frozen_baseline_control','source_refs':[b['raster_ref']],'api_request_ids':[],'capabilities':{'structure':'retained_baseline','tables':'retained_baseline','seals':'retained_baseline','source_provenance':'retained_baseline'},'handoff_page_ref':b['handoff_page_ref'],'local_latency_ms':None})
 p.mkdir(parents=True,exist_ok=False);cand=p/'baseline_control.jsonl'
 with cand.open('x') as f:
  for r in rows:f.write(json.dumps(r,ensure_ascii=False)+'\n')
 r=score(cand,p/'quality');assert r['same167_full_output_gate_pass']
 write(p/'all_pages.json',list(base));c=cost(p/'all_pages.json',False,p/'fullcost.json');assert c['baseline_dependency_CNY']=='19.93' and c['unique_physical_requests']==335
 write(p/'empty_attempts.json',[]);c=cost(p/'all_pages.json',False,p/'fullcost_knownzero_extra.json',attempts=p/'empty_attempts.json');assert c['total_full_cold_API_CNY']=='19.93'
 write(p/'result.json',{'status':'passed','baseline_quality_gate':True,'physical_union_335_CNY':'19.93','new_API_calls':0})

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
 sub.add_parser('freeze');sub.add_parser('verify')
 s=sub.add_parser('score');s.add_argument('--candidate',required=True);s.add_argument('--out',required=True)
 c=sub.add_parser('cost');c.add_argument('--fallback-pages');c.add_argument('--include-all-b',action='store_true');c.add_argument('--physical-keys');c.add_argument('--attempts');c.add_argument('--out',required=True)
 t=sub.add_parser('selfcheck');t.add_argument('--out',required=True)
 a=p.parse_args()
 if a.action=='freeze':freeze()
 elif a.action=='verify':print(json.dumps({'status':'frozen_inputs_and_legacy_success_unchanged','files':len(verify()['files'])}))
 elif a.action=='score':score(a.candidate,a.out)
 elif a.action=='cost':cost(a.fallback_pages,a.include_all_b,a.out,a.physical_keys,a.attempts)
 elif a.action=='selfcheck':selfcheck(a.out)
