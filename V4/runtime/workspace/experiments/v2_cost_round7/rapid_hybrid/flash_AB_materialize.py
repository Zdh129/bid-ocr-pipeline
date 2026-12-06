"""Actual original-A plus real single-page-B provider-failure observation view.

All175 Flash fees/receipts stay retained. A supplies main text and genuine raw
word/character geometry/probability; B supplies its actual table/seal/image
structure. B inner-image OCR is fully retained as separate review evidence.
No gold, speculative boxes, old multipage-B prorating or paid API submission.
"""
from __future__ import annotations
import argparse,copy,hashlib,json,math,shutil,sys
from collections import Counter,defaultdict
from decimal import Decimal
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from ocr_suite.core import u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules.retry import _canonical_response
BASE=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_AB_materialized_v1'
BRANCH=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_provider_failure_fallback_v1/conditional_fallback_plan.json'
BPLAN=ROOT/'test_run/v2_cost_round7/conditional_single_B/plan.json'
RULES={'version':'actual_A_real_single_B_provider_failure_materializer_v1','selection':'frozen joined provider failures only; no quality-page selection',
 'text':'all actual A nonseal words exactly once; unique actual B cell/body/image ownership only with >=95percent geometric word containment; otherwise outside body, no text loss',
 'B_text':'no B body/table/image text silently borrowed into A main; full original raw B and all images.content_layouts retained in separately labelled review evidence',
 'B_geometry':'fixed provider quarter-turn affine only for finite metadata and <=0.5percent aspect mismatch; invalid/unknown boxes remain unassigned, never clipped',
 'tables':'matrix-derived cell positions/spans only if the actual matrix cells occupy a complete rectangle; A text assigned only with unique geometry owner',
 'confidence':'actual A raw word probability only when present; final confidence null; B score remains raw not calibrated probability',
 'fees':'original175 Flash +A2 physical original accurate +real single B2 whole PDF units; no cache/visible-word discounts',
 'scope':'full167 observation candidate; unknown fields and absence of complete formal handoff remain explicit','new_API_calls':0}
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def ref(p):return {'path':str(Path(p).resolve()),'sha256':sha(p)}
def affine(angle,rw,rh,w,h):
 if angle==0:return [[w/rw,0,0],[0,h/rh,0],[0,0,1]]
 if angle==90:return [[0,w/rh,0],[-h/rw,0,h],[0,0,1]]
 if angle==180:return [[-w/rw,0,w],[0,-h/rh,h],[0,0,1]]
 if angle==270:return [[0,-w/rh,w],[h/rw,0,0],[0,0,1]]
def point(m,p):return [m[0][0]*p[0]+m[0][1]*p[1]+m[0][2],m[1][0]*p[0]+m[1][1]*p[1]+m[1][2]]
def corners(b):return [[b[0],b[1]],[b[2],b[1]],[b[2],b[3]],[b[0],b[3]]]
def bounds(poly):return [min(p[0] for p in poly),min(p[1] for p in poly),max(p[0] for p in poly),max(p[1] for p in poly)]
def area(b):return max(0,b[2]-b[0])*max(0,b[3]-b[1])
def containment(a,b):return area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])])/max(1,area(a))
def center(b):return [(b[0]+b[2])/2,(b[1]+b[3])/2]
def inside(p,b):return b[0]<=p[0]<=b[2] and b[1]<=p[1]<=b[3]
def freeze():
 target=BASE/'protocol_before_materialization.json'
 if target.exists():raise ValueError('Already frozen')
 plan=read(BRANCH);new=read(BPLAN);assert {r['page_id'] for r in new['requests']}=={r['page_id'] for r in plan['single_page_B_blueprints']}
 write(target,{'rules':RULES,'code_sha256':sha(__file__),'branch_ref':ref(BRANCH),'actual_B_plan_ref':ref(BPLAN),'quality_reference_reads':0,'new_API_calls':0})

