"""Fresh, offline RapidOCR full167 experiment; reference-free inference/routing.

A is raw local text/geometry (unsupported business seals/structure). B pays for
the existing actual standard parser structure/seals/images, and exclusively uses
fresh local lines for body/table text. No historical local outputs are read.
"""
from __future__ import annotations
import argparse, copy, hashlib, json, re, resource, sys, time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'test_run/v2_cost_round7/rapid_hybrid'
DEPS = ROOT / 'test_run/v2_round3/local_models/deps'
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(DEPS))
from ocr_suite import local as L

COHORTS = {
 'original': ('test_materials/page_manifest.json', 'test_run/pipeline_contract.json', 'test_run/request_plan.json'),
 'external': ('test_run/v2_round2/new_materials/page_manifest.json', 'test_run/v2_round2/new_materials/pipeline_contract.json', 'test_run/v2_round2/new_materials/request_plan.json'),
 'holdout': ('test_run/v2_round3/holdout/materials/page_manifest.json', 'test_run/v2_round3/holdout/materials/pipeline_contract.json', 'test_run/v2_round3/holdout/materials/request_plan.json'),
}
RUNTIME = {'dependency_path': str(DEPS), 'model_protocol':str(ROOT/'test_run/v2_round3/local_models/rapid_preregistered.json'),
           'model_protocol_sha256':'44145ab91dbf79bd91f3731f00881dd8c8123e920d1295070c06b6b83b16deed'}
GATE = {
 'version':'conservative_source_only_v1',
 'rules_frozen_before_inference':True,
 'confidence_note':'Uncalibrated recognizer scores are risk signals only; they cannot prove correctness or reuse Baidu probability based no-op guards.',
 'reject_numeric_or_ASCII_identifiers':True,
 'reject_B_tables_images_seals':True,
 'reject_source_metadata_images':True,
 'reject_uncalibrated_min_line_below':0.98,
 'reject_recognized_chars_below':40,
 'reject_clipped_or_small_text':True,
 'unexplained_ink_max_fraction':0.08,
 'fallback_unit':'entire source file; actual source request closure must be union billed, never prorated by visible local text',
 'uses_reference_text_or_legacy_predictions':False,
 'blind_spot_policy':'Scanned/image pages, signatures, numbers and unexplained image ink cannot be accepted on local high confidence alone.'}

def load(p): return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def resolve(manifest_path, value):
 p=Path(value);return p if p.is_absolute() else manifest_path.parent/p
def rows():
 for cohort,(mp,cp,rp) in COHORTS.items():
  manifest_path=ROOT/mp;contract=load(ROOT/cp);segments={s['tag']:s for s in contract['segments']}
  requests=load(ROOT/rp)['requests']
  for p in load(manifest_path):
   yield cohort,p,manifest_path,segments[p['file_id']],requests

