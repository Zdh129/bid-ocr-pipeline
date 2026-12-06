"""Conservative atomic-section two-column ordering with real layout/local boxes.

Flat PP layout output is not a semantic hierarchy. Unmapped text, insufficient
atomic granularity or contradictory geometry causes abstention, never splitting.
"""
from __future__ import annotations
import argparse,copy,hashlib,importlib.util,json,math,sys,time
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_layout_order_v1'
PARENT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_dual_missing_char_v1/candidate.jsonl'
SOURCE=ROOT/'test_run/v2_cost_round7/source_input_manifest.json'
LAYOUT=ROOT/'test_run/v2_cost_round7/mlx_layout_v1/full_v1'
REPLAY=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_dual_support_replay_v4'
HELPER=Path(__file__).with_name('flash_dual_support_replay_v4.py')
spec=importlib.util.spec_from_file_location('frozen_layout_geometry_helpers',HELPER);H=importlib.util.module_from_spec(spec);spec.loader.exec_module(H)
TEXT_LABELS={'text','paragraph_title','aside_text','abstract'}
HAZARD_LABELS={'table','seal','image','header_image','footer_image'}
RULES={'version':'atomic_sections_source_supported_two_column_stable_order_v1',
 'inputs':'All167 missing-character parent pages, frozen PP-DocLayoutV3 actual flat output/order/raw tensor refs and original round7 R/V observations; no page whitelist, quality/reference or source-failure list read.',
 'model_limitation':'PP provides a flat reading-order permutation, no parent/child hierarchy. Only a geometric two-column grouping can be supported here; never invent nested ownership or split a paragraph.',
 'atomic_unit':'Existing complete body section is indivisible, including its original whitespace/text/metadata. Tables/nonbody/unmapped sections are fixed barriers. No character, punctuation, field, table or seal content change.',
 'page_frame':'Any active PP bbox invalid/out of original source bounds, source SHA/frame mismatch or invalid reading-order permutation => entire page abstain. Never clip model boxes.',
 'line_support':'Original R/V canonical complete-line exact agreement, length8..120, both-direction unique source bbox IoU>=.6 and no duplicated literal. Each supporting line must occur exactly once in complete parent page and not in seal.',
 'section_support':'Section canonical text must be100percent uniquely tiled by nonoverlapping exact supported lines in its original text order. Each line must have>=.95 containment in exactly one eligible PP text region for BOTH local boxes. Any table/seal/image intersection or >1 owner rejects. All lines of the section must share one PP query and already top-to-bottom source y order.',
 'two_columns':'Contiguous mapped-body run only, exactly2 distinct PP region owners, >=2 complete atomic sections each; valid boxes horizontally disjoint with gap>=.02pagewidth, each width<=.65pagewidth and vertical overlap>=.5 smaller height. PP left-to-right order must agree; original subsequence within each column must already be top-to-bottom by both-engine geometry. Otherwise abstain.',
 'change':'Stable group the complete atomic sections by PP left-column then right-column reading order, preserving within-column original order. No-op remains no-op. No additional rule for row-interleaved forms, watermarks or partial text.',
 'proof_and_risk':'Source geometry proves positions, not model semantic correctness. All edits remain unreviewed; preserve raw order as alternative and exact source/raw/layout evidence. Full strict gates still required.',
 'cost':'All179 actual parent API dependencies/cold2.775738 unchanged; no new OCR/model inference/API. CPU offline fusion timing only.','human_gold_pages':0,'directed_development_not_new_blind':True}
