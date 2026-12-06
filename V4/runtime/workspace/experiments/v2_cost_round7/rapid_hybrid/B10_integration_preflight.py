"""No-API integration preflight and optional observation-only B10 gap audit.

Never creates or rewrites a canonical candidate. Stage1 cannot open B answers,
quality or reference data. Existing-score diagnosis is a separate report stage.
"""
from __future__ import annotations
import argparse,hashlib,json,sys,time
from collections import Counter
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_B10_integration_protocol_v1'
PARENT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_dual_missing_char_v1/candidate.jsonl'
SOURCE=ROOT/'test_run/v2_cost_round7/source_input_manifest.json'
NATIVE=ROOT/'test_run/v2_cost_round7/mlx_layout_v1/native82_materialized_v1/physical_requests_plan.json'
BPLAN=ROOT/'test_run/v2_cost_round7/layout_stamp_B_v1/plan.json'
OWNER=ROOT/'test_run/v2_cost_round7/mlx_layout_v1/B_ownership_v2'
OPROTO=OWNER/'protocol_before_actual_receipts_apiidfix.json'
POSITION=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_layout_order_v1'
RULES={'version':'partial_native_B10_observation_only_integration_preflight_v1',
 'selection':'All167 parent sources; use only parent paid observations, frozen native ROI/input plan and prior source-only exact R/V position proofs. No failure-page whitelist, reference/quality/B response read by prepare.',
 'seals':'Model no-detection is unknown, boundary/model-out-of-source is unknown. Parent scalar Flash seals have no verified original-location identity. Never delete or overwrite a parent seal merely because new B has a plausible or better-scored string, or no returned seal.',
 'owned_B':'Consume only active frozen parser eligible_owned_source_observation records with actual raw/receipt refs, unique whole ROI and verified source-frame inverse. Unknown canvas objects stay alternatives, never canonical replacements. Preserve every actual literal component/probability field as raw and keep confidence uncalibrated.',
 'scope':'Partial crop ownership proves an observation location, not full-page stamp recall/transcription or body/field/table correctness. Source-coordinate duplicate/overlap conflicts remain unknown. Current canonical replacement is disabled in every case.',
 'body':'B10 is a seal-only observation layer; parent text/sections/tables are unchanged. Therefore any existing body_and_tables regression necessarily remains. Source-only next queues may request evidence, never silently rewrite prose, serialization, watermarks or signature/body partitions.',
 'positions':'Exact R/V full-atom ownership proofs may attach known source regions. All unmatched/cross-region paragraphs remain unlocated; no proportional character boxes or invented nested PP hierarchy.',
 'tables_fields':'Keep actual Flash JSON rows/cells/spans/pointers and actual native B alternatives. Whole-table PP boxes supply no cell grid. Missing bbox stays null/unknown; presence of a key string does not prove field pairing/conflict handling.',
 'next_gate':'Before any wider main-output candidate: independently supported all-visible/body/seal partition, source-bound atomic order, cell topology/content/field association, complete formal reader contract and every frozen per-page gate. Any unknown =>abstain/review; no aggregate compensation.',
 'cost':'Keep179 parent attempts/cold2.775738 plus every actual B10 attempt, including failures/unknowns, full physical page price. Planned10x.05 =>189/3.275738, target3.34 leaves.064262. Actual fee must come from independent common-ledger physical union, never successful/owned-count discount.',
 'phase':'Current prepare writes plans/gap queues only. Optional audit-owned writes a review-only difference inventory and no canonical fields, does not grant promotion. No new API/OCR/layout inference or package/gold edits.',
 'development_disclosure':'Known source-review problems motivated design. Before this freeze only aggregate B result54seal/17owned/37unknown was reported by another agent; no B literal/raw result was opened here. Thresholds are inherited frozen geometry policy, not tuned to score or these counts.'}
