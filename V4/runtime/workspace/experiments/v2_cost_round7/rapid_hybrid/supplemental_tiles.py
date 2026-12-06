"""Frozen refinement: read each R ROI independently to avoid montage shrink.

All original source decisions stay auditable. This new selector never reads a
supplemental cloud payload/final/gold, and all paid P2 anchors stay charged.
"""
from __future__ import annotations
import argparse,copy,hashlib,json,sys,time,unicodedata
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'test_run/v2_round3/local_models/deps'))
from ocr_suite import local as L
OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid';BASE=OUT/'supplemental_pruning';WORK=OUT/'supplemental_pruning_tiles'
RULES={'version':'fresh_R_ROI_tiles_paid_P2_exact_literal_v1','scope':'generic direct single-request R source montages among frozen63 eligible supplements',
 'refinement_reason':'A tall montage is internally downscaled before detection; identify each original frozen ROI independently',
 'model_variant':'higher_resolution_cpu','text':'NFC whitespace-only removal, preserve glyph/case/punctuation; every ROI entire sequence equals paid P2main entire same-source ROI',
 'safety':'nonempty both; every local line>=98pct inside tile; no cross-boundary P2word; no paid B image/seal intersection; every ROI passes or retain whole request',
 'other_supplements':'coverage, vertical and all cross-page parent requests retained whole',
 'confidence':'uncalibrated line score not probability and never proof of correctness',
 'response_reads':'paid P2main only, all anchors fully counted; zero supplemental targets/final/gold in selector',
 'quality_admission':False,'new_API_calls':0}

def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def norm(s):return ''.join(c for c in unicodedata.normalize('NFC',s) if not c.isspace())
def freeze():
 p=WORK/'rules_before_selection.json'
 if p.exists():raise ValueError('Fresh freeze required')
 write(p,{'created_utc':datetime.now(timezone.utc).isoformat(),'rules':RULES,'code_sha256':sha(__file__),
  'base_source_plan':{'path':str(BASE/'pruning_plan_before_quality.json'),'sha256':sha(BASE/'pruning_plan_before_quality.json')},
  'quality_scores_used_for_rule':False})
 print(json.dumps({'frozen':str(p)}))