def read(p):return json.loads(Path(p).read_text())
def rows(p):return [json.loads(s)for s in Path(p).read_text().splitlines()if s]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def ref(p):return {'path':str(Path(p).resolve()),'sha256':sha(p)}
def write(p,v):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x',encoding='utf8')as f:json.dump(v,f,ensure_ascii=False,indent=2)
def area(b):return max(0,b[2]-b[0])*max(0,b[3]-b[1])
def inter(a,b):return area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])])
def center_y(b):return (b[1]+b[3])/2
def envelope(boxes):return [min(b[0]for b in boxes),min(b[1]for b in boxes),max(b[2]for b in boxes),max(b[3]for b in boxes)]
def freeze():
 sources=read(SOURCE)['pages'];layout=[]
 for source in sources:
  p=LAYOUT/'layout_raw'/f'{source["page_id"]}.json';r=read(p);assert r['source']['image_sha256']==source['image_sha256'];layout.append({'page_id':source['page_id'],'raw_ref':ref(p),'tensor_ref':r['raw_tensor_ref']});assert sha(r['raw_tensor_ref']['path'])==r['raw_tensor_ref']['sha256']
 write(OUT/'protocol_before_selection.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'rules':RULES,'code_ref':ref(__file__),'helper_ref':ref(HELPER),'parent_ref':ref(PARENT),'source_ref':ref(SOURCE),'Rapid_replay_ref':ref(REPLAY/'replayed_Rapid_observations.jsonl'),'Vision_replay_ref':ref(REPLAY/'replayed_Vision_observations.jsonl'),'layout_origin_protocol_ref':ref(LAYOUT/'protocol_before_inference.json'),'layout_origin_summary_ref':ref(LAYOUT/'layout_summary.json'),'layout_inputs':layout,'new_API_calls':0,'score_reads_before_or_during_selection':0})
def region_owner(pair,regions):
 text=[r for r in regions if r['official_inference_yml_label']in TEXT_LABELS];hazards=[r for r in regions if r['official_inference_yml_label']in HAZARD_LABELS];owners=[]
 for engine in ['Rapid','Vision']:
  box=pair[engine]['bbox']
  if any(inter(box,r['bbox_original_source_px_unrounded'])>0 for r in hazards):return None,'overlaps_table_seal_or_image'
  candidates=[r['query_index']for r in text if inter(box,r['bbox_original_source_px_unrounded'])/area(box)>=.95]
  if len(candidates)!=1:return None,'unknown_or_multiple_PP_owner'
  owners.append(candidates[0])
 return (owners[0],None)if owners[0]==owners[1]else(None,'local_engine_PP_owner_disagreement')
def map_sections(parent,pairs,regions):
 page=H.canon(parent['text']);mapped={};reasons=Counter();proof=[]
 for si,section in enumerate(parent['sections']):
  if section['section']!='body':reasons['nonbody_fixed_barrier']+=1;continue
  text=H.canon(section['text']);anchors=[]
  for pair in pairs:
   literal=pair['canonical'];offset=text.find(literal)
   page_offset=page.find(literal)
   if offset<0 or text.find(literal,offset+1)>=0 or page_offset<0 or page.find(literal,page_offset+1)>=0 or literal in H.canon(parent.get('seal')or''):continue
   owner,reason=region_owner(pair,regions)
   if reason:continue
   anchors.append({'start':offset,'end':offset+len(literal),'owner':owner,'pair':pair})
  anchors.sort(key=lambda a:(a['start'],a['end']));cursor=0;valid=bool(anchors)
  for anchor in anchors:
   if anchor['start']!=cursor:valid=False;break
   cursor=anchor['end']
  if not valid or cursor!=len(text):reasons['atomic_section_not_fully_uniquely_source_covered']+=1;continue
  if len({a['owner']for a in anchors})!=1:reasons['atomic_section_crosses_PP_regions_cannot_split']+=1;continue
  order_ok=all(center_y(anchors[i]['pair'][engine]['bbox'])<center_y(anchors[i+1]['pair'][engine]['bbox'])for engine in ['Rapid','Vision']for i in range(len(anchors)-1))
  if not order_ok:reasons['within_atom_local_geometric_order_uncertain']+=1;continue
  support_box=envelope([a['pair'][engine]['bbox']for a in anchors for engine in ['Rapid','Vision']]);item={'section_index':si,'PP_query_index':anchors[0]['owner'],'support_bbox':support_box,'anchors':anchors};mapped[si]=item;proof.append(item)
 return mapped,reasons,proof
def order_run(run,mapped,region_byid,width):
 owners=sorted({mapped[i]['PP_query_index']for i in run});counts=Counter(mapped[i]['PP_query_index']for i in run)
 if len(owners)!=2 or min(counts.values())<2:return run,'not_two_unique_columns_with_two_atoms_each'
 columns=sorted([region_byid[i]for i in owners],key=lambda x:x['bbox_original_source_px_unrounded'][0]);left,right=columns;a=left['bbox_original_source_px_unrounded'];b=right['bbox_original_source_px_unrounded'];overlap=max(0,min(a[3],b[3])-max(a[1],b[1]))
 if b[0]-a[2]<.02*width or max(a[2]-a[0],b[2]-b[0])>.65*width or overlap<.5*min(a[3]-a[1],b[3]-b[1]):return run,'PP_regions_do_not_prove_two_columns'
 if left['reading_order']>=right['reading_order']:return run,'PP_order_disagrees_with_left_to_right_geometry'
 for owner in owners:
  atoms=[mapped[i]for i in run if mapped[i]['PP_query_index']==owner]
  if any(center_y(atoms[i]['support_bbox'])>=center_y(atoms[i+1]['support_bbox'])for i in range(len(atoms)-1)):return run,'original_within_column_order_not_unique_top_down'
 result=sorted(run,key=lambda i:region_byid[mapped[i]['PP_query_index']]['reading_order'])
 return result,'already_same_proven_column_order'if result==run else'proven_atomic_column_order_suggestion'
def run():
 frozen=read(OUT/'protocol_before_selection.json');assert frozen['rules']==RULES
 for k in ['code_ref','helper_ref','parent_ref','source_ref','Rapid_replay_ref','Vision_replay_ref','layout_origin_protocol_ref','layout_origin_summary_ref']:
  x=frozen[k];assert sha(x['path'])==x['sha256']
 opened=[]
 def audit(event,args):
  if event=='open'and args and isinstance(args[0],str):opened.append({'path':str(Path(args[0]).absolute()),'mode':args[1]})
 sys.addaudithook(audit);start=time.perf_counter();parent=rows(PARENT);Rapid={r['page_id']:r for r in rows(frozen['Rapid_replay_ref']['path'])};Vision={r['page_id']:r for r in rows(frozen['Vision_replay_ref']['path'])};source={r['page_id']:r for r in read(SOURCE)['pages']};layout={r['page_id']:r for r in frozen['layout_inputs']};assert set(Rapid)==set(Vision)==set(source)==set(layout)and len(parent)==167
 output=[];audits=[];all_reject=Counter()
 for original in parent:
  pid=original['page_id'];s=source[pid];entry=layout[pid];assert sha(entry['raw_ref']['path'])==entry['raw_ref']['sha256']and sha(entry['tensor_ref']['path'])==entry['tensor_ref']['sha256'];pp=read(entry['raw_ref']['path']);rp=Rapid[pid];vp=Vision[pid]
  for row in [rp,vp]:assert sha(row['raw_ref']['path'])==row['raw_ref']['sha256']and row['source_image_sha256']==s['image_sha256']
  rawR=read(rp['raw_ref']['path']);rawV=read(vp['raw_ref']['path']);regions=pp['detections_query_order'];w=s['original_manifest_row']['width_px'];h=s['original_manifest_row']['height_px'];reasons=Counter();r=copy.deepcopy(original);mapping={};ownership=[];runs=[];new_order=list(range(len(original['sections'])))
  frame_good=pp['status']=='success'and pp['source_image_sha256_after']==s['image_sha256']and pp['source_frame']['width']==w and pp['source_frame']['height']==h and all(d['source_bounds_valid']and H.box_valid(d['bbox_original_source_px_unrounded'],w,h)for d in regions)
  ids=[d['query_index']for d in regions];ranked=[d['query_index']for d in sorted(regions,key=lambda d:d['reading_order'])];frame_good=frame_good and len(ids)==len(set(ids))and ranked==pp['detections_reading_order_query_indices']and sorted(d['reading_order']for d in regions)==list(range(1,len(regions)+1))
  if not frame_good:reasons['invalid_or_uncertain_PP_frame_or_order_abstain_page']+=1
  else:
   rr,vv=H.normalize_lines(rawR,rawV,w,h);pairs,local_rejections=H.consensus(rr,vv);mapping,rejected,ownership=map_sections(original,pairs,regions);reasons.update(rejected);region_byid={d['query_index']:d for d in regions};cursor=0
   while cursor<len(original['sections']):
    if cursor not in mapping:cursor+=1;continue
    end=cursor
    while end+1 in mapping:end+=1
    indices=list(range(cursor,end+1));ordered,reason=order_run(indices,mapping,region_byid,w);reasons[reason]+=1;runs.append({'section_indices':indices,'proposed_indices':ordered,'reason':reason});new_order[cursor:end+1]=ordered;cursor=end+1
   r['sections']=[copy.deepcopy(original['sections'][i])for i in new_order];r['text']='\n'.join(s['text']for s in r['sections'])
  assert sorted(new_order)==list(range(len(original['sections'])))and Counter(r['text'])==Counter(original['text'])
  for key in ['tables','seal','seals','fields','regions','api_request_ids']:assert r.get(key)==original.get(key)
  ev=OUT/'evidence'/f'{pid}.json';write(ev,{'page_id':pid,'parent_sections_in_original_order':original['sections'],'output_section_original_indices':new_order,'PP_layout_ref':entry['raw_ref'],'PP_actual_tensor_ref':entry['tensor_ref'],'source_image_sha256':s['image_sha256'],'Rapid_raw_ref':rp['raw_ref'],'Vision_raw_ref':vp['raw_ref'],'flat_layout_no_nested_hierarchy':True,'uniquely_mapped_atomic_sections':len(mapping),'ownership_proofs':ownership,'contiguous_runs':runs,'abstain_reasons':dict(reasons),'source_model_order_unvalidated':True,'business_field_association_accuracy':None})
  changed=new_order!=list(range(len(original['sections'])));r.update({'route':original['route']+'__PP_layout_unique_atomic_two_column_order','source_refs':original['source_refs']+[entry['raw_ref'],entry['tensor_ref'],rp['raw_ref'],vp['raw_ref'],ref(ev)],'layout_order_evidence_ref':ref(ev),'layout_order_changed':changed,'confidence':None,'local_latency_ms':None,'new_API_calls':0,'new_local_inference_this_fusion':0,'handoff_page_ref':None})
  if changed:r['warnings']=original['warnings']+['Atomic-section reading order suggestion is unreviewed; literal multiset/table/seal/raw source preserved. PP flat output is not a verified semantic hierarchy.']
  output.append(r);audits.append({'page_id':pid,'mapped_atoms':len(mapping),'changed':changed,'abstain_reasons':dict(reasons),'evidence_ref':ref(ev)});all_reject.update(reasons)
 with(OUT/'candidate.jsonl').open('x',encoding='utf8')as f:
  for r in output:f.write(json.dumps(r,ensure_ascii=False)+'\n')
 write(OUT/'selection_open_log.json',opened);report={'status':'source_supported_atomic_column_order_experiment_complete','pages':167,'changed_pages':sum(a['changed']for a in audits),'mapped_atoms':sum(a['mapped_atoms']for a in audits),'page_audit':audits,'abstain_reasons':dict(all_reject),'literal_multiset_and_atomic_section_contents_unchanged':True,'all_tables_seals_fields_raw_regions_and_API_IDs_exact_parent':True,'fullcold_API_requests':179,'fullcold_API_CNY':'2.775738','new_API_calls':0,'new_OCR_or_layout_inference':0,'offline_materialization_wall_seconds':time.perf_counter()-start,'complete_business_handoff':False,'human_gold_pages':0,'not_new_blind_test':True,'candidate_ref':ref(OUT/'candidate.jsonl'),'protocol_ref':ref(OUT/'protocol_before_selection.json'),'input_granularity_limit':'No paragraph splitting. PP has no nested hierarchy; missing/cross-region local support cannot prove atom ownership. Uncertain cases abstain.'};write(OUT/'materialization_report.json',report);print(json.dumps({k:v for k,v in report.items()if k!='page_audit'},ensure_ascii=False))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);a=p.parse_args();freeze()if a.action=='freeze'else run()