def page(A,page,w,h):
 meta=page.get('meta') or {};rw,rh=meta.get('page_width'),meta.get('page_height');angle=meta.get('page_angle',page.get('page_angle'));valid=all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in [rw,rh,w,h]);ratio=(w/h)/((rh/rw) if angle in (90,270) else (rw/rh)) if valid else None
 known=valid and angle in [0,90,180,270] and abs(ratio-1)<=.005;m=affine(angle,rw,rh,w,h) if known else None;invalid=[]
 def projected(pos):
  if not isinstance(pos,list) or len(pos)!=4 or not all(type(v) in (int,float) and math.isfinite(v) for v in pos):return None
  x,y,bw,bh=pos
  if min(x,y,bw,bh)<0 or bw<=0 or bh<=0 or x+bw>rw or y+bh>rh:invalid.append(pos);return None
  return bounds([point(m,p) for p in corners([x,y,x+bw,y+bh])]) if m else None
 Btables={t['layout_id']:t for t in page.get('tables',[])};regions=[];cells=[];tables=[];seals=[]
 for order,b in enumerate(page.get('layouts',[])):
  rid=b['layout_id'];box=projected(b.get('position'));kind=b.get('type','body')
  if kind=='seal':continue
  region={'id':rid,'kind':kind,'bbox_original_px':box,'raw_position':b.get('position'),'provider_reading_order':order,'word_indices':[]};regions.append(region)
  if kind=='table' and rid in Btables:
   raw=Btables[rid];matrix=raw.get('matrix') or [];positions=defaultdict(set)
   for ri,line in enumerate(matrix):
    for ci,value in enumerate(line):
     if type(value) is int and value>=0:positions[value].add((ri,ci))
   table={'source_B_layout_id':rid,'bbox_original_px':box,'raw_position':b.get('position'),'raw_matrix':copy.deepcopy(matrix),'n_rows':len(matrix),'n_cols':max(map(len,matrix),default=0),'cells':[],'text_source':'actual_original_A_only','confidence':None}
   for i,c in enumerate(raw.get('cells',[])):
    spots=positions.get(i,set());ri=min((r for r,col in spots),default=-1);ci=min((col for r,col in spots),default=-1);rs=max((r for r,col in spots),default=-1)-ri+1;cs=max((col for r,col in spots),default=-1)-ci+1
    rectangular=bool(spots) and spots=={(r,col) for r in range(ri,ri+rs) for col in range(ci,ci+cs)}
    cell={'row':ri if rectangular else None,'col':ci if rectangular else None,'row_span':rs if rectangular else None,'col_span':cs if rectangular else None,
     'bbox_original_px':projected(c.get('position')),'raw_position':c.get('position'),'source_cell_index':i,'local_word_indices':[],'text':'','actual_B_text_review_only':c.get('text',''),
     'geometry_status':'actual_B_matrix_and_calibrated_provider_frame' if rectangular and known else 'unknown_or_unresolved','confidence':None,'source_B_layout_id':rid}
    table['cells'].append(cell);cells.append(cell)
   tables.append(table)
 for i,s in enumerate(page.get('seals',[])):
  txt=' '.join([s.get('major_str','')]+[v for v in s.get('minor_strs',[]) if isinstance(v,str)]);seals.append({'text':txt,'bbox_original_px':projected(s.get('position')),'raw_position':s.get('position'),'actual_provider_JSON':copy.deepcopy(s),'confidence':None})
 words=A.get('words_result',[]);ownership=[];outside=[];excluded=[];source_geometry_valid=True
 for i,word in enumerate(words):
  if not isinstance(word.get('words'),str):raise ValueError('Unsupported A word text type')
  l=word.get('location');bb=[l['left'],l['top'],l['left']+l['width'],l['top']+l['height']] if isinstance(l,dict) and all(k in l for k in ['left','top','width','height']) else None
  if not bb or not all(type(v) in (int,float) and math.isfinite(v) for v in bb) or bb[0]<0 or bb[1]<0 or bb[2]>w or bb[3]>h:bb=None;source_geometry_valid=False
  if bb and any(s['bbox_original_px'] and inside(center(bb),s['bbox_original_px']) and containment(bb,s['bbox_original_px'])>=.95 for s in seals):excluded.append(i);continue
  matches=[c for c in cells if c['row'] is not None and c['bbox_original_px'] and inside(center(bb),c['bbox_original_px']) and containment(bb,c['bbox_original_px'])>=.95] if bb else []
  if len(matches)==1:matches[0]['local_word_indices'].append(i);ownership.append({'word_index':i,'role':'table_cell','table_id':matches[0]['source_B_layout_id'],'row':matches[0]['row'],'col':matches[0]['col']});continue
  candidates=[r for r in regions if r['kind']!='table' and r['bbox_original_px'] and inside(center(bb),r['bbox_original_px']) and containment(bb,r['bbox_original_px'])>=.95] if bb else []
  if len(candidates)==1:candidates[0]['word_indices'].append(i);ownership.append({'word_index':i,'role':'body_region','region_id':candidates[0]['id']})
  else:outside.append(i);ownership.append({'word_index':i,'role':'outside_unresolved_geometry'})
 sections=[];emitted=[]
 for r in regions:
  if r['kind']=='table':
   table=next((t for t in tables if t['source_B_layout_id']==r['id']),None)
   if not table:continue
   for c in table['cells']:
    c['text']=''.join(words[i]['words'] for i in c['local_word_indices']);emitted.extend(c['local_word_indices'])
   ordered=sorted([c for c in table['cells'] if c['row'] is not None],key=lambda c:(c['row'],c['col']));text='\n'.join(c['text'] for c in ordered if c['local_word_indices'])
   if text:sections.append({'section':'table','text':text,'source_B_layout_id':r['id'],'primary_text_source':'actual_original_A_only'})
  elif r['word_indices']:
   text='\n'.join(words[i]['words'] for i in r['word_indices']);emitted.extend(r['word_indices']);sections.append({'section':'body','text':text,'source_B_layout_id':r['id'],'primary_text_source':'actual_original_A_only'})
 for i in outside:sections.append({'section':'body','text':words[i]['words'],'source_A_word_index':i,'geometry_owner':'unresolved_preserved_outside'});emitted.append(i)
 assert sorted(emitted)==[i for i in range(len(words)) if i not in excluded]
 assert len(emitted)==len(set(emitted))
 assert Counter(''.join(words[i]['words'] for i in emitted))==Counter(''.join(s['text'] for s in sections).replace('\n',''))
 return {'sections':sections,'text':'\n'.join(s['text'] for s in sections),'tables':tables,'seal':'\n'.join(s['text'] for s in seals),'seals':seals,
  'geometry_proof':{'source_frame':meta,'canonical_frame_px':[w,h],'quarter_affine':m,'aspect_ratio':ratio,'supported_frame':known,'invalid_raw_boxes_not_clipped':invalid,
    'method':'frozen_provider_quarter_rotation_convention_plus_actual_page_metadata; no old local text read'},
  'ownership':ownership,'seal_excluded_A_word_indices':excluded,'A_words_each_owned_once':True,'A_geometry_within_canonical_frame':source_geometry_valid,
  'raw_B_review_evidence':{'layouts':copy.deepcopy(page.get('layouts',[])),'tables':copy.deepcopy(page.get('tables',[])),
    'images':[{'layout_id':im.get('layout_id'),'position':im.get('position'),'content_layouts':copy.deepcopy(im.get('content_layouts',[])),'title_id':im.get('image_title_id')} for im in page.get('images',[])],
    'page_text_actual_B_review_only':page.get('text',''),'raw_page_angle':page.get('page_angle')},'A_actual_canonical_response':A}

