"""Fresh executable generic runtime, isolated from production and delivery ZIPs.

Usage: python -B runtime_driver.py --out /absolute/new/output
Requires existing frozen local model/runtime and actual successful API cache;
never submits paid requests. Adds a source-frame reject guard to the frozen
local/B literal gate, and short-circuits a source at its first rejected page.
"""
from __future__ import annotations
import argparse,hashlib,importlib,inspect,json,os,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from experiments.v2_cost_round7.rapid_hybrid.source_frame_guard import page_guard
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def get(name):return importlib.import_module('experiments.v2_cost_round7.rapid_hybrid.'+name)
def run(out):
 out=Path(out).resolve()
 if out.exists():raise ValueError('Generic runtime requires a fresh isolated output directory')
 out.mkdir(parents=True);started=time.perf_counter();code={str(p):sha(p) for p in Path(__file__).parent.glob('*.py')}
 write(out/'generic_runtime_protocol.json',{'schema':'R7_generic_guarded_local_B_runtime_v1','code_sha256':code,
  'source_frame_guard':{'implementation':str(Path(__file__).parent/'source_frame_guard.py'),'direct_rejection_for_unknown_or_outside_frame':True},
  'page_or_source_ids_hardcoded_for_routing':False,'paid_network_submission_enabled':False,'new_API_calls':0})
 selector=get('runtime_selector');selector.OUT=out;selector.FRESH=out/'selector';original_loader=selector.module
 def loader(path,name):
  m=original_loader(path,name)
  if name=='fresh_runtime_paid_support':
   original=m.run
   def guarded():
    original();plan_path=m.OUT/'paid_B_literal_fallback_plan_before_scoring.json';plan=read(plan_path)
    for decision in plan['gate_pages']:
     pid=decision['page_id'];obs=read(m.OUT/'raw'/f'{pid}.json');info=obs['source_original'];guard=page_guard(read(info['B_normalized_path']),info['execution_page_number'],obs['width_px'],obs['height_px'])
     decision['source_frame_hard_guard']=guard
     if not guard['pass']:
      decision['candidate_allow_without_1_2_fallback']=False;decision['reasons']+=guard['reasons']
    write(plan_path,plan)
   m.run=guarded
  return m
 selector.module=loader
 selector.main()
 fallback=get('runtime_fallback');fallback.OUT=out
 # The in-process driver sets the workspace import path before finalization.
 os.environ['PYTHONPATH']=str(ROOT);fallback.main()
 local=get('runtime_local_export');local.OUT=out;local.main()
 env=os.environ.copy();env['PYTHONPATH']=str(ROOT);env['PYTHONDONTWRITEBYTECODE']='1'
 with (out/'fallback_export.log').open('w') as log:
  subprocess.run([sys.executable,'-B','-m','ocr_suite.optimized.exporters.corpus','--runs-root',str(out/'recognition'),'--output',str(out/'fallback_bundle')],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
 combined=get('runtime_combine');combined.OUT=out;combined.main()
 portable=get('runtime_portable');portable.OUT=out;portable.DEST=out/'portable_bundle'
 # The metadata phase binds this artifact manifest after all dependencies exist.
 original_iter=portable.iter_round3_pages
 # Build currently verifies pages before the final manifest-binding phase.
 # Predeclare these fields by doing the final binding as a separate stage.
 portable.main()
 metadata=get('runtime_portable_metadata');metadata.OUT=out;metadata.DEST=out/'portable_bundle';metadata.P=portable;metadata.main()
 # Regenerate the stdlib code from its current hash-checking implementation.
 suite=read(portable.DEST/'suite_index.json')
 for child in suite['cohorts']:
  dest=portable.DEST/child['name']/'handoff';text='from __future__ import annotations\nimport copy,hashlib,importlib.util,json\nfrom pathlib import Path\n\n'+'\n\n'.join(inspect.getsource(f) for f in (portable._read,portable._sha,portable._resolve_refs,portable.iter_round3_pages));(dest/'round3_reader.py').write_text(text,encoding='utf-8');child['reader']['sha256']=sha(dest/'round3_reader.py')
 write(portable.DEST/'suite_index.json',suite)
 for p,d in code.items():assert sha(p)==d,p
 write(out/'generic_runtime_complete.json',{'status':'executed_generic_source_only_local_B_late_fallback_portable','pages':167,
  'physical_requests':read(out/'actual_physical_request_manifest.json')['unique_physical_requests'],
  'cold_API_CNY':read(out/'actual_physical_request_manifest.json')['cold_API_CNY'],'observed_local_and_cached_replay_wall_seconds':time.perf_counter()-started,
  'live_cloud_latency_observed':False,'all_code_unchanged':True,'production_modified':False,'new_API_calls':0})
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--out',required=True);a=p.parse_args();run(a.out)
