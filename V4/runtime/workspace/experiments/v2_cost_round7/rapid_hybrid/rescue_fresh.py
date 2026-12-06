"""Demand-driven fresh dual-local stage for the frozen paid-B rotation rescue.

Preselect by current paid output fragmentation and calibrated raw-B source
shape before either recognizer runs. No page IDs or reference scores select
pages. Local phase latency stays separate from the already completed D run.
"""
from __future__ import annotations
import argparse,copy,hashlib,importlib,json,sys,time
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'test_run/v2_round3/local_models/deps'))
from ocr_suite import local as L
from experiments.v2_cost_round7 import rotation_rescue as ORIGINAL
DEFAULT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/fresh_rescue_v1'
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def ref(p):return {'path':str(Path(p).resolve()),'sha256':sha(p)}

def preselect(out,base):
 if out.exists():raise ValueError('Fresh rescue output required')
 out.mkdir(parents=True);start=time.perf_counter();rules=read(ROOT/'test_run/v2_cost_round7/rotation_rescue_v1/protocol_before_selection.json')['rules'];assert rules==ORIGINAL.RULES
 write(out/'protocol_before_preselection.json',{'rules':rules,'code_sha256':sha(__file__),'frozen_utc':datetime.now(timezone.utc).isoformat(),'base_D_runtime':str(base),
  'base_D_run_report':ref(base/'generic_runtime_complete.json'),'preselection_before_dual_local_inference':True,'local_models':'same frozen Rapid default_CPU and Vision revision3 original-resolution language-correction false',
  'reference_or_old_final_reads':False,'cold_end_to_end_latency_not_claimed':True,'new_API_calls':0})
 rawpath=ROOT/'test_run/v2_cost_round7/raw_B_control_v2/candidate.jsonl';raws=[json.loads(s) for s in rawpath.read_text().splitlines() if s]
 source={r['page_id']:r for r in read(ROOT/'test_run/v2_cost_round7/source_input_manifest.json')['pages']};current={}
 for c in ['original','external','holdout']:
  path=base/'recognition'/c/'coverage/prediction.json';current.update({pid:(p,path) for pid,p in read(path)['pages'].items()})
 decisions=[];selected=[]
 for row in raws:
  pid=row['page_id'];proof=row['geometry_transform_proofs'];angle=proof['source_frame']['page_angle'];d={'page_id':pid,'cohort':row['cohort'],'selected_for_fresh_dual_local':False,'page_angle':angle}
  if angle not in rules['nonzero_quarter_angle']:d['reason']='no_nonzero_quarter_rotation'
  elif pid not in current:d['reason']='no_current_paid_pipeline_source'
  else:
   value,path=current[pid];lines=[ORIGINAL.norm(s) for s in '\n'.join(s['text'] for s in value['sections']).splitlines() if ORIGINAL.norm(s)];fraction=sum(len(s)<=rules['short_line_chars_max'] for s in lines)/max(1,len(lines));d.update(pipeline_lines=len(lines),short_line_fraction=fraction,current_paid_prediction_ref=ref(path))
   if len(lines)<rules['paid_pipeline_nonempty_lines_min'] or fraction<rules['short_line_fraction_min']:d['reason']='no_severe_paid_pipeline_fragmentation'
   elif row.get('tables'):d['reason']='tables_not_replaced'
   elif proof['transform_status']!=rules['geometry_status_required'] or proof['invalid_raw_rectangles_not_clipped']:d['reason']='unproven_source_frame_or_invalid_raw_rectangles'
   else:
    rr=row['source_refs'][0];page=read(rr['path'])['pages'][rr['actual_page_array_index']];children=[c for image in page.get('images') or [] for c in image.get('content_layouts') or [] if ORIGINAL.norm(c.get('text',''))]
    if len(children)<rules['B_raw_image_nonempty_children_min'] or sum(len(ORIGINAL.norm(c['text'])) for c in children)<rules['B_raw_image_body_chars_min']:d['reason']='insufficient_actual_B_image_OCR'
    else:
     d.update(selected_for_fresh_dual_local=True,reason='source_shape_preselected_before_local_literal_gate');s=source[pid]
     assert sha(s['image_path'])==s['image_sha256'];selected.append({'page_id':pid,'cohort':s['cohort'],'file_id':s['file_id'],'original_page_number':s['original_page_number'],
      'execution_page_number':s['original_manifest_row']['page_number'],'image_path':s['image_path'],'image_sha256':s['image_sha256'],
      'source_path':s['source_path'],'source_sha256':s['source_sha256'],'original_manifest_row':s['original_manifest_row']})
  decisions.append(d)
 plan={'schema':'fresh_rotation_rescue_source_preselection_v1','rules_protocol_sha256':sha(out/'protocol_before_preselection.json'),'raw_B_candidate_ref':ref(rawpath),
  'selected_pages':selected,'decisions':decisions,'selection_wall_seconds':time.perf_counter()-start,'old_local_reads':0,'reference_reads':0,'new_API_calls':0}
 write(out/'source_preselection_before_local.json',plan);print(json.dumps({'selected_pages':[p['page_id'] for p in selected],'selection_seconds':plan['selection_wall_seconds']},ensure_ascii=False))

