"""Generic fresh, demand-driven dual-local rescue stage after an existing D run.

This reports separate stage times. It never labels them as a complete fresh
D+rescue cold/cloud wall time, and never submits a paid request.
"""
from __future__ import annotations
import argparse,hashlib,importlib,json,os,resource,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def run(base,out):
 base=Path(base).resolve();out=Path(out).resolve()
 if out.exists():raise ValueError('Fresh rescue stage output required')
 out.mkdir(parents=True);os.environ.update(OPENBLAS_NUM_THREADS='4',OMP_NUM_THREADS='4',VECLIB_MAXIMUM_THREADS='4');started=time.perf_counter()
 S=importlib.import_module('experiments.v2_cost_round7.rapid_hybrid.rescue_fresh');V=importlib.import_module('experiments.v2_cost_round7.apple_vision.fresh_rescue_Vision');O=importlib.import_module('experiments.v2_cost_round7.rapid_hybrid.runtime_overlay')
 code={str(Path(m.__file__).resolve()):sha(m.__file__) for m in [S,V,O]};code[str(Path(__file__).resolve())]=sha(__file__)
 write(out/'driver_protocol_before_preselection.json',{'schema':'generic_fresh_rescue_stage_driver_v1','base_D_run_report':{'path':str(base/'generic_runtime_complete.json'),'sha256':sha(base/'generic_runtime_complete.json')},
  'code_sha256':code,'fixed_recognizer_parameters':'frozen Rapid default CPU and Vision accurate3 original-resolution no language correction',
  'source_page_ids_hardcoded':False,'no_complete_fresh_D_plus_rescue_total_claimed':True,'new_API_calls':0})
 stage=out/'stages';timing={};beg=time.perf_counter();S.preselect(stage,base);timing['source_only_preselection_seconds']=time.perf_counter()-beg
 beg=time.perf_counter();S.rapid(stage);timing['fresh_Rapid_seconds']=time.perf_counter()-beg;timing['Rapid_parent_peak_RSS_bytes_macOS']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
 V.OUT=out/'fresh_Vision';V.SELECTION=stage/'source_preselection_before_local.json';beg=time.perf_counter();V.prepare();V.run();timing['fresh_Vision_prepare_and_inference_seconds']=time.perf_counter()-beg
 vision=V.OUT/'fresh_local_observations.jsonl';vision_rows={r['page_id']:r for r in [json.loads(s) for s in vision.read_text().splitlines() if s]};plan=read(stage/'source_preselection_before_local.json')
 assert set(vision_rows)=={r['page_id'] for r in plan['selected_pages']}
 for p in plan['selected_pages']:
  r=vision_rows[p['page_id']];assert r['source_image_sha256']==p['image_sha256'] and r['old_local_text_reads']==0
  for ref in r['source_refs']:assert sha(ref['path'])==ref['sha256']
  rapid=read(stage/'fresh_Rapid'/f"{p['page_id']}.json");assert rapid['image_sha256']==p['image_sha256'] and rapid['fresh_inference'] and not rapid['inference_reused']
 beg=time.perf_counter();S.gate(stage,vision);timing['fresh_critical_literal_gate_seconds']=time.perf_counter()-beg
 beg=time.perf_counter();S.formal(stage);timing['formal_export_seconds']=time.perf_counter()-beg
 selected=read(stage/'selection_before_scoring.json')['selected_page_ids'];cores=[stage/'formal_pages'/f'{pid}.json' for pid in selected]
 beg=time.perf_counter();bundle=O.build(base,out/'overlay',cores);timing['portable_overlay_and_readback_seconds']=time.perf_counter()-beg
 for p,d in code.items():assert sha(p)==d,p
 report={'status':'fresh_demand_driven_dual_local_rescue_completed','preselected_local_pages':len(plan['selected_pages']),'fresh_gate_selected_pages':selected,
  'stage_timings':timing,'rescue_stage_observed_wall_seconds':time.perf_counter()-started,'base_D_timing_is_separate':True,
  'complete_fresh_D_plus_rescue_cold_total_seconds':None,'live_cloud_latency_observed':False,
  'Rapid_fresh_report':str(stage/'fresh_Rapid_report.json'),'Vision_fresh_report':str(V.OUT/'fresh_stage_report.json'),
  'portable_bundle':str(bundle),'physical_request_count':read(out/'overlay/actual_physical_request_manifest.json')['unique_physical_requests'],
  'cold_API_CNY':read(out/'overlay/actual_physical_request_manifest.json')['cold_API_CNY'],'local_compute_CNY':None,'new_API_calls':0,
  'all_frozen_codes_unchanged':True,'production_modified':False,'human_gold_pages':0}
 write(out/'fresh_rescue_driver_complete.json',report);print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--base-runtime',required=True);p.add_argument('--out',required=True);a=p.parse_args();run(a.base_runtime,a.out)