def materialize(out):
 protocol=read(BASE/'protocol_before_materialization.json');assert protocol['rules']==RULES and protocol['code_sha256']==sha(__file__)
 for name in ['branch_ref','actual_B_plan_ref']:r=protocol[name];assert sha(r['path'])==r['sha256']
 branch=read(BRANCH);B=read(BPLAN);out=Path(out).resolve()
 if out.exists():raise ValueError('Fresh A+B materialization required')
 out.mkdir(parents=True);cache=LedgerReceiptCache(ROOT/'test_run/collection');A={r['page_id']:r for r in branch['actual_original_A_requests']};rows=[json.loads(s) for s in Path(branch['joined_parent_view']['path']).read_text().splitlines() if s];byid={r['page_id']:r for r in rows};source={p['page_id']:p for p in read(ROOT/'test_run/v2_cost_round7/source_input_manifest.json')['pages']};audits=[];newrefs=[];Bfen=0
 for req in B['requests']:
  pid=req['page_id'];s=source[pid];assert req['page_count']==1 and req['page_map']=={'1':pid} and req['response_page_map']=={'0':1}
  key,_=G.identity(req);cache.get_request(req,verify_input=True);receipt=ROOT/'test_run/collection/responses'/f'{key}.json';Bfen+=G.price_fen(req)
  assert req['source_geometry_and_embedded_image_bytes_preserved'];raw=read(req['combined_output_raw']);assert len(raw['pages'])==1 and raw['pages'][0]['page_num']==0
  a=A[pid];canonical=_canonical_response(cache.get_request(a['request_definition'],verify_input=True),a['request_definition']);result=page(canonical,raw['pages'][0],s['original_manifest_row']['width_px'],s['original_manifest_row']['height_px'])
  evid=out/'actual_AB_evidence'/f'{pid}.json';write(evid,result);rec=out/'raw_B_receipts'/f'{pid}.json';rec.parent.mkdir(exist_ok=True);shutil.copyfile(receipt,rec);assert sha(rec)==sha(receipt)
  rawA=out/'actual_A_canonical'/f'{pid}.json';write(rawA,canonical);parent=byid[pid];base_refs=parent['source_refs']
  extra=[{'path':a['actual_success_receipt_ref']['path'],'sha256':a['actual_success_receipt_ref']['sha256'],'request_id':a['request_id'],'physical_key':a['physical_key']},
   {**ref(rec),'request_id':req['request_id'],'physical_key':key},ref(evid),ref(rawA),{'path':req['pdf_path'],'sha256':req['input_sha256'],'role':'actual_submitted_single_page_B_PDF'},ref(req['combined_output_raw'])]
  byid[pid]={**parent,'route':'Flash175_plus_actual_original_A_and_real_single_page_B_provider_failure_fallback','text':result['text'],'sections':result['sections'],'tables':result['tables'],'seal':result['seal'],'seals':result['seals'],
   'regions':[{'text':w['words'],'location':w.get('location'),'chars':w.get('chars',[]),'raw_probability':w.get('probability'),'confidence':None,'provider':'actual_Baidu_original_A'} for w in canonical.get('words_result',[])],
   'fields':None,'capabilities':{'structure':'supported' if result['geometry_proof']['supported_frame'] else 'unknown','tables':'supported' if result['geometry_proof']['supported_frame'] else 'unknown','seals':'supported','fields':'unknown','source_provenance':'supported'},
   'source_refs':base_refs+extra,'api_request_ids':list(dict.fromkeys(parent['api_request_ids']+[a['request_id'],req['request_id']])),
   'complete_provider_rendered_scope':True,'primary_text_source':'actual_original_A_nonseal_words_only','raw_B_image_OCR_retained_in_main':False,
   'raw_B_review_evidence_ref':ref(evid),'observation_status':'actual_A_B_observation_unreviewed_not_formal_handoff','handoff_page_ref':None,
   'warnings':parent['warnings']+['Original175 Flash fees/receipts retained.','New real single-page B structure/seals/images retained; B inner-image OCR is separately available as raw review evidence.','Final business confidence and field association remain unknown.']}
  audits.append({'page_id':pid,'A_physical_key':a['physical_key'],'new_single_B_physical_key':key,'B_submitted_page_count':1,'B_fee_fen':G.price_fen(req),'A_fee_fen':a['fee_fen'],
   'source_original_page':s['original_page_number'],'B_model_page_num':0,'B_execution_page_number':1,'A_words':len(canonical.get('words_result',[])),
   'A_words_owned_once':result['A_words_each_owned_once'],'actual_B_image_inner_OCR_nodes_retained':sum(len(x['content_layouts']) for x in result['raw_B_review_evidence']['images']),
   'geometry_proof':result['geometry_proof'],'evidence_ref':ref(evid)})
  newrefs.extend(extra[:2])
 with (out/'candidate.jsonl').open('x',encoding='utf-8') as f:
  for old in rows:f.write(json.dumps(byid[old['page_id']],ensure_ascii=False)+'\n')
 total=Decimal(branch['parent_Flash_cold_CNY'])+Decimal(sum(r['fee_fen'] for r in A.values())+Bfen)/100
 write(out/'materialization_report.json',{'status':'full167_provider_failure_actual_A_single_B_observation_candidate','scope_pages':len(rows),'fallback_pages':audits,
  'all_earlier_Flash_actual_receipts':branch['parent_Flash_successful_physical_receipts'],'actual_A_requests':len(A),'actual_new_single_B_requests':len(B['requests']),
  'total_route_physical_receipts':branch['parent_Flash_successful_physical_receipts']+len(A)+len(B['requests']),
  'earlier_Flash_cold_CNY':branch['parent_Flash_cold_CNY'],'A_cold_CNY':str(Decimal(sum(r['fee_fen'] for r in A.values()))/100),'new_single_B_cold_CNY':str(Decimal(Bfen)/100),'full_cold_modeled_route_CNY':str(total),
  'new_actual_A_B_refs':newrefs,'candidate_ref':ref(out/'candidate.jsonl'),'no_old_multipage_B_prorating':True,'main_B_body_text_borrowed':False,'all_B_inner_image_OCR_preserved':True,
  'full_shared_formal_handoff_supplied':False,'fields':'unknown','human_gold_pages':0,'quality_admission':False,'new_API_calls':0})
 print(json.dumps({'scope_pages':len(rows),'full_cold_modeled_route_CNY':str(total),'total_route_physical_receipts':branch['parent_Flash_successful_physical_receipts']+len(A)+len(B['requests']),'new_API_calls':0},ensure_ascii=False))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','materialize']);p.add_argument('--out');a=p.parse_args()
 if a.action=='freeze':freeze()
 else:
  if not a.out:p.error('--out required')
  materialize(a.out)