def prepare():
 if (OUT/'protocol_before_inference.json').exists():raise ValueError('Fresh experiment output required')
 source_hashes={};inputs=[];frozen={str(Path(__file__).resolve()):sha(__file__),str(ROOT/'ocr_suite/local.py'):sha(ROOT/'ocr_suite/local.py')}
 for cohort,p,mp,sg,requests in rows():
  raster=resolve(mp,p['raster_path']);source=resolve(mp,p['source_path'])
  if str(source) not in source_hashes:source_hashes[str(source)]=sha(source)
  assert sha(raster)==p['raster_sha256']
  if p.get('source_sha256'):assert source_hashes[str(source)]==p['source_sha256']
  inputs.append({'cohort':cohort,'page_id':p['page_id'],'file_id':p['file_id'],
    'source_path':str(source),'source_sha256':source_hashes[str(source)],
    'original_page_number':p.get('original_page_number',p['page_number']),
    'execution_page_number':p['page_number'],'raster_path':str(raster),'raster_sha256':p['raster_sha256'],
    'native_text_nonspace_chars':p.get('native_text_nonspace_chars'), 'image_count':p.get('image_count'),
    'B_normalized_path':sg['orig_b_doc'],'B_normalized_sha256':sha(sg['orig_b_doc'])})
  for path in [mp,ROOT/COHORTS[cohort][1],ROOT/COHORTS[cohort][2],Path(sg['orig_b_doc'])]: frozen[str(path)]=sha(path)
 protocol={'schema':'rapid_full167_frozen_v1','created_utc':datetime.now(timezone.utc).isoformat(),'pages':len(inputs),
  'variant':'default_cpu','runtime':RUNTIME,'model_manifest':load(RUNTIME['model_protocol']),
  'route_A':'fresh RapidOCR text/polygon/uncalibrated score only; no cloud dependencies; no business stamp/table guarantees',
  'route_B':'fresh RapidOCR body/table text only; actual standard B paid geometry/seal/image retained; no B body/table text borrowed',
  'B_cold_API_CNY':8.35,'B_actual_page_units':167,'new_cloud_calls':0,'old_local_results_reused':False,
  'gate':GATE,'inputs':inputs,'frozen_files':frozen,'source_hashes':source_hashes,
  'reference_reads_during_prepare_or_inference':False,'new_human_gold_pages':0,'threads':'single process, intra4 inter1, CPU only'}
 assert len(inputs)==167
 write(OUT/'protocol_before_inference.json',protocol)
 print(json.dumps({'prepared':167,'source_files':len(source_hashes),'code_sha256':sha(__file__)}),flush=True)

def risk_gate(obs, page, page_B):
 import cv2, numpy as np
 reasons=[];blocks=obs['blocks'];texts=''.join(b['txt'] for b in blocks)
 if re.search(r'[0-9A-Za-z]',texts):reasons.append('numbers_or_ASCII_identifiers_require_verification')
 if any(b['type'] in {'table','image','seal'} for b in page_B):reasons.append('B_table_image_or_seal_present')
 if page.get('image_count',0):reasons.append('source_metadata_images_unverified_text_or_signatures')
 if not blocks or min(b['score'] for b in blocks)<GATE['reject_uncalibrated_min_line_below']:reasons.append('low_uncalibrated_line_score')
 if len(L.norm(texts))<40:reasons.append('sparse_or_blank_local_detection')
 width,height=obs['width_px'],obs['height_px']
 boxes=[L.rectangle(b['box']) for b in blocks]
 if any(x0<2 or y0<2 or x1>width-2 or y1>height-2 or y1-y0<12 for x0,y0,x1,y1 in boxes):reasons.append('clipped_or_small_text')
 # Ink is source raster data, independent of OCR confidence/reference text.
 image=cv2.imread(page['_raster_path'],cv2.IMREAD_GRAYSCALE)
 scale=min(1.0,1600/max(image.shape));small=cv2.resize(image,None,fx=scale,fy=scale)
 _,ink=cv2.threshold(small,0,255,cv2.THRESH_BINARY_INV+cv2.THRESH_OTSU)
 covered=np.zeros_like(ink)
 for x0,y0,x1,y1 in boxes:
  x0,y0,x1,y1=[int(v*scale) for v in [x0,y0,x1,y1]]
  cv2.rectangle(covered,(max(0,x0-3),max(0,y0-3)),(x1+3,y1+3),255,-1)
 total=int(np.count_nonzero(ink));unknown=int(np.count_nonzero((ink>0)&(covered==0)))
 fraction=unknown/total if total else 0
 if fraction>GATE['unexplained_ink_max_fraction']:reasons.append('unexplained_source_ink')
 return {'page_acceptance_proven':False,'candidate_allow_without_cloud':not reasons,
  'reasons':reasons,'source_ink_pixels':total,'unexplained_ink_pixels':unknown,'unexplained_ink_fraction':fraction,
  'routing_reads_gold':False,'reference_free':True,'local_scores_calibrated':False,
  'signature_handwriting_verified':False,'risk_absence_is_not_correctness_proof':True}