def run():
 import cv2
 frozen=read(WORK/'rules_before_selection.json');assert frozen['rules']==RULES and sha(__file__)==frozen['code_sha256']
 assert sha(frozen['base_source_plan']['path'])==frozen['base_source_plan']['sha256']
 plan=copy.deepcopy(read(frozen['base_source_plan']['path']));physical=read(ROOT/'test_run/v2_cost_round7/acceptance/physical_requests.json')
 runtime=read(OUT/'protocol_before_inference.json')['runtime'];decisions=[];omitted=[];count=0;beg=time.perf_counter()
 for p in sorted((BASE/'decisions').glob('*reread.json')):
  old=read(p)
  if not old['ROI_checks']:continue
  rid=old['request_id'];source_obs=read(BASE/'fresh_local_montage'/f'{rid}.json')
  # This field is source metadata, not an old local text decision.
  image_path=source_obs.get('source_montage_path')
  if not image_path:
   cohort=old['cohort'];cfg=read(ROOT/f'test_run/v2_cost_round6/promotion_draft/public_cli_full167_v1/recognition_configs/{cohort}.json')
   req=next(r for r in read(cfg['supplemental_plan'])['requests'] if r['request_id']==rid);image_path=req['canonical_image_path']
  assert sha(image_path)==source_obs['source_montage_sha256'];image=cv2.imread(image_path);checks=[]
  for roi in old['ROI_checks']:
   idx=roi['ROI_index'];x0,y0,x1,y1=map(int,roi['dst_montage_px']);tile=image[y0:y1,x0:x1].copy();path=WORK/'tiles'/f'{rid}_roi{idx:03d}.png';path.parent.mkdir(parents=True,exist_ok=True);assert cv2.imwrite(str(path),tile)
   obs=L.recognize_local(path,'higher_resolution_cpu',expected_sha256=sha(path),runtime=runtime);count+=1
   obs.update({'source_montage':{'path':image_path,'sha256':source_obs['source_montage_sha256']},'original_dst_bbox_px':roi['dst_montage_px'],
    'source_page_roi_P2_px':roi['src_P2_px'],'paid_P2_anchor_key':source_obs['paid_P2_anchor_key'],'local_crop_inference_fresh':True,'new_API_calls':0})
   op=WORK/'raw_tiles'/f'{rid}_roi{idx:03d}.json';write(op,obs)
   blocks=sorted(obs['blocks'],key=lambda b:(L.rectangle(b['box'])[1],L.rectangle(b['box'])[0]));lt=''.join(b['txt'] for b in blocks);pt=roi['paid_P2_text'];bad=[]
   if not norm(lt) or not norm(pt):bad.append('empty_local_or_paid_anchor')
   elif norm(lt)!=norm(pt):bad.append('literal_sequence_disagreement')
   for why in roi['reasons']:
    if why in {'paid_P2_word_crosses_source_ROI','paid_anchor_word_without_geometry','B_image_or_seal_unknown_geometry','B_image_or_seal_intersects_source_ROI'}:bad.append(why)
   if any(L.rectangle(b['box'])[0]<0 or L.rectangle(b['box'])[1]<0 or L.rectangle(b['box'])[2]>obs['width_px'] or L.rectangle(b['box'])[3]>obs['height_px'] for b in blocks):bad.append('tile_line_crosses_source_boundary')
   checks.append({'ROI_index':idx,'local_text':lt,'paid_P2_text':pt,'literal_equal':norm(lt)==norm(pt) and bool(norm(pt)),
    'reasons':sorted(set(bad)),'fresh_local_observation':{'path':str(op),'sha256':sha(op)},'uncalibrated_scores_not_truth':True})
  omit=bool(checks) and not any(r['reasons'] for r in checks)
  if omit:omitted.append(old['physical_key'])
  d={'request_id':rid,'physical_key':old['physical_key'],'page_ids':old['page_ids'],'cohort':old['cohort'],'omit_whole_request':omit,
   'ROI_checks':checks,'source_ROI_metadata':{'path':str(p),'sha256':sha(p)},'supplemental_payload_read':False,'reference_or_final_read':False}
  dp=WORK/'decisions'/f'{rid}.json';write(dp,d);decisions.append({'path':str(dp),'sha256':sha(dp)})
  print(json.dumps({'request_id':rid,'ROIs':len(checks),'literal_equal_ROIs':sum(r['literal_equal'] for r in checks),'omit_whole':omit},ensure_ascii=False),flush=True)
 plan.update({'schema':'tiled_local_confirmed_paid_P2_supplemental_pruning_v1','retained_physical_keys':sorted(set(physical)-set(omitted)),
  'attempted_physical_keys':[],'omitted_physical_keys':omitted,'selector_evidence_refs':[{'path':str(WORK/'rules_before_selection.json'),'sha256':sha(WORK/'rules_before_selection.json')},*decisions],
  'local_gate_wall_seconds':time.perf_counter()-beg,'status':'source_only_R_ROI_tiles_routing_pending_actual_replay','new_API_calls':0})
 assert sha(__file__)==frozen['code_sha256'];write(WORK/'pruning_plan_before_quality.json',plan)
 write(WORK/'selection_report.json',{'fresh_local_ROI_tiles':count,'whole_R_requests_checked':len(decisions),'omitted_requests':len(omitted),
  'omitted_request_ids':[physical[k]['request_id'] for k in omitted],'possible_API_saving_CNY':sum(physical[k]['fee_fen'] for k in omitted)/100,
  'local_wall_seconds':time.perf_counter()-beg,'new_API_calls':0,'routing_supplemental_payload_reads':0,'routing_gold_final_reads':0})
 print(json.dumps(read(WORK/'selection_report.json'),ensure_ascii=False))

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);a=p.parse_args();freeze() if a.action=='freeze' else run()
