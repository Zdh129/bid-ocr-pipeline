"""Late execution of unchanged 1.2 workers for dynamically rejected sources.

Only after selector decisions are hash-frozen are target API receipts allowed.
Every child read is logged by an isolated sitecustomize audit; historical final
predictions, references and uncharged physical responses are forbidden.
"""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import copy,hashlib,json,os,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/runtime_v1'
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def link(src,dst):
 dst=Path(dst);dst.parent.mkdir(parents=True,exist_ok=True)
 if not dst.exists():dst.symlink_to(Path(src).resolve())

AUDIT_CODE='''import builtins,io,json,os,sys\nfrom pathlib import Path\nroot=Path(os.environ['R7_RUNTIME_ROOT']).resolve()\nallowed=set(json.loads(os.environ['R7_ALLOWED_RESPONSE_KEYS']))\nob,oi=builtins.open,io.open\nlog=ob(root/'fallback_access_logs'/('pid_'+str(os.getpid())+'.jsonl'),'a',encoding='utf-8')\ndef check(path,mode):\n if not isinstance(path,(str,bytes,Path)) or any(c in str(mode) for c in 'wax+'):return\n p=Path(path).resolve();s=str(p)\n bad=(p.name=='prediction.json' and not p.is_relative_to(root/'recognition')) or any(t in s for t in ['/test_run/reference/','/fullpage_reference/','/blind_reference/','/test_run/scores/','/acceptance/baseline_pages.json','keyfields_'])\n if '/collection/responses/' in s and p.stem not in allowed:bad=True\n log.write(json.dumps({'stage':'late_fallback','pid':os.getpid(),'argv':sys.argv,'path':s,'mode':str(mode),'allowed':not bad},ensure_ascii=False)+'\\n');log.flush()\n if bad:raise RuntimeError('Uncharged or historical outcome read forbidden: '+s)\ndef a(p,m='r',*x,**k):check(p,m);return ob(p,m,*x,**k)\ndef b(p,m='r',*x,**k):check(p,m);return oi(p,m,*x,**k)\nbuiltins.open,io.open=a,b\n'''

