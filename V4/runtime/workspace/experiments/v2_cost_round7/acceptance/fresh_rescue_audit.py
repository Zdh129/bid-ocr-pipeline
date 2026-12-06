#!/usr/bin/env python3
"""Verify fresh post-D rescue sources, counters and same167 semantic output.
Fresh intermediate reference paths/hashes may change; source hashes may not.
"""
import argparse,hashlib,json,re,unicodedata
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def rows(p):return {r['page_id']:r for r in map(json.loads,Path(p).read_text().splitlines())}
def crit(s):return Counter(re.findall(r'[A-Za-z][A-Za-z0-9_.:/+\-]*|\d{2,}',unicodedata.normalize('NFKC',s)))
def run(folder,reference,out):
 root=Path(folder).resolve();proto=read(root/'driver_protocol_before_preselection.json');pre=read(root/'stages/source_preselection_before_local.json');gate=read(root/'stages/selection_before_scoring.json');done=read(root/'fresh_rescue_driver_complete.json');baseline=read(ROOT/'test_run/v2_cost_round7/acceptance/baseline_pages.json');old=rows(reference);candidate=root/'overlay/runtime_candidate.jsonl';new=rows(candidate);checked={}
 def sem(v):
  if isinstance(v,dict):
   ref='path'in v and 'sha256'in v
   if ref and Path(v['path']).is_absolute():assert Path(v['path']).is_file() and sha(v['path'])==v['sha256'];checked[v['path']]=v['sha256']
   return {k:sem(x) for k,x in v.items() if not(ref and k in ('path','sha256'))}
  return [sem(x) for x in v] if isinstance(v,list) else v
 for p,h in proto['code_sha256'].items():assert sha(p)==h,p
 assert set(new)==set(old)==set(baseline)
 for pid,row in new.items():
  before=old[pid]
  assert row['text']==before['text'] and row['seal']==before['seal'],pid
  assert [(s['section'],s['text'])for s in row['sections']]==[(s['section'],s['text'])for s in before['sections']],pid
  a=read(row['handoff_page_ref']['path'])['handoff'];b=read(before['handoff_page_ref']['path'])['handoff']
  for key in ('source','source_page','canonical_image','project_binding','generation_pagination'):assert a[key]==b[key],(pid,key)
  for key in ('table_lineage','final_output'):assert sem(a[key])==sem(b[key]),(pid,key)
 rawref=pre['raw_B_candidate_ref'];assert sha(rawref['path'])==rawref['sha256'];rawB=rows(rawref['path']);vision=rows(root/'fresh_Vision/fresh_local_observations.jsonl');audit=[]
 for p in pre['selected_pages']:
  pid=p['page_id'];assert sha(p['image_path'])==p['image_sha256']==baseline[pid]['raster_ref']['sha256'];d=next(x for x in gate['decisions']if x['page_id']==pid);ref=d['fresh_Rapid_ref'];assert sha(ref['path'])==ref['sha256'];rapid=read(ref['path']);v=vision[pid];assert rapid['image_sha256']==p['image_sha256'] and rapid['fresh_inference'] and not rapid['inference_reused'];assert v['source_image_sha256']==p['image_sha256'] and v['old_local_text_reads']==0
  wanted=crit(rawB[pid]['text']);mr=wanted-crit('\n'.join(x['txt']for x in rapid['blocks']));mv=wanted-crit(v['text']);assert dict(mr)==d['missing_critical_in_Rapid'] and dict(mv)==d['missing_critical_in_Vision'];assert d['use_raw_B_body']==(not mr and not mv);audit.append({'page_id':pid,'fresh_source_SHA_verified':True,'missing_Rapid':dict(mr),'missing_Vision':dict(mv),'accepted':not mr and not mv})
 selected=[r['page_id']for r in audit if r['accepted']];assert selected==gate['selected_page_ids'];assert len(audit)==done['preselected_local_pages'];assert done['complete_fresh_D_plus_rescue_cold_total_seconds']is None and done['live_cloud_latency_observed']is False
 value={'status':'passed_independent_fresh_local_sources_critical_gate_and_same167_semantics','candidate_ref':{'path':str(candidate),'sha256':sha(candidate)},'reference_scored_candidate':{'path':str(Path(reference).resolve()),'sha256':sha(reference)},'fresh_gate_recomputed':audit,'selected_pages':selected,'same167_body_section_order_text_seals_table_topology_geometry_mapping_and_final_output_semantics':True,'reference_relocation_note':'Only intermediate path/hash reference pairs are excluded from semantic comparison after verifying their real files. Original source/page/canonical image/project/pagination fields remain exactly equal.','verified_reference_files':checked,'D_cached_replay_stage_seconds':396.6622670419747,'rescue_only_observed_wall_seconds':done['rescue_stage_observed_wall_seconds'],'stage_timings':done['stage_timings'],'complete_fresh_cold_total_seconds':None,'live_cloud_latency_observed':False,'API_CNY':done['cold_API_CNY'],'physical_requests':done['physical_request_count'],'local_compute_CNY':None,'human_gold_pages':0,'new_API_calls':0}
 with Path(out).open('x')as f:json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n')
 print(json.dumps({k:value[k]for k in ('status','selected_pages','rescue_only_observed_wall_seconds','complete_fresh_cold_total_seconds','API_CNY')}));return value
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--run',required=True);p.add_argument('--reference',required=True);p.add_argument('--out',required=True);a=p.parse_args();run(a.run,a.reference,a.out)