def read(p):return json.loads(Path(p).read_text())
def rows(p):return [json.loads(s)for s in Path(p).read_text().splitlines()if s]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def ref(p):return {'path':str(Path(p).resolve()),'sha256':sha(p)}
def write(p,v):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x',encoding='utf8')as f:json.dump(v,f,ensure_ascii=False,indent=2)
def canon(s):
 import unicodedata
 return ''.join(c for c in unicodedata.normalize('NFKC',s)if not c.isspace())
def freeze():
 inputs={k:ref(p)for k,p in {'parent':PARENT,'source':SOURCE,'native':NATIVE,'B_request_plan':BPLAN,'B_ownership_protocol':OPROTO,'source_position_protocol':POSITION/'protocol_before_selection.json'}.items()}
 position_refs=[ref(POSITION/'evidence'/f'{s["page_id"]}.json')for s in read(SOURCE)['pages']]
 write(OUT/'protocol_before_B_literal_inspection.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'rules':RULES,'code_ref':ref(__file__),'inputs':inputs,'source_position_refs':position_refs,'new_API_calls':0,'new_inference':0,'B_literal_or_raw_receipt_inspected_before_freeze':False,'aggregate_B_status_known_before_freeze':{'actual_seal_objects':54,'owned':17,'unknown':37,'source':'agent aggregate report only; no literal content'},'automatic_canonical_replacement_enabled':False})
def verify():
 p=read(OUT/'protocol_before_B_literal_inspection.json');assert p['rules']==RULES and sha(__file__)==p['code_ref']['sha256']
 for r in list(p['inputs'].values())+p['source_position_refs']:assert sha(r['path'])==r['sha256']
 return p
def prepare():
 frozen=verify();opened=[]
 def audit(event,args):
  if event=='open'and args and isinstance(args[0],str):
   p=str(Path(args[0]).absolute());opened.append({'path':p,'mode':args[1]})
   if p.startswith(str(OWNER))and p!=str(OPROTO):raise RuntimeError('Prepare cannot inspect actual B observations')
   if any(part in p for part in ['/acceptance/','/reference/','/scores/'])or p.startswith(str(ROOT/'test_run/v2_cost_round7/layout_stamp_B_v1'))and p!=str(BPLAN):raise RuntimeError('Source preflight cannot read scores, gold or B receipts')
 sys.addaudithook(audit);start=time.perf_counter();parent=rows(PARENT);sources={s['page_id']:s for s in read(SOURCE)['pages']};native=read(NATIVE);requests=read(BPLAN)['requests'];assert len(parent)==167 and len(requests)==10 and all(q['page_count']==1 for q in requests)
 bypage={pid:[]for pid in sources}
 for req in native['requests']:
  for roi in req['layout_candidates']:assert roi['source_image_sha256']==sources[roi['page_id']]['image_sha256'];bypage[roi['page_id']].append(roi)
 pageplans=[];counts=Counter();queues={k:[]for k in ['source_position_completion','table_visual_topology','field_pairing_conflict_review','partial_seal_inventory','watermark_and_scope_review','formal_handoff_export']}
 for r in parent:
  pid=r['page_id'];s=sources[pid];position=read(POSITION/'evidence'/f'{pid}.json');assert position['parent_sections_in_original_order']==r['sections'];rois=bypage[pid];eligible=[i for i in rois if not i['source_boundary_crop_unknown']and all(p['source_bounds_valid']for p in i['all_unclipped_model_candidates'])];unknown=[i for i in rois if i not in eligible];tablecells=[c for t in r.get('tables')or[]for c in t.get('cells',[])];with_box=sum(bool(c.get('bbox_original_px')or c.get('bbox_original_source_px'))for c in tablecells);bodycount=sum(t['section']=='body'for t in r['sections']);mapped=position['uniquely_mapped_atomic_sections'];sealtext=r.get('seal')or'';duplicate=[t for t in sealtext.splitlines()if len(canon(t))>=4 and canon(t)in canon(r['text'])];pp=read(position['PP_layout_ref']['path']);nonbodyclasses=sorted({d['official_inference_yml_label']for d in pp['detections_query_order']if d['official_inference_yml_label']in {'aside_text','vision_footnote','header','footer','header_image','footer_image'}})
  status='partial_native_model_ROIs_only'if eligible else'boundary_only_unknown'if rois else'no_native_detection_unknown';risks=[]
  if mapped<bodycount:risks.append('incomplete_source_position_and_atomic_text_support');queues['source_position_completion'].append(pid)
  if tablecells and with_box<len(tablecells):risks.append('declared_table_topology_lacks_complete_source_cell_geometry');queues['table_visual_topology'].append(pid)
  if r.get('fields')is None:risks.append('field_pairing_and_conflict_resolution_unestablished');queues['field_pairing_conflict_review'].append(pid)
  if nonbodyclasses or duplicate:risks.append('possible_watermark_or_body_seal_scope_conflict_requires_source_role_evidence');queues['watermark_and_scope_review'].append(pid)
  risks+=['full_page_stamp_inventory_not_established','complete_formal_handoff_not_supplied'];queues['partial_seal_inventory'].append(pid);queues['formal_handoff_export'].append(pid)
  pageplans.append({'cohort':r['cohort'],'page_id':pid,'source_sha256':s['source_sha256'],'source_image_sha256':s['image_sha256'],'original_page_number':s['original_page_number'],'parent_API_request_ids':r['api_request_ids'],'native_ROI_ids':[i['roi_id']for i in rois],'eligible_geometry_ROI_ids':[i['roi_id']for i in eligible],'boundary_or_model_unknown_ROI_ids':[i['roi_id']for i in unknown],'seal_scope_status':status,'parent_seal_nonempty':bool(sealtext.strip()),'parent_seal_source_identity':'unverified_unlocated_observation','body_atomic_sections':bodycount,'uniquely_source_mapped_atoms':mapped,'declared_table_cells':len(tablecells),'cells_with_original_frame_box':with_box,'possible_nonbody_model_classes':nonbodyclasses,'body_seal_literal_overlap_candidates':duplicate,'source_only_risk_flags':risks,'canonical_replacement_allowed':False,'current_full_business_admission_allowed':False,'post_B_action':'append eligible observations and all unknowns to shadow inventory only; preserve parent main outputs'});counts.update(risks)
 with(OUT/'source_gate_plan.jsonl').open('x',encoding='utf8')as f:
  for r in pageplans:f.write(json.dumps(r,ensure_ascii=False)+'\n')
 write(OUT/'generic_remediation_queues.json',{'queues':queues,'selection':'All source-derived flags, no score/failure IDs','no_paid_requests_automatically_planned':True,'required_next_free_steps':['Complete typed source-bound observation export with explicit unknowns; do not flip capabilities to pass.','Source-only all-visible inventory with unique role/occurrence evidence; no literal-only dedup or watermark deletion.','Only uniquely source-supported atomic order/field pairing/cell topology may form a new preregistered candidate; unresolved scope abstains.'],'any_new_paid_evidence_requires':'Root-approved source-based queue plus complete physical request-union cost; at most.064262 modeled target slack after B10, not per-tile discounts.'})
 write(OUT/'prepare_open_log.json',opened);report={'status':'prepared_no_safe_canonical_integration_condition_currently_established','pages':167,'native_ROIs':sum(len(v)for v in bypage.values()),'pages_with_native_ROIs':sum(bool(v)for v in bypage.values()),'pages_without_native_ROIs_unknown':sum(not v for v in bypage.values()),'eligible_model_geometry_ROIs':sum(len(p['eligible_geometry_ROI_ids'])for p in pageplans),'boundary_or_model_unknown_ROIs':sum(len(p['boundary_or_model_unknown_ROI_ids'])for p in pageplans),'risk_flag_page_counts':dict(counts),'canonical_replacement_enabled':False,'new_canonical_candidate_created':False,'B_actual_observation_records_read':False,'parent_actual_requests':179,'parent_cold_API_CNY':'2.775738','planned_B_physical_single_pages':10,'planned_B_full_attempt_API_CNY':'.50','if_all10_attempted_route_requests':189,'if_all10_attempted_route_API_CNY':'3.275738','target167_API_CNY':'3.34','modeled_target_slack_CNY':str(Decimal('3.34')-Decimal('3.275738')),'actual_fee_authority':'Independent common-ledger full physical request union; no owned/success-count discount','new_API_calls_by_preflight':0,'new_inference':0,'offline_prepare_wall_seconds':time.perf_counter()-start,'local_compute_CNY':None,'human_review_CNY':None,'source_gate_plan_ref':ref(OUT/'source_gate_plan.jsonl'),'protocol_ref':ref(OUT/'protocol_before_B_literal_inspection.json')};write(OUT/'pre_B_readiness_report.json',report);print(json.dumps(report,ensure_ascii=False))
def audit_owned(observations,unknowns):
 verify();parent={r['page_id']:r for r in rows(PARENT)};plan={r['page_id']:r for r in rows(OUT/'source_gate_plan.jsonl')};data=rows(observations);unknown=rows(unknowns);assert len(data)==167 and {r['page_id']for r in data}==set(parent);audits=[]
 for page in data:
  pid=page['page_id'];assert page['seal_scope_complete']is False and page['no_detection_means_no_seal']is False and page['canonical_seal_replacement_provided']is False;owned=page['owned_observations'];details=[]
  for o in owned:
   assert o['ownership_status']=='eligible_owned_source_observation'and o['source_page_id']==pid and o['source_image_sha256']==plan[pid]['source_image_sha256']and o['roi_id']in plan[pid]['eligible_geometry_ROI_ids']and o['original_B_or_Flash_text_used']is False and o['confidence_calibrated']is False
   for key in ['receipt_ref','actual_raw_ref']:assert sha(o[key]['path'])==o[key]['sha256']
   assert o['text']=='\n'.join(o['actual_literal_components'])and all(isinstance(t,str)for t in o['actual_literal_components']);literal=canon(o['text']);prior=canon(parent[pid].get('seal')or'');relation='literal_present_but_parent_source_occurrence_unlocated'if literal and literal in prior else'new_or_conflicting_literal_requires_source_review';details.append({'owned_observation':o,'relation_to_unlocated_parent':relation,'canonical_replacement_allowed':False})
  audits.append({'cohort':page['cohort'],'page_id':pid,'parent_canonical_seal_unchanged_alternative':parent[pid].get('seal'),'source_owned_B_observation_differences':details,'related_unknown_observation_ids':page['related_unknown_observation_ids'],'native_ROI_states':page['native_ROI_states'],'seal_scope_complete':False,'body_table_field_outputs_unchanged':True,'canonical_replacement_provided':False})
 with(OUT/'shadow_gap_audit.jsonl').open('x',encoding='utf8')as f:
  for r in audits:f.write(json.dumps(r,ensure_ascii=False)+'\n')
 write(OUT/'shadow_gap_summary.json',{'status':'observation_only_shadow_no_canonical_overlay','pages':167,'owned_observations':sum(len(p['owned_observations'])for p in data),'owned_pages':sum(bool(p['owned_observations'])for p in data),'unknown_canvas_objects_retained':len(unknown),'observations_ref':ref(observations),'unknown_canvas_ref':ref(unknowns),'parent_outputs_or_package_modified':False,'canonical_candidate_created':False,'seal_recall_or_transcription_accuracy_established':False,'full_quality_admission':False,'new_API_calls':0,'new_inference':0,'price':'All parent179 plus every actual B10 attempt; independent physical-union ledger audit required.'})
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','prepare','audit-owned']);p.add_argument('--observations',type=Path);p.add_argument('--unknowns',type=Path);a=p.parse_args()
 if a.action=='freeze':freeze()
 elif a.action=='prepare':prepare()
 else:
  if a.observations is None or a.unknowns is None:p.error('Explicit completed normalized observation and unknown files required')
  audit_owned(a.observations,a.unknowns)