def main():
 done=read(OUT/'selector_completion.json');dp=OUT/'selector_decisions_before_fallback.json';assert sha(dp)==done['decision_file']['sha256'];decisions=read(dp)
 fallback={r['page_id'] for r in decisions['fallback_page_ids']};physical=read(ROOT/'test_run/v2_cost_round7/acceptance/physical_requests.json')
 expected={k:r for k,r in physical.items() if set(r['page_ids'])&fallback or r['endpoint']=='docparser_standard'}
 start=time.perf_counter();configs=[];hook=OUT/'audit_hook';hook.mkdir(parents=True);(OUT/'fallback_access_logs').mkdir()
 (hook/'sitecustomize.py').write_text(AUDIT_CODE,encoding='utf-8')
 protocol={'schema':'late_fallback_actual_1_2_runtime_v1','selector_decision':{'path':str(dp),'sha256':sha(dp)},
   'expected_physical_keys':sorted(expected),'expected_CNY':sum(r['fee_fen'] for r in expected.values())/100,
   'fallback_pages':len(fallback),'historical_final_predictions_forbidden':True,'code_sha256':sha(__file__),
   'audit_hook_sha256':sha(hook/'sitecustomize.py'),'new_API_calls':0}
 write(OUT/'fallback_protocol_before_receipts.json',protocol)
 for cohort in ['original','external','holdout']:
  cfg=read(ROOT/f'test_run/v2_cost_round6/promotion_draft/public_cli_full167_v1/recognition_configs/{cohort}.json');old=read(cfg['contract']);mp=Path(old['manifest_path']);rows=[r for r in read(mp) if r['page_id'] in fallback]
  view=OUT/'fallback_inputs'/cohort;mat=view/'materials';write(mat/'page_manifest.json',rows);write(mat/'inventory.json',read(mp.parent/'inventory.json'))
  for p in mp.parent.iterdir():
   if p.name not in {'page_manifest.json','inventory.json','source_extraction.json'} and (p.is_dir() or p.name in {'fonts.conf','reconvert_word.py'}):link(p,mat/p.name)
  rp=ROOT/'test_run/runtime_packages.txt'
  if rp.exists():link(rp,view/'test_run/runtime_packages.txt')
  if (mp.parent/'source_extraction.json').is_file():
   ex=read(mp.parent/'source_extraction.json');ex['manifest_sha256']=sha(mat/'page_manifest.json');ex['pages']=[r for r in ex['pages'] if r['page_id'] in fallback];write(mat/'source_extraction.json',ex)
  contract=copy.deepcopy(old);contract['segments']=[s for s in old['segments'] if any(pid in fallback for pid in s['page_map'].values())]
  if any(any(pid not in fallback for pid in s['page_map'].values()) for s in contract['segments']):raise ValueError('Fallback must preserve complete configured source groups')
  contract.update(manifest_path=str(mat/'page_manifest.json'),manifest_sha256=sha(mat/'page_manifest.json'));write(view/'contract.json',contract)
  cfg.update(contract=str(view/'contract.json'),out=str(OUT/'recognition'/cohort),subprocess_cwd=str(OUT/'isolated_cwd'),workers=1)
  write(OUT/'fallback_configs'/f'{cohort}.json',cfg);configs.append((cohort,OUT/'fallback_configs'/f'{cohort}.json'))
 (OUT/'isolated_cwd').mkdir()
 env=os.environ.copy();env.update(PYTHONPATH=str(hook)+os.pathsep+str(ROOT),PYTHONDONTWRITEBYTECODE='1',R7_RUNTIME_ROOT=str(OUT),
  R7_ALLOWED_RESPONSE_KEYS=json.dumps(sorted(expected)),OPENBLAS_NUM_THREADS='4',OMP_NUM_THREADS='4',VECLIB_MAXIMUM_THREADS='4')
 def one(item):
  name,path=item
  with (OUT/f'{name}_late_fallback.log').open('w') as log:
   result=subprocess.run([sys.executable,'-B','-m','ocr_suite.optimized.workflow','run','--config',str(path)],cwd=OUT/'isolated_cwd',env=env,stdout=log,stderr=subprocess.STDOUT)
  if result.returncode:raise RuntimeError(str(OUT/f'{name}_late_fallback.log'))
  return name
 with ThreadPoolExecutor(max_workers=3) as pool:completed=list(pool.map(one,configs))
 assert sha(dp)==done['decision_file']['sha256']
 from ocr_suite.core import u_gate as G
 from ocr_suite.core.request_cache import LedgerReceiptCache
 known={r['request_id']:r for _,path in configs for field in ['request_plan','supplemental_plan','u_plan','coverage_plan','vertical_plan'] for r in G.load_request_plan(read(path)[field])}
 selected={r['physical_key'] for r in decisions['paid_B_receipts']}
 for cohort in completed:selected.update(read(OUT/'recognition'/cohort/'coverage/request_schedule.json')['request_key_sha256s'])
 if selected!=set(expected):raise ValueError('Dynamic actual request schedule differs from expected union; must re-account:'+str(selected^set(expected)))
 cache=LedgerReceiptCache(ROOT/'test_run/collection');actual=[]
 bykey={G.identity(r)[0]:r for r in known.values()}
 for key in sorted(selected):
  req=bykey[key];cache.get_request(req,verify_input=True);receipt=ROOT/'test_run/collection/responses'/f'{key}.json'
  actual.append({'physical_key':key,'request_id':req['request_id'],'endpoint':req['endpoint'],'params':req.get('params',{}),'kind':req['kind'],
   'input_sha256':req['input_sha256'],'input_ref':{'path':req.get('pdf_path') if req['kind']=='docparser' else req['image_path'],'sha256':req['input_sha256']},
   'receipt_ref':{'path':str(receipt),'sha256':sha(receipt)},'billable_units':req.get('page_count',1) if req['kind']=='docparser' else 1,
   'fee_fen':G.price_fen(req),'page_ids':physical[key]['page_ids']})
 write(OUT/'actual_physical_request_manifest.json',{'schema':'R7_dynamic_actual_physical_union_v1','requests':actual,'unique_physical_requests':len(actual),
   'cold_API_CNY':sum(r['fee_fen'] for r in actual)/100,'selector_decision_sha256':sha(dp),'all_actual_receipts_verified':True,'new_API_calls':0})
 violations=[];reads=set()
 for p in (OUT/'fallback_access_logs').glob('*.jsonl'):
  for line in p.read_text().splitlines():
   r=json.loads(line)
   if not r['allowed']:violations.append(r)
   if '/collection/responses/' in r['path']:reads.add(Path(r['path']).stem)
 assert not violations
 write(OUT/'fallback_completion.json',{'status':'fresh_dynamic_late_fallback_completed','cohorts':completed,'fallback_pages':len(fallback),
  'actual_union_keys':len(actual),'cold_API_CNY':sum(r['fee_fen'] for r in actual)/100,'fallback_wall_seconds':time.perf_counter()-start,
  'new_API_calls':0,'historical_final_reads':0,'read_unpaid_response_keys':sorted(reads-set(expected)),
  'selector_decision_unchanged':True,'actual_manifest_sha256':sha(OUT/'actual_physical_request_manifest.json')})
 print(json.dumps(read(OUT/'fallback_completion.json'),ensure_ascii=False))

if __name__=='__main__':main()
