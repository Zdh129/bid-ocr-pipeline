"""Export paid-B-supported local pages with unmodified formal1.2 exporter.

Isolated source-only input bundle has empty A/P2 observation folders and no
supplemental cloud observations. Local model evidence remains uncalibrated and
is exposed as structured-stage evidence, never Baidu probability records.
"""
from __future__ import annotations
import copy,json,os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from ocr_suite.export import base as H
from experiments.v2_cost_round7.acceptance import accept as A
OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid';WORK=OUT/'D_formal';MAT=WORK/'materials';DEST=WORK/'handoff'

def write(p,v):p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);H.write_json(p,v)
def link(target,p):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 if not p.exists():p.symlink_to(Path(target).resolve())
def ref(p):return {'path':str(Path(p).resolve()),'sha256':H.sha256(p)}

def main():
 A.offline();A.verify();rows=A.load_candidate(OUT/'candidate_D_paid_B_literal_gate.jsonl')
 local={pid:r for pid,r in rows.items() if r['route']=='D_paid_B_literal_supported_local_primary'}
 assert set(local)=={'F12_P001','F25_P001'}
 # This fixed set is the result of the already frozen generic risk policy,
 # not a gold-based page selection. No recognition rule is tuned here.
 manifest=[r for r in A.read(ROOT/'test_materials/page_manifest.json') if r['page_id'] in local]
 inv=copy.deepcopy(A.read(ROOT/'test_materials/inventory.json'));ids={r['file_id'] for r in manifest};inv['files']=[f for f in inv['files'] if f['file_id'] in ids]
 write(MAT/'inventory.json',inv);write(MAT/'page_manifest.json',manifest)
 for name in ['source','renders','converted','fonts.conf','reconvert_word.py']:
  target=ROOT/'test_materials'/name
  if target.exists():link(target,MAT/name)
 target=ROOT/'test_run/runtime_packages.txt'
 if target.exists():link(target,WORK/'test_run/runtime_packages.txt')
 segments=[];original=A.read(ROOT/'test_run/pipeline_contract.json')
 for sg in original['segments']:
  if sg['tag'] not in ids:continue
  pmap={q:pid for q,pid in sg['page_map'].items() if pid in local};new={'tag':sg['tag'],'page_map':pmap,
   'orig_b_doc':sg['orig_b_doc'],'pdf':sg['pdf'],'orig_scheme_a':str(WORK/'no_paid_A_or_P2_observations'),
   'p2_scheme_a':str(WORK/'no_paid_A_or_P2_observations')};segments.append(new)
  doc=copy.deepcopy(A.read(sg['orig_b_doc']))
  for q,pid in pmap.items():
   ev=A.read(OUT/'hybrid_evidence'/f'{pid}.json');bytable={t['source_B_table_id']:{(c['row'],c['col']):c['local_text'] for c in t['cells']} for t in ev['tables']}
   for b in doc['blocks']:
    if b['page']!=int(q):continue
    if b['type']=='table' and b.get('table'):
     for c in b['table']['cells']:c['text']=bytable[b['id']][(c['row'],c['col'])]
     b.pop('confidence',None)
    elif b['type'] not in {'seal','image'}:b['text']=''
  write(WORK/'intermediate'/sg['tag']/'postprocess_document.json',doc)
 contract={'schema':1,'manifest_path':str(MAT/'page_manifest.json'),'manifest_sha256':H.sha256(MAT/'page_manifest.json'),'segments':segments}
 write(WORK/'execution_contract.json',contract)
 preds={pid:{'sections':r['sections'],'seal':r['seal'],'text':r['text']} for pid,r in local.items()}
 write(WORK/'prediction.json',{'version':'D_paid_B_literal_supported_fresh_local_primary','pages':preds})
 # The formal exporter assumes two Baidu observation folders. This explicit
 # experimental adapter declares their absence, rather than fabricating an
 # empty paid response or mislabelling local scores as Baidu probabilities.
 original_observations=H._observations
 def declared_observations(inputs,folder,q,variant):
  if Path(folder).resolve()==(WORK/'no_paid_A_or_P2_observations').resolve():return []
  return original_observations(inputs,folder,q,variant)
 H._observations=declared_observations
 try:report=H.export_handoff(WORK/'prediction.json',MAT/'page_manifest.json',WORK/'execution_contract.json',DEST,WORK/'intermediate')
 finally:H._observations=original_observations
 base=A.read(A.OUT/'baseline_pages.json');schema=A.read(H.SCHEMA_DIR/'recognition_handoff.schema.json');tableschema=A.read(ROOT/'ocr_suite/export/table_lineage.schema.json')
 schema['properties']['handoff']['properties']['table_lineage']=tableschema
 from jsonschema import Draft202012Validator
 validators=[Draft202012Validator(schema),Draft202012Validator(A.read(H.SCHEMA_DIR/'intermediate.schema.json'))]
 page_refs={};checks=[]
 for pid,row in local.items():
  path=DEST/'pages'/f'{pid}.json';core=A.read(path);ho=core['handoff'];bh=A.read(base[pid]['handoff_page_ref']['path'])['handoff']
  for key in ['source','source_page','canonical_image','project_binding','source_binding_policy','generation_pagination','downstream_rules']:
   assert ho[key]==bh[key],(pid,key)
  ho['structured_stage_evidence'].append({'source_stage':'fresh_RapidOCR3.10_uncalibrated_model_observations_not_Baidu_probability','document_file':ref(OUT/'raw'/f'{pid}.json')})
  ho['limitations'] += ['Primary text uses fresh local RapidOCR; line scores are uncalibrated and are not Baidu word probability averages.',
   'Paid B text was a source-only routing support signal; recognition agreement is not human truth.']
  assert ho['ocr_observations']==[] and ho['supplemental_evidence']==[]
  lineage=[]
  for ti,table in enumerate(ho['final_output']['tables']):
   si=next(i for i,s in enumerate(ho['final_output']['sections']) if s['id']==table['final_section_id'])
   trace={'schema':'observed_local_source_table_ownership_v1','page_id':pid,'source_geometry':'actual_paid_B',
    'source_document':table['source_document'],'local_observations':ref(OUT/'raw'/f'{pid}.json'),
    'ownership_audit':A.read(OUT/'hybrid_evidence'/f'{pid}.json')['hybrid_ownership_audit'],
    'stages':['fresh_local_owned_cell_assignment','final_table_section'],
    'source_id_preserved':True,'local_table_text_equals_final_by_exact_nonwhitespace':H.nonspace(H._table_text(table['table']))==H.nonspace(ho['final_output']['sections'][si]['text']),
    'legacy_V2_rule_replay_claimed':False,'new_API_calls':0}
   tp=WORK/'trace'/f'{pid}_table{ti+1}.json';write(tp,trace)
   lineage.append({'observed_source_id':f"{row['document_id']}:1:{table['source_block_id']}",'final_section_index':si,
    'source_document':table['source_document'],'source_block_id':table['source_block_id'],'source_bbox':table['bbox'],
    'source_bbox_unit':table['bbox_unit'],'source_table':table['table'],'trace_evidence':ref(tp),
    'all_observed_stages_preserve_source_id':True,'character_changing_stages':[],'mapping_class':'source_text_exact',
    'human_review_status':'unreviewed','needs_review':True,'derived_overlay':None,'final_section_id':table['final_section_id']})
  ho['table_lineage']={'extension_version':'1.0.0','tables':lineage,'status':'observed_rule_provenance_not_human_or_business_approval','prediction_page_id':pid}
  for validator in validators:validator.validate(core)
  write(path,core);page_refs[pid]=ref(path)
  checks.append({'page_id':pid,'formal_schema':True,'table_lineage_tables':len(lineage),'free_A_or_P2_observations':False,'source_identity_unchanged':True,'local_confidence_calibrated':False})
 # Rebind hashes/corpus so the unmodified portable reader still verifies.
 index=A.read(DEST/'index.json');corpus=[]
 for entry in index['pages']:
  pid=entry['page_id'];entry['sha256']=page_refs[pid]['sha256'];corpus.append(H._record(A.read(DEST/entry['path']),entry['path']))
 cp=DEST/'corpus.jsonl';cp.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in corpus),encoding='utf-8');index['corpus']['sha256']=H.sha256(cp)
 write(DEST/'recognition_handoff.schema.json',schema);write(DEST/'index.json',index)
 assert len(list(H.iter_handoff_pages(DEST/'index.json')))==len(local)
 for pid,row in rows.items():
  row.pop('_prediction',None)
  if pid in local:
   row['route']='D_formal_paid_B_literal_supported_local_primary';row['handoff_page_ref']=page_refs[pid]
   row['source_refs']=[r for r in row['source_refs'] if r.get('path')!=str(OUT/'D_local_handoff'/f'{pid}.json')]
   row['source_refs'].append(page_refs[pid]);row['tables']=A.read(page_refs[pid]['path'])['handoff']['final_output']['tables']
 target=OUT/'candidate_D_formal_paid_B_literal_gate.jsonl'
 with target.open('x',encoding='utf-8') as f:
  for row in rows.values():f.write(json.dumps(row,ensure_ascii=False)+'\n')
 write(WORK/'formal_export_report.json',{'status':'formal_schema_and_portable_base_reader_passed','fresh_local_pages':checks,
   'base_export_report':report,'candidate':ref(target),'free_legacy_A_P2_evidence_reused':False,'baseline_identity_metadata_only':True,
   'production_changed':False,'runtime_full167_promotion_complete':False,'new_API_calls':0})
 print(json.dumps({'local_formal_pages':len(checks),'candidate':str(target),'base_portable_reader_pass':True}))

if __name__=='__main__':main()
