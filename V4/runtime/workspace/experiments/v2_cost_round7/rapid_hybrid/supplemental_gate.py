"""Fresh local montage observations gate already-paid P2-supported supplements.

No supplemental response/final prediction/reference is read for selection.
Only whole single-request source montages with every ROI fully supported can
be omitted. Unknown cross-page parents, vertical transforms and image/seal
overlaps stay paid. This is a routing experiment, never a no-op proof.
"""
from __future__ import annotations
import argparse,hashlib,json,sys,time,unicodedata
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid';WORK=OUT/'supplemental_pruning'
sys.path.insert(0,str(ROOT/'test_run/v2_round3/local_models/deps'))
from ocr_suite import local as L
from ocr_suite.core import u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules.retry import _canonical_response

RULES={'version':'fresh_local_montage_paid_P2_exact_ROI_gate_v1',
 'anchors':'all baseline B/U/P2main/original-main physical keys remain fully paid; only actual P2main read by this selector',
 'supplement_source':'actual canonical original source montage image and frozen src/dst/scale metadata; no target response',
 'supported_kinds':['reread','coverage_retry'],'unsupported':'cross-page parent without complete per-alias source-map proof; vertical rotation unverified',
 'local_variant':'higher_resolution_cpu','fresh_inference':True,
 'text':'NFC, remove Unicode whitespace only, preserve punctuation/operator glyph/case; each ROI complete local sequence must equal complete paid P2main sequence and be nonempty',
 'geometry':'assign line centers to exactly one dst ROI, require local line box >=0.98 contained; P2word center unique src and word box >=0.98 contained',
 'source_safety':'any B image/seal positive ROI intersection or unknown geometry retains whole request',
 'confidence':'local line score never treated as Baidu probability or correctness; scores remain uncalibrated',
 'request_unit':'all ROI conditions must pass to omit entire physical request; no region/tile proration',
 'before_route_never_read':['supplemental_target_payload','old_final_prediction','references_gold'],
 'quality_admission':False,'new_API_calls':0}

def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def norm(s):return ''.join(c for c in unicodedata.normalize('NFC',s) if not c.isspace())
def area(bb):return max(0,bb[2]-bb[0])*max(0,bb[3]-bb[1])
def intersection(a,b):return area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])])
def contained(a,b):return intersection(a,b)/max(area(a),1)>=.98
def rectangle(word):
 l=word['location'];return [l['left'],l['top'],l['left']+l['width'],l['top']+l['height']]

def freeze():
 p=WORK/'rules_before_selection.json'
 if p.exists():raise ValueError('New frozen output required')
 interface=ROOT/'test_run/v2_cost_round7/acceptance/pruning_physical_interface.json'
 write(p,{'created_utc':datetime.now(timezone.utc).isoformat(),'rules':RULES,'code_sha256':sha(__file__),
  'physical_interface':{'path':str(interface),'sha256':sha(interface)},'prior_references_reused_not_new_blind':True,
  'new_branch_gold_or_final_text_read_for_decision':False})
 print(json.dumps({'frozen':str(p),'model_variant':RULES['local_variant']}))