def run():
 protocol=load(OUT/'protocol_before_inference.json')
 for p,d in protocol['frozen_files'].items():assert sha(p)==d,p
 assert protocol['gate']==GATE
 frozen_inputs={p['page_id']:p for p in protocol['inputs']}
 records={'A':[],'B':[]};predictions={r:{c:{} for c in COHORTS} for r in records};gates=[];start=time.perf_counter()
 for cohort,p,mp,sg,requests in rows():
  pid=p['page_id'];info=frozen_inputs[pid];raster=Path(info['raster_path'])
  if (OUT/'raw'/f'{pid}.json').exists():raise ValueError('Refuse local inference output reuse')
  fresh_start=datetime.now(timezone.utc).isoformat()
  obs=L.recognize_local(raster,'default_cpu',expected_sha256=info['raster_sha256'],runtime=RUNTIME)
  obs.update({'page_id':pid,'source_id':p['file_id'],'cohort':cohort,'source_file_sha256':info['source_sha256'],
    'original_page_number':info['original_page_number'],'execution_page_number':p['page_number'],
    'fresh_inference_started_utc':fresh_start,'inference_reused':False,'source_original':info})
  write(OUT/'raw'/f'{pid}.json',obs)
  local_blocks=obs['blocks'];body='\n'.join(b['txt'] for b in local_blocks)
  pred_A={'sections':[{'section':'body','text':b['txt']} for b in local_blocks],'seal':'','text':body}
  doc=load(sg['orig_b_doc']);page_B=[b for b in doc['blocks'] if b['page']==p['page_number']]
  export=L.export_evidence(obs,source_id=p['file_id'],page_number=p['page_number'],image_path=str(raster),
      source_file_sha256=info['source_sha256'],original_page_number=info['original_page_number'],
      B_doc=doc,B_doc_sha256=info['B_normalized_sha256'])
  pred_B=export['hybrid_rendered_view'];pred_B['seal']='\n'.join(b.get('text','') for b in page_B if b['type']=='seal')
  export.update({'intended_role':'experimental_primary_text_candidate','automatic_business_fact_replacement':False,
    'retained_B_blocks_structure_and_seals':[copy.deepcopy(b) for b in page_B if b['type'] in {'table','image','seal'}]})
  # Retain original actual B fields as provenance; predictor text never fills from them.
  write(OUT/'hybrid_evidence'/f'{pid}.json',export)
  b_requests=[v for v in requests if v['endpoint']=='docparser_standard' and pid in v.get('page_map',{}).values()]
  assert b_requests,pid
  api_ids=[v['request_id'] for v in b_requests]
  source_refs=[{'kind':'source','path':info['source_path'],'sha256':info['source_sha256'],'original_page_number':info['original_page_number']},
    {'kind':'canonical_raster','path':str(raster),'sha256':info['raster_sha256']},
    {'kind':'fresh_local_observation','path':str(OUT/'raw'/f'{pid}.json'),'sha256':sha(OUT/'raw'/f'{pid}.json')}]
  common={'page_id':pid,'document_id':p['file_id'],'cohort':cohort,'page_number':info['original_page_number'],
   'execution_page_number':p['page_number'],'local_latency_ms':obs['wall_seconds_including_first_model_load']*1000,
   'fields':{'status':'unsupported_semantic_field_extraction','items':[]},'line_scores_calibrated':False,
   'regions':export['text_blocks'],'confidence':None,'new_API_calls':0}
  records['A'].append({**common,'route':'A_fresh_rapid_local_only','text':body,'sections':pred_A['sections'],
    'tables':None,'seal':None,'seals':None,'images':{'status':'source_raster_retained_only','items':[]},
    'capabilities':{'structure':'unsupported','tables':'unsupported','seals':'unsupported','fields':'unsupported','source_provenance':'supported'},
    'warnings':['Raw local includes any detected stamp text; it has no verified body/seal partition. Body scoring is scope mismatch diagnostic.'],
    'source_refs':source_refs,'api_request_ids':[]})
  records['B'].append({**common,'route':'B_paid_structure_local_only_main_text','text':pred_B['text'],
    'sections':pred_B['sections'],'tables':export['tables'],'seal':pred_B['seal'],
    'capabilities':{'structure':'retained_baseline','tables':'supported','seals':'retained_baseline','fields':'unsupported','source_provenance':'supported'},
    'seals':[copy.deepcopy(b) for b in page_B if b['type']=='seal'],
    'images':{'status':'retained_actual_paid_B','items':[copy.deepcopy(b) for b in page_B if b['type']=='image']},
    'source_refs':source_refs+[{'kind':'actual_paid_B_normalized','path':sg['orig_b_doc'],'sha256':info['B_normalized_sha256'],'request_ids':api_ids}],
    'api_request_ids':api_ids,'hybrid_ownership_audit':export['hybrid_ownership_audit'],'B_body_or_table_text_borrowed':False})
  predictions['A'][cohort][pid]=pred_A;predictions['B'][cohort][pid]=pred_B
  gate=risk_gate(obs,{**p,'_raster_path':str(raster)},page_B)
  gates.append({'cohort':cohort,'page_id':pid,'file_id':p['file_id'],**gate})
  write(OUT/'gate_pages_partial.json',gates)
  print(json.dumps({'done':len(gates),'page_id':pid,'lines':len(local_blocks),'seconds':round(common['local_latency_ms']/1000,3),'risk':gate['reasons']},ensure_ascii=False),flush=True)
 for route in records:
  with (OUT/f'candidate_{route}.jsonl').open('w',encoding='utf-8') as stream:
   for r in records[route]:stream.write(json.dumps(r,ensure_ascii=False)+'\n')
  for cohort,pages in predictions[route].items():write(OUT/route/cohort/'prediction.json',{'version':route+'_rapid_fresh167','pages':pages,'new_API_calls':0})
 fallback_sources={(g['cohort'],g['file_id']) for g in gates if not g['candidate_allow_without_cloud']}
 closure=[{'cohort':g['cohort'],'page_id':g['page_id'],'file_id':g['file_id'],'triggered_own_risk':not g['candidate_allow_without_cloud']}
  for g in gates if (g['cohort'],g['file_id']) in fallback_sources]
 plan={'schema':'source_only_local_fallback_plan_v1','gate':GATE,'gate_pages':gates,'fallback_page_ids':closure,
  'fallback_source_files':[{'cohort':c,'file_id':f} for c,f in sorted(fallback_sources)],
  'execution_status':'source_only_counterfactual_schedule_pending_actual_1_2_dependency_closure',
  'B_full167_cold_CNY':8.35,'fallback_billing':'union actual physical source keys, no partial text discounts; B shared once',
  'P2_used_as_free_anchor':False,'new_cloud_calls':0,'not_a_quality_certification':True}
 write(OUT/'fallback_plan_before_scoring.json',plan)
 report={'status':'completed','fresh_local_pages':len(gates),'observations_reused':0,'new_API_calls':0,
  'wall_seconds':time.perf_counter()-start,'peak_process_RSS_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
  'gate_page_risk_count':sum(not g['candidate_allow_without_cloud'] for g in gates),
  'gate_whole_source_closure_pages':len(closure),'fallback_source_files':len(fallback_sources),
  'candidate_A_pages':len(records['A']),'candidate_B_pages':len(records['B']),
  'A_whole_system_replacement_eligible':False,'B_text_borrowed':False,
  'all_local_characters_conserved_outside_explicit_B_seal_partition':all(r['hybrid_ownership_audit']['local_characters_conserved'] for r in records['B']),
  'protocol_sha256':sha(OUT/'protocol_before_inference.json'),'candidate_files':{str(OUT/f'candidate_{r}.jsonl'):sha(OUT/f'candidate_{r}.jsonl') for r in records}}
 for p,d in protocol['frozen_files'].items():assert sha(p)==d,p
 for p,d in protocol['source_hashes'].items():assert sha(p)==d,p
 report['source_code_models_inputs_unchanged']=True
 write(OUT/'run_report.json',report)
 print(json.dumps(report,ensure_ascii=False),flush=True)

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('action',choices=['prepare','run']);a=parser.parse_args()
 prepare() if a.action=='prepare' else run()
