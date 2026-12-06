"""Generic formal exports for dynamically accepted source groups, no page IDs.

The source-only selector must already be frozen. All text is taken from its
fresh local evidence; B supplies paid geometry/seals. No old final is read.
"""
from __future__ import annotations
import copy,hashlib,inspect,json,shutil,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from ocr_suite.export import base as H,integrated as I,handoff as R3
OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/runtime_v1'
COHORTS={'original':('test_materials/page_manifest.json','test_run/pipeline_contract.json'),
 'external':('test_run/v2_round2/new_materials/page_manifest.json','test_run/v2_round2/new_materials/pipeline_contract.json'),
 'holdout':('test_run/v2_round3/holdout/materials/page_manifest.json','test_run/v2_round3/holdout/materials/pipeline_contract.json')}
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);H.write_json(p,v)
def ref(p):return {'path':str(Path(p).resolve()),'sha256':sha(p)}
def link(src,dst):
 dst=Path(dst);dst.parent.mkdir(parents=True,exist_ok=True)
 if not dst.exists():dst.symlink_to(Path(src).resolve())

def main():
 completion=read(OUT/'selector_completion.json');assert sha(OUT/'selector_decisions_before_fallback.json')==completion['decision_file']['sha256']
 rows=[json.loads(s) for s in (OUT/'accepted_local_rows.jsonl').read_text().splitlines() if s];bycohort={c:[r for r in rows if r['cohort']==c] for c in COHORTS};reports=[];page_refs={}
 for cohort,values in bycohort.items():
  if not values:continue
  ids={r['page_id'] for r in values};files={r['document_id'] for r in values};original_mp=ROOT/COHORTS[cohort][0];original_contract=read(ROOT/COHORTS[cohort][1]);source=original_mp.parent
  work=OUT/'local_export'/cohort;mat=work/'materials';dest=work/'handoff';inter=work/'intermediate';subset=[r for r in read(original_mp) if r['page_id'] in ids]
  write(mat/'page_manifest.json',subset);inv=read(source/'inventory.json');write(mat/'inventory.json',inv)
  for p in source.iterdir():
   if p.name not in {'page_manifest.json','inventory.json','source_extraction.json'} and (p.is_dir() or p.name in {'fonts.conf','reconvert_word.py'}):link(p,mat/p.name)
  if (ROOT/'test_run/runtime_packages.txt').exists():link(ROOT/'test_run/runtime_packages.txt',work/'test_run/runtime_packages.txt')
  extraction=None
  if (source/'source_extraction.json').exists():
   ex=read(source/'source_extraction.json');ex['manifest_sha256']=sha(mat/'page_manifest.json');ex['pages']=[p for p in ex['pages'] if p['page_id'] in ids];write(mat/'source_extraction.json',ex);extraction=mat/'source_extraction.json'
  contract=copy.deepcopy(original_contract);contract['segments']=[]
  for sg in original_contract['segments']:
   if sg['tag'] not in files:continue
   if not set(sg['page_map'].values())<=ids:raise ValueError('Only full accepted sources can be exported locally')
   entry={'tag':sg['tag'],'page_map':sg['page_map'],'orig_b_doc':sg['orig_b_doc'],'pdf':sg['pdf'],
    'orig_scheme_a':str(work/'declared_absent_paid_A_P2'),'p2_scheme_a':str(work/'declared_absent_paid_A_P2')};contract['segments'].append(entry)
   doc=copy.deepcopy(read(sg['orig_b_doc']))
   for q,pid in sg['page_map'].items():
    ev=read(OUT/'selector/pages'/pid/'hybrid_evidence'/f'{pid}.json');tablemap={t['source_B_table_id']:{(c['row'],c['col']):c['local_text'] for c in t['cells']} for t in ev['tables']}
    for b in doc['blocks']:
     if b['page']!=int(q):continue
     if b['type']=='table' and b.get('table'):
      for c in b['table']['cells']:c['text']=tablemap[b['id']][(c['row'],c['col'])]
      b.pop('confidence',None)
     elif b['type'] not in {'image','seal'}:b['text']=''
   write(inter/sg['tag']/'postprocess_document.json',doc)
  contract.update(manifest_path=str(mat/'page_manifest.json'),manifest_sha256=sha(mat/'page_manifest.json'));write(work/'contract.json',contract)
  prediction={r['page_id']:{'text':r['text'],'sections':r['sections'],'seal':r['seal']} for r in values};write(work/'prediction.json',{'version':'generic_runtime_fresh_local_paid_B_primary','pages':prediction})
  dest.mkdir(parents=True);source_map=I._source_map(mat/'page_manifest.json',work/'contract.json',extraction)
  mv,cv=I._export_input_view(mat/'page_manifest.json',work/'contract.json',dest)
  original_observations=H._observations
  def observations(inputs,folder,q,variant):
   if Path(folder).resolve()==(work/'declared_absent_paid_A_P2').resolve():return []
   raise RuntimeError('Local primary exporter must not read paid A/P2 observations')
  H._observations=observations
  try:base_report=H.export_handoff(work/'prediction.json',mv,cv,dest,inter)
  finally:H._observations=original_observations
  schema=read(H.SCHEMA_DIR/'recognition_handoff.schema.json');schema['properties']['handoff']['properties']['table_lineage']=read(ROOT/'ocr_suite/export/table_lineage.schema.json')
  from jsonschema import Draft202012Validator
  validator=Draft202012Validator(schema);index=read(dest/'index.json');records=[]
  for entry in index['pages']:
   pid=entry['page_id'];path=dest/entry['path'];core=read(path);ho=core['handoff'];localraw=OUT/'selector/pages'/pid/'raw'/f'{pid}.json'
   ho['structured_stage_evidence'].append({'source_stage':'fresh_local_RapidOCR3.10_uncalibrated_not_Baidu_probability','document_file':ref(localraw)})
   ho['limitations']+=['Primary text comes only from fresh RapidOCR; local line scores are uncalibrated and never Baidu probabilities.','Paid B text supports the generic routing gate; agreement is not human truth.']
   assert ho['ocr_observations']==[] and ho['supplemental_evidence']==[]
   lineage=[]
   for ti,t in enumerate(ho['final_output']['tables']):
    si=next(i for i,s in enumerate(ho['final_output']['sections']) if s['id']==t['final_section_id']);q=core['pages'][0]['page_number'];fid=ho['source']['file_id']
    trace={'page_id':pid,'source_table_document':t['source_document'],'fresh_local_raw':ref(localraw),'local_ownership_evidence':ref(OUT/'selector/pages'/pid/'hybrid_evidence'/f'{pid}.json'),
     'observed_stages':['source_owned_local_cell_assignment','final_table_section'],'text_exact_nonwhitespace':True,'old_V2_rule_replay_claimed':False,'new_API_calls':0};tp=work/'trace'/f'{pid}_table{ti}.json';write(tp,trace)
    lineage.append({'observed_source_id':f"{fid}:{q}:{t['source_block_id']}",'final_section_index':si,'source_document':t['source_document'],'source_block_id':t['source_block_id'],
     'source_bbox':t['bbox'],'source_bbox_unit':t['bbox_unit'],'source_table':t['table'],'trace_evidence':ref(tp),'all_observed_stages_preserve_source_id':True,
     'character_changing_stages':[],'mapping_class':'source_text_exact','human_review_status':'unreviewed','needs_review':True,'derived_overlay':None,'final_section_id':t['final_section_id']})
   ho['table_lineage']={'extension_version':'1.0.0','tables':lineage,'status':'observed_rule_provenance_not_human_or_business_approval','prediction_page_id':pid}
   validator.validate(core);write(path,core);entry['sha256']=sha(path);page_refs[pid]=ref(path);records.append(H._record(core,entry['path']))
  cp=dest/'corpus.jsonl';cp.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in records),encoding='utf-8');index['corpus']['sha256']=sha(cp);write(dest/'index.json',index);write(dest/'recognition_handoff.schema.json',schema)
  write(dest/'source_page_map.json',source_map);shutil.copyfile(ROOT/'ocr_suite/export/reader.py',dest/'table_lineage_reader.py')
  code='from __future__ import annotations\nimport copy,hashlib,importlib.util,json\nfrom pathlib import Path\n\n'+'\n\n'.join(inspect.getsource(f) for f in (I._load,I._sha,I.iter_integrated_pages));(dest/'integrated_reader.py').write_text(code,encoding='utf-8')
  child=lambda name:{'path':name,'sha256':sha(dest/name)}
  write(dest/'integrated_index.json',{'contract_version':'integrated-handoff:1.0.0','page_count':len(values),'base_handoff':child('index.json'),'source_page_map':child('source_page_map.json'),
   'table_reader':child('table_lineage_reader.py'),'reader':child('integrated_reader.py'),'table_mapping_classes':{'source_text_exact':sum(len(read(dest/e['path'])['handoff']['table_lineage']['tables']) for e in index['pages'])},
   'source_extraction_evidence_bound':extraction is not None,'human_review_status':'unreviewed','project_binding_status':'see_base_handoff'})
  r3=R3.extend_handoff(dest,inter);assert len(list(R3.iter_round3_pages(dest/'round3_index.json')))==len(values)
  reports.append({'cohort':cohort,'page_count':len(values),'handoff_dir':str(dest),'base_export':base_report,'round3':r3})
 for row in rows:
  row.update(route='generic_runtime_local_paid_B_primary',handoff_page_ref=page_refs[row['page_id']]);row['source_refs'].append(page_refs[row['page_id']])
 with (OUT/'accepted_local_formal_rows.jsonl').open('x',encoding='utf-8') as stream:
  for row in rows:stream.write(json.dumps(row,ensure_ascii=False)+'\n')
 write(OUT/'local_export_completion.json',{'status':'generic_formal_local_export_complete','pages':len(rows),'cohorts':reports,'all_local_confidence_uncalibrated':True,
  'paid_A_P2_observations_copied':False,'new_API_calls':0,'source_page_selection_hardcoded':False})
 print(json.dumps({'local_formal_pages':len(rows),'cohorts':list(bycohort),'new_API_calls':0}))

if __name__=='__main__':main()
