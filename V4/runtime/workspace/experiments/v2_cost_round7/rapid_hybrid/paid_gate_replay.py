"""Paid-B literal-gated replay; local handoffs contain no free old A/P2 text.

Baseline source/source_page/canonical_image fields are identity metadata only.
All candidate text/geometry observations come from newly inferred local OCR or
the declared paid full167 B response. Other pages replay full paid 1.2 fallback.
"""
from __future__ import annotations
import copy,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from experiments.v2_cost_round7.acceptance import accept as A
from ocr_suite import local as L
OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid'

def local_handoff(row,baseline_identity):
 pid=row['page_id'];evidence_path=OUT/'hybrid_evidence'/f'{pid}.json';ev=A.read(evidence_path)
 obs=A.read(OUT/'raw'/f'{pid}.json');source=obs['source_original'];B=A.read(source['B_normalized_path']);q=source['execution_page_number']
 page=next(p for p in B['pages'] if p['page_number']==q);sx=page['width']/obs['width_px'];sy=page['height']/obs['height_px']
 def pt(bb):return [bb[0]*sx,bb[1]*sy,bb[2]*sx,bb[3]*sy]
 blocks=[];local_tables={t['source_B_table_id']:t for t in ev['tables']}
 for b in B['blocks']:
  if b['page']!=q:continue
  if b['type'] in {'image','seal'}:blocks.append(copy.deepcopy(b))
  elif b['type']=='table' and b.get('table'):
   result=copy.deepcopy(b);cells={(c['row'],c['col']):c for c in local_tables[b['id']]['cells']}
   for c in result['table']['cells']:
    lc=cells[(c['row'],c['col'])];c['text']=lc['local_text'];c['text_source']='fresh_local_only';c['local_block_ids']=lc['local_block_ids']
   result['text']='';result['source']='paid_B_geometry_with_fresh_local_only_cell_text';result['confidence']=None;blocks.append(result)
 body_indices={o['local_block_index'] for o in ev['hybrid_ownership_audit']['ownership'] if o['source_B_table_id'] is None}
 for b in ev['text_blocks']:
  if b['local_block_index'] not in body_indices:continue
  blocks.append({'id':'local-'+b['id'],'page':q,'type':'paragraph','bbox':pt(b['bbox_px']),'bbox_unit':'pt',
    'text':b['text'],'source':'fresh_local_rapidocr','confidence':None,
    'uncalibrated_recognizer_line_score':b['recognizer_line_score'],'local_block_index':b['local_block_index']})
 # Copy only identity fields, never baseline text, OCR/evidence or paid-A refs.
 identity=A.read(baseline_identity['handoff_page_ref']['path'])['handoff']
 ho={k:copy.deepcopy(identity[k]) for k in ('source','source_page','canonical_image')}
 ho.update({'contract_version':'experimental_local_primary:1','purpose':'experimental structured text predictor; not promoted production schema',
  'final_output':{'text':row['text'],'seal_text':row['seal'],'sections':row['sections']},
  'raw_layout_evidence':[{'provider':'actual_paid_B_standard','path':source['B_normalized_path'],'sha256':source['B_normalized_sha256'],'paid_all167_CNY':8.35}],
  'ocr_observations':[{'provider':'fresh_RapidOCR3.10_CPU','path':str(OUT/'raw'/f'{pid}.json'),'sha256':A.sha(OUT/'raw'/f'{pid}.json')}],
  'local_table_evidence':ev['tables'],'local_ownership_audit':ev['hybrid_ownership_audit'],
  'supplemental_evidence':[],'provenance_note':'No legacy A/P2 text, probability or response evidence copied. Source identity metadata only is reused.',
  'human_review_status':'not_human_verified','confidence_calibrated':False,
  'paid_B_text_anchor_policy':'same-region literal comparison supports routing only; B is not truth'})
 result={'schema_version':'experimental_local_primary_handoff_v1','pages':[page],'blocks':blocks,
  'coordinate_system':B.get('coordinate_system',{'unit':'pt'}),'assets':B.get('assets',[]),'handoff':ho}
 p=OUT/'D_local_handoff'/f'{pid}.json';A.write(p,result)
 return {'path':str(p),'sha256':A.sha(p)}

def main():
 A.offline();A.verify();base=A.read(A.OUT/'baseline_pages.json');physical=A.read(A.OUT/'physical_requests.json')
 plan=A.read(OUT/'paid_B_literal_fallback_plan_before_scoring.json');selected={p['page_id'] for p in plan['fallback_page_ids']}
 rows=A.load_candidate(OUT/'candidate_B.jsonl');output=[];accepted=[]
 for pid,row in rows.items():
  row.pop('_prediction',None)
  if pid not in selected:
   row['route']='D_paid_B_literal_supported_local_primary';row['counterfactual']=True
   row['handoff_page_ref']=local_handoff(row,base[pid]);row['source_refs'].append(row['handoff_page_ref']);output.append(row);accepted.append(pid);continue
  b=base[pid];pred=b['prediction'];deps={k:r for k,r in physical.items() if pid in r['page_ids']}
  refs=[{'kind':'actual_1_2_response_receipt','path':r['receipt_path'],'sha256':r['receipt_file_sha256'],'request_id':r['request_id'],'physical_key':k} for k,r in deps.items()]
  output.append({'cohort':b['cohort'],'page_id':pid,'document_id':row['document_id'],'page_number':row['page_number'],
    'execution_page_number':row['execution_page_number'],'route':'D_paid_B_literal_gate_entire_source_1_2_fallback_replay',
    'text':'\n'.join(s['text'] for s in pred['sections']),'sections':pred['sections'],'seal':pred.get('seal',''),
    'tables':b['corpus']['tables'],'fields':None,'capabilities':{'structure':'retained_baseline','tables':'retained_baseline','seals':'retained_baseline','fields':'unknown','source_provenance':'retained_baseline'},
    'source_refs':refs+[b['raster_ref'],b['handoff_page_ref']],'api_request_ids':[r['request_id'] for r in deps.values()],
    'physical_keys':list(deps),'handoff_page_ref':b['handoff_page_ref'],'local_latency_ms':row['local_latency_ms'],
    'new_API_calls':0,'counterfactual':True,'warnings':['Fresh full167 local OCR precedes counterfactual baseline fallback; no new cold API latency measured.']})
 path=OUT/'candidate_D_paid_B_literal_gate.jsonl'
 with path.open('x',encoding='utf-8') as f:
  for row in output:f.write(json.dumps(row,ensure_ascii=False)+'\n')
 value=A.cost(OUT/'paid_B_literal_fallback_plan_before_scoring.json',True,OUT/'paid_B_counterfactual_fullcold_schedule.json',attempts=OUT/'empty_new_attempts.json')
 A.write(OUT/'D_replay_report.json',{'pages':len(output),'local_primary_pages':accepted,'fallback_pages':len(selected),
  'cold_API_CNY':value['total_full_cold_API_CNY'],'reference_read_to_route':False,'B_anchor_is_truth':False,
  'local_handoff_free_legacy_A_P2_evidence':False,'only_baseline_identity_metadata_reused':True,'new_API_calls':0,
  'not_production_schema_promotion':True,'candidate_sha256':A.sha(path),'code_sha256':A.sha(__file__)})
 print(json.dumps(A.read(OUT/'D_replay_report.json'),ensure_ascii=False))

if __name__=='__main__':main()
