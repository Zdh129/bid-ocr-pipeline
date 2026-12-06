"""Fresh original-image Rapid observations for the frozen dual-local branch."""
from __future__ import annotations
import argparse,hashlib,json,resource,sys,time
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_dual_support_v1'
sys.path[:0]=[str(ROOT),str(ROOT/'test_run/v2_round3/local_models/deps')]
from ocr_suite import local as L
SOURCE=ROOT/'test_run/v2_cost_round7/source_input_manifest.json'
MODEL=ROOT/'test_run/v2_round3/local_models/rapid_preregistered.json'
RUNTIME={'dependency_path':str(ROOT/'test_run/v2_round3/local_models/deps'),'model_protocol':str(MODEL),'model_protocol_sha256':'44145ab91dbf79bd91f3731f00881dd8c8123e920d1295070c06b6b83b16deed'}
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def ref(p):return {'path':str(Path(p).resolve()),'sha256':sha(p)}
def write(p,x):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x',encoding='utf8')as f:json.dump(x,f,ensure_ascii=False,indent=2)
def prepare():
 inputs=read(SOURCE)['pages'];assert len(inputs)==167
 for p in inputs:assert sha(p['image_path'])==p['image_sha256'] and sha(p['source_path'])==p['source_sha256']
 write(OUT/'rapid_protocol_before_inference.json',{'created_utc':datetime.now(timezone.utc).isoformat(),'code_ref':ref(__file__),'source_manifest_ref':ref(SOURCE),'model_ref':ref(MODEL),'local_implementation_ref':ref(ROOT/'ocr_suite/local.py'),'correction_protocol_ref':ref(OUT/'protocol_before_correction.json'),'inputs':inputs,'variant':'default_cpu','single_process':True,'threads':'intra4 inter1','old_local_outputs_reused':False,'new_API_calls':0,'network_calls':0,'timing_note':'Fresh Rapid stage only; concurrent Vision and GLM jobs may share hardware. Not exclusive-machine or full pipeline latency.'})
def run():
 protocol=read(OUT/'rapid_protocol_before_inference.json')
 for k in ['code_ref','source_manifest_ref','model_ref','local_implementation_ref','correction_protocol_ref']:
  r=protocol[k];assert sha(r['path'])==r['sha256']
 start=time.perf_counter();utc=datetime.now(timezone.utc).isoformat();rows=[]
 for p in protocol['inputs']:
  path=OUT/'fresh_rapid_raw'/f'{p["page_id"]}.json'
  assert not path.exists()
  obs=L.recognize_local(Path(p['image_path']),'default_cpu',expected_sha256=p['image_sha256'],runtime=RUNTIME)
  obs.update({'cohort':p['cohort'],'page_id':p['page_id'],'document_id':p['file_id'],'source_original':p,'fresh_inference_reused':False})
  write(path,obs);rows.append({'cohort':p['cohort'],'page_id':p['page_id'],'document_id':p['file_id'],'source_image_sha256':p['image_sha256'],'raw_ref':ref(path),'local_latency_ms':obs['wall_seconds_including_first_model_load']*1000})
  print(json.dumps({'pages':len(rows),'page_id':p['page_id'],'seconds':obs['wall_seconds_including_first_model_load']},ensure_ascii=False),flush=True)
 with(OUT/'fresh_rapid_observations.jsonl').open('x',encoding='utf8')as f:
  for r in rows:f.write(json.dumps(r,ensure_ascii=False)+'\n')
 report={'status':'fresh167_original_Rapid_complete','started_utc':utc,'ended_utc':datetime.now(timezone.utc).isoformat(),'pages':len(rows),'wall_seconds':time.perf_counter()-start,'sum_page_seconds':sum(r['local_latency_ms']for r in rows)/1000,'peak_process_RSS_bytes_macOS':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'old_local_output_reuse':0,'new_API_calls':0,'network_calls':0,'output_ref':ref(OUT/'fresh_rapid_observations.jsonl'),'timing_scope':protocol['timing_note']}
 write(OUT/'fresh_rapid_stage_report.json',report);print(json.dumps(report,ensure_ascii=False),flush=True)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['prepare','run']);a=p.parse_args();prepare()if a.action=='prepare'else run()