def run():
 frozen=read(WORK/'rules_before_selection.json');assert frozen['rules']==RULES and frozen['code_sha256']==sha(__file__)
 interface=read(frozen['physical_interface']['path']);assert sha(frozen['physical_interface']['path'])==frozen['physical_interface']['sha256']
 physical=read(ROOT/'test_run/v2_cost_round7/acceptance/physical_requests.json')
 runtime=read(OUT/'protocol_before_inference.json')['runtime'];cache=LedgerReceiptCache(ROOT/'test_run/collection')
 configs={c:read(ROOT/f'test_run/v2_cost_round6/promotion_draft/public_cli_full167_v1/recognition_configs/{c}.json') for c in ['original','external','holdout']}
 sources={};requests={};segments={}
 for cohort,cfg in configs.items():
  api=read(cfg['supplemental_plan']);sp=Path(api['source_plan']);sp=sp if sp.is_absolute() else Path(cfg['supplemental_plan']).parent/sp
  assert sha(sp)==api['source_plan_sha256'];sources[cohort]={r['request_id']:r for r in read(sp)['requests']}
  requests[cohort]={r['request_id']:r for name in ['request_plan','supplemental_plan'] for r in G.load_request_plan(cfg[name])}
  segments[cohort]={s['tag']:s for s in read(cfg['contract'])['segments']}
 anchor_keys=set(interface['retained_anchor_keys']);eligible=interface['eligible_supplemental_pruning_keys'];omitted=[];kept=[];decisions=[];anchor_reads={};started=time.perf_counter()
 for key in eligible:
  req=physical[key];rid=req['request_id'];cohorts=req['cohorts'];reason=[];rows=[]
  if len(cohorts)!=1 or len(req['page_ids'])!=1:reason.append('whole_parent_multiple_aliases_or_pages_not_proven')
  cohort=cohorts[0] if len(cohorts)==1 else None
  source=sources.get(cohort,{}).get(rid);definition=requests.get(cohort,{}).get(rid)
  if not source or not definition:reason.append('physical_parent_without_complete_direct_source_ROI_map')
  elif source['kind'] not in RULES['supported_kinds']:reason.append('vertical_or_other_coordinate_transform_unverified')
  if not reason:
   pid=req['page_ids'][0];tag=definition.get('segment',definition.get('file_id'));q=int(definition['page']);sg=segments[cohort][tag]
   if source.get('scheme_a','p2_scheme_a')!='p2_scheme_a':reason.append('original_coverage_not_supported_by_P2_frame_without_verified_map')
   else:
    main=next(r for r in requests[cohort].values() if r['kind']=='scheme_a_main' and '_p2_scheme_a_' in r['request_id'] and r.get('file_id',r.get('segment'))==tag and int(r['page'])==q)
    mk,_=G.identity(main);assert mk in anchor_keys,'Read unpaid P2 anchor'
    if mk not in anchor_reads:
     payload=_canonical_response(cache.get_request(main,verify_input=True),main)
     ap=WORK/'paid_P2_anchors'/f'{pid}.json';write(ap,payload);anchor_reads[mk]={'physical_key':mk,'request_id':main['request_id'],'page_id':pid,'path':str(ap),'sha256':sha(ap)}
    payload=read(anchor_reads[mk]['path']);pg=next(p for p in read(Path(sg['p2_scheme_a'])/'call_summary.json')['pages'] if int(p['page'])==q)
    path=definition['canonical_image_path'];assert sha(path)==definition['canonical_sha256']
    op=WORK/'fresh_local_montage'/f'{rid}.json'
    if op.exists():raise ValueError('Refuse local montage observation reuse')
    obs=L.recognize_local(path,'higher_resolution_cpu',expected_sha256=definition['canonical_sha256'],runtime=runtime)
    obs.update({'request_id':rid,'source_physical_key':key,'paid_P2_anchor_key':mk,'fresh_inference':True,
      'supplemental_API_response_opened':False,'source_montage_sha256':definition['canonical_sha256']});write(op,obs)
    metas=source.get('metas',[])
    if not metas:reason.append('no_complete_ROI_metadata')
    B=read(sg['orig_b_doc']);sx,sy=pg['width_pdf']/pg['width_px'],pg['height_pdf']/pg['height_px']
    for index,meta in enumerate(metas):
     dst,src=meta['dst'],meta['src'];ls=[];ws=[];bad=[]
     for bi,b in enumerate(obs['blocks']):
      bb=L.rectangle(b['box']);hits=[j for j,m in enumerate(metas) if L.inside(L.center(bb),m['dst'])]
      if index in hits:
       if len(hits)!=1 or not contained(bb,dst):bad.append('local_bbox_crosses_ROI_or_ambiguous_owner')
       ls.append((bi,b))
     for wi,w in enumerate(payload.get('words_result',[])):
      if not w.get('location'):bad.append('paid_anchor_word_without_geometry');continue
      bb=rectangle(w)
      if L.inside(L.center(bb),src):
       if not contained(bb,src):bad.append('paid_P2_word_crosses_source_ROI')
       ws.append((wi,w))
     ls.sort(key=lambda ib:(L.rectangle(ib[1]['box'])[1],L.rectangle(ib[1]['box'])[0]));ws.sort(key=lambda iw:(iw[1]['location']['top'],iw[1]['location']['left']))
     lt=''.join(b['txt'] for _,b in ls);pt=''.join(w['words'] for _,w in ws)
     roi_pt=[src[0]*sx,src[1]*sy,src[2]*sx,src[3]*sy];hits=[]
     for b in B['blocks']:
      if b['page']!=q or b['type'] not in {'image','seal'}:continue
      if not b.get('bbox') or b.get('bbox_unit','pt')!='pt':bad.append('B_image_or_seal_unknown_geometry');continue
      if intersection(roi_pt,b['bbox'])>0:hits.append({'block_id':b['id'],'type':b['type'],'bbox_pt':b['bbox']})
     if hits:bad.append('B_image_or_seal_intersects_source_ROI')
     if not norm(lt) or not norm(pt):bad.append('empty_local_or_anchor_not_a_completeness_proof')
     elif norm(lt)!=norm(pt):bad.append('complete_ROI_literal_sequence_disagreement')
     rows.append({'ROI_index':index,'src_P2_px':src,'dst_montage_px':dst,'local_text':lt,'paid_P2_text':pt,
       'local_block_indices':[i for i,_ in ls],'paid_P2_word_indices':[i for i,_ in ws],'reasons':sorted(set(bad)),
       'B_image_seal_intersections':hits,'local_scores_calibrated':False,'provider_probability_rewritten':False})
    if any(r['reasons'] for r in rows):reason.append('at_least_one_ROI_unproven')
    if any(not any(L.inside(L.center(L.rectangle(b['box'])),m['dst']) for m in metas) for b in obs['blocks']):reason.append('local_detection_outside_all_montage_ROIs')
  omit=not reason and bool(rows)
  (omitted if omit else kept).append(key)
  decision={'physical_key':key,'request_id':rid,'page_ids':req['page_ids'],'cohort':cohort,'omit_whole_request':omit,
   'reasons':reason,'ROI_checks':rows,'target_payload_opened_for_selection':False,'reference_or_final_read_for_selection':False}
  dp=WORK/'decisions'/f'{rid}.json';write(dp,decision);decisions.append({'path':str(dp),'sha256':sha(dp)})
  print(json.dumps({'done':len(kept)+len(omitted),'request_id':rid,'omit':omit,'reasons':reason},ensure_ascii=False),flush=True)
 plan={'schema':'local_confirmed_paid_P2_supplemental_pruning_v1','selection_frozen_before_scoring':True,
  'retained_physical_keys':sorted(anchor_keys|set(kept)),'attempted_physical_keys':[],
  'omitted_physical_keys':sorted(omitted),'selector_evidence_refs':[{'path':str(WORK/'rules_before_selection.json'),'sha256':sha(WORK/'rules_before_selection.json')},*decisions],
  'additional_API_attempts':[],'paid_anchor_reads':list(anchor_reads.values()),'retained_anchor_keys':sorted(anchor_keys),
  'routing_reads_supplemental_payloads':False,'routing_reads_gold_or_final':False,'new_API_calls':0,
  'local_compute_CNY':None,'local_gate_wall_seconds':time.perf_counter()-started,
  'status':'source_only_routing_plan_pending_actual_recognition_replay_quality','quality_admission':False}
 assert set(plan['retained_physical_keys'])|set(omitted)==set(physical)
 assert not set(plan['retained_physical_keys'])&set(omitted)
 assert sha(__file__)==frozen['code_sha256']
 write(WORK/'pruning_plan_before_quality.json',plan)
 write(WORK/'selection_report.json',{'eligible_physical_requests':len(eligible),'omitted_requests':len(omitted),
   'omitted_request_ids':[physical[k]['request_id'] for k in omitted],'observed_new_local_montages':len(list((WORK/'fresh_local_montage').glob('*.json'))),
   'paid_P2_anchors_read':len(anchor_reads),'routing_gold_or_final_reads':0,'routing_target_payload_reads':0,
   'possible_API_saving_CNY':sum(physical[k]['fee_fen'] for k in omitted)/100,'new_API_calls':0})
 print(json.dumps(read(WORK/'selection_report.json'),ensure_ascii=False))

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);a=p.parse_args();freeze() if a.action=='freeze' else run()