def rapid(out):
 protocol=read(out/'protocol_before_preselection.json');assert protocol['code_sha256']==sha(__file__);plan=read(out/'source_preselection_before_local.json');runtime=read(ROOT/'test_run/v2_cost_round7/rapid_hybrid/protocol_before_inference.json')['runtime'];beg=time.perf_counter();rows=[]
 for p in plan['selected_pages']:
  target=out/'fresh_Rapid'/f"{p['page_id']}.json"
  if target.exists():raise ValueError('Refuse local OCR output reuse')
  obs=L.recognize_local(p['image_path'],'default_cpu',expected_sha256=p['image_sha256'],runtime=runtime);obs.update(source_original=p,page_id=p['page_id'],fresh_inference=True,inference_reused=False);write(target,obs)
  rows.append({'page_id':p['page_id'],'raw_ref':ref(target),'wall_seconds':obs['wall_seconds_including_first_model_load']})
 write(out/'fresh_Rapid_report.json',{'pages':len(rows),'observations':rows,'wall_seconds':time.perf_counter()-beg,'old_local_results_reused':False,'new_API_calls':0});print(json.dumps(read(out/'fresh_Rapid_report.json'),ensure_ascii=False))

def gate(out,vision):
 protocol=read(out/'protocol_before_preselection.json');assert protocol['code_sha256']==sha(__file__);plan=read(out/'source_preselection_before_local.json');vision_rows=[json.loads(s) for s in Path(vision).read_text().splitlines() if s];byvision={r['page_id']:r for r in vision_rows};wanted_ids={p['page_id'] for p in plan['selected_pages']};assert set(byvision)==wanted_ids
 raw_rows={r['page_id']:r for r in [json.loads(s) for s in Path(plan['raw_B_candidate_ref']['path']).read_text().splitlines() if s]};decisions=[]
 for p in plan['selected_pages']:
  pid=p['page_id'];rp=out/'fresh_Rapid'/f'{pid}.json';R=read(rp);V=byvision[pid];assert R['image_sha256']==p['image_sha256'];rapid_text='\n'.join(b['txt'] for b in R['blocks']);vision_text=V.get('text',V.get('page_text',''))
  wanted=ORIGINAL.critical(raw_rows[pid]['text']);missingR=wanted-ORIGINAL.critical(rapid_text);missingV=wanted-ORIGINAL.critical(vision_text)
  decisions.append({'page_id':pid,'cohort':p['cohort'],'use_raw_B_body':not missingR and not missingV,'missing_critical_in_Rapid':dict(missingR),'missing_critical_in_Vision':dict(missingV),
   'fresh_Rapid_ref':ref(rp),'fresh_Vision_observation_file':ref(vision),'critical_literal_count':sum(wanted.values()),'reason':'source_B_dual_fresh_local_literal_support' if not missingR and not missingV else 'critical_literals_not_independently_covered'})
 selected=[r['page_id'] for r in decisions if r['use_raw_B_body']];write(out/'selection_before_scoring.json',{'rules_sha256':sha(out/'protocol_before_preselection.json'),'decisions':decisions,'selected_page_ids':selected,'reference_reads':0,'old_final_reads':0,'cost_removed_CNY':'0','new_API_calls':0})
 base=Path(protocol['base_D_runtime']);base_rows=[json.loads(s) for s in (base/'runtime_candidate.jsonl').read_text().splitlines() if s];result=[]
 for row in base_rows:
  if row['page_id'] in selected:
   raw=raw_rows[row['page_id']];row=copy.deepcopy(row);row.update(text=raw['text'],sections=raw['sections'],tables=raw['tables'],route='D_plus_fresh_dual_local_supported_raw_B_rotation_rescue',warnings=['Directed development; human0; all physical costs retained.'])
   row['source_refs']+=raw['source_refs']+[ref(out/'selection_before_scoring.json')]
  result.append(row)
 with (out/'candidate_prototype.jsonl').open('x',encoding='utf-8') as f:
  for row in result:f.write(json.dumps(row,ensure_ascii=False)+'\n')
 print(json.dumps({'fresh_gate_selected':selected,'new_API_calls':0},ensure_ascii=False))

def formal(out):
 protocol=read(out/'protocol_before_preselection.json');module=importlib.import_module('experiments.v2_cost_round7.rotation_rescue_export');module.OUT=out;module.RUNTIME=Path(protocol['base_D_runtime']);beg=time.perf_counter();module.main()
 write(out/'formal_phase_timing.json',{'formal_export_wall_seconds':time.perf_counter()-beg,'new_API_calls':0})
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['preselect','rapid','gate','formal']);p.add_argument('--out',default=str(DEFAULT));p.add_argument('--base-runtime',default=str(ROOT/'test_run/v2_cost_round7/rapid_hybrid/runtime_driver_e2e_v1'));p.add_argument('--vision-observations');a=p.parse_args();out=Path(a.out).resolve()
 if a.action=='preselect':preselect(out,Path(a.base_runtime).resolve())
 elif a.action=='rapid':rapid(out)
 elif a.action=='gate':gate(out,a.vision_observations)
 else:formal(out)
