"""Build a new portable derivative by explicitly replacing formal core pages.

Example: runtime_overlay.py --base-runtime <D runtime> --out <new directory>
 --replacement-core <formal page JSON> [--replacement-core ...]
It never changes the base package, recognition rules, receipt union or API fee.
"""
from __future__ import annotations
import argparse,copy,hashlib,importlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from ocr_suite.export import base as H
from jsonschema import Draft202012Validator
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def ref(p):return {'path':str(Path(p).resolve()),'sha256':sha(p)}
def candidate_overlay(base,out,changes):
 replacements={c['page_id']:c['replacement_core'] for c in changes};rows=[json.loads(s) for s in (base/'runtime_candidate.jsonl').read_text().splitlines() if s]
 for row in rows:
  reference=replacements.get(row['page_id'])
  if not reference:continue
  ho=read(reference['path'])['handoff'];f=ho['final_output'];old=row['handoff_page_ref']
  row.update(text=f['text'],seal=f['seal_text'],sections=[{'section':s['section'],'text':s['text'],**s.get('source_section_metadata',{})} for s in f['sections']],
   tables=f['tables'],handoff_page_ref=reference,route=row['route']+'_formal_core_source_overlay')
  row['source_refs']=[r for r in row['source_refs'] if r!=old]+[reference]
  row.setdefault('warnings',[]).append('Explicit source-evidence formal core overlay; human0 and review boundaries retained; no new paid request.')
 with (out/'runtime_candidate.jsonl').open('x',encoding='utf-8') as stream:
  for row in rows:stream.write(json.dumps(row,ensure_ascii=False)+'\n')
 return ref(out/'runtime_candidate.jsonl')
def graph(bundle,records):
 nodes=[];edges=[];sources=set();api=read(bundle/'physical_request_manifest.json')
 for q in api['requests']:
  nodes.append({'id':'api:'+q['physical_key'],'kind':'actual_paid_API_request','request_id':q['request_id'],'endpoint':q['endpoint'],
   'fee_fen':q['fee_fen'],'billable_units':q['billable_units'],'input_ref':q['input_ref'],'receipt_ref':q['receipt_ref']})
 for r in records:
  pid=r['page_id'];source=r['source_id'];page='page:'+pid
  if source not in sources:nodes.append({'id':'source:'+source,'kind':'source_file','source_sha256':r['source_sha256'],'archive_path':r['source_file'],'original_file':r['original_source']['file']});sources.add(source)
  nodes.append({'id':page,'kind':'source_page','page_id':pid,'original_page':r['source_page']['source_page_number'],'execution_page':r.get('execution_source_page',r['source_page'])['source_page_number'],
   'source_sha256':r['source_sha256'],'canonical_image':{'path':r['canonical_image_absolute_path'],'sha256':r['canonical_image']['sha256'],'path_base':'bundle_root'},'final_text_sha256':H.text_sha256(r['final_text']),'seal_text':r['seal_text'],'needs_review':True,'human_review_status':'unreviewed'})
  edges.append({'from':'source:'+source,'to':page,'relation':'has_original_page'})
  for i,s in enumerate(r['sections']):
   sid=page+':section:'+str(i);nodes.append({'id':sid,'kind':'final_section','section':s['section'],'text':s['text'],'bbox':None,'confidence':None,'human_review_status':'unreviewed'});edges.append({'from':page,'to':sid,'relation':'exposes_final_text'})
  for oi,o in enumerate(r.get('ocr_observations',[])):
   for wi,w in enumerate(o.get('words',[])):
    wid=page+f':obs:{oi}:word:{wi}';nodes.append({'id':wid,'kind':'actual_paid_OCR_word_observation','text':w['text'],'bbox_px':w['bbox_px'],'confidence':w['confidence'],'probability':w['probability'],'raw_ref':o['raw_file'],'variant':o['variant'],'source_role':o['source_role']});edges.append({'from':page,'to':wid,'relation':'has_paid_observation_not_human_truth'})
  for ti,t in enumerate(r['tables']):
   for c in t['table']['cells']:
    cid=page+f":table:{ti}:r{c['row']}:c{c['col']}";nodes.append({'id':cid,'kind':'aligned_source_cell','row':c['row'],'col':c['col'],'text':c['text'],'bbox':c.get('bbox'),'source_document':t['source_document'],'confidence':None,'human_review_status':'unreviewed'});edges.append({'from':page,'to':cid,'relation':'retains_source_cell'})
  for q in api['requests']:
   if pid in q['page_ids']:edges.append({'from':'api:'+q['physical_key'],'to':page,'relation':'paid_physical_dependency_full_parent'})
 for n in nodes:
  def relative(v):
   if isinstance(v,dict):return {k:str(Path(x).resolve().relative_to(bundle)) if k=='path' and isinstance(x,str) and Path(x).is_absolute() and Path(x).resolve().is_relative_to(bundle) else relative(x) for k,x in v.items()}
   if isinstance(v,list):return [relative(x) for x in v]
   return v
  n.update(relative(n))
 return {'schema':'R7_portable_source_and_observation_graph_v1','nodes':nodes,'edges':edges,'source_files':len(sources),'source_pages':len(records),
  'physical_API_keys':len(api['requests']),'cold_API_CNY':api['cold_API_CNY'],'human_gold_pages':0,'new_API_calls':0,'local_confidence_is_calibrated':False}

def build(base_runtime,out,replacements):
 base=Path(base_runtime).resolve();out=Path(out).resolve()
 if out.exists():raise ValueError('Overlay requires a new directory; base package is immutable')
 out.mkdir(parents=True);base_index_sha=sha(base/'portable_bundle/suite_index.json');records=[json.loads(s) for s in (base/'working_full_records.jsonl').read_text().splitlines() if s];byid={r['page_id']:r for r in records};changes=[]
 schema=read(ROOT/'ocr_suite/export/schemas/recognition_handoff.schema.json');schema['properties']['handoff']['properties']['table_lineage']=read(ROOT/'ocr_suite/export/table_lineage.schema.json');validator=Draft202012Validator(schema)
 for file in replacements:
  file=Path(file).resolve();core=read(file);validator.validate(core);ho=core['handoff'];pid=ho['producer']['prediction_page_id']
  if pid not in byid:raise ValueError('Replacement page outside full167 source scope')
  r=byid[pid];old_page_path=Path(r['page_json_absolute_path']);oldcore=read(old_page_path);oldh=oldcore['handoff']
  for k in ['source','source_page','project_binding','source_binding_policy','generation_pagination','downstream_rules']:
   if ho[k]!=oldh[k]:raise ValueError('Replacement changes source/downstream contract: '+pid+':'+k)
  if ho['canonical_image']['sha256']!=oldh['canonical_image']['sha256']:raise ValueError('Replacement changes source pixels')
  f=ho['final_output'];r.update(_portable_extra_origin_page_json=str(old_page_path),page_json_absolute_path=str(file),final_text=f['text'],final_text_sha256=f['text_sha256'],seal_text=f['seal_text'],sections=f['sections'],tables=f['tables'],
   unverified_final_table_sections=f['unverified_table_sections'],table_lineage=ho['table_lineage'],derived_tables=[],unresolved_table_mappings=[])
  for field in ['needs_review','review_reasons','project_binding','generation_pagination','ocr_observations','supplemental_evidence','raw_layout_evidence']:
   r[field]=copy.deepcopy(ho[field])
  if 'quality_views' in r:
   r['quality_views']['display_text']=f['text'];r['quality_views'].setdefault('operations',[]).append({'kind':'explicit_formal_core_overlay','evidence':ref(file),'human_review_status':'unreviewed','new_API_calls':0})
  changes.append({'page_id':pid,'old_core':ref(old_page_path),
   'replacement_core':ref(file),'old_final_text_sha256':H.text_sha256(oldh['final_output']['text']),'new_final_text_sha256':f['text_sha256'],'seal_unchanged':f['seal_text']==oldh['final_output']['seal_text']})
 with (out/'working_full_records.jsonl').open('x',encoding='utf-8') as f:
  for r in records:f.write(json.dumps(r,ensure_ascii=False)+'\n')
 candidate_ref=candidate_overlay(base,out,changes)
 write(out/'actual_physical_request_manifest.json',read(base/'actual_physical_request_manifest.json'))
 # These read-only working views supply producer metadata, never final text.
 for name in ['fallback_bundle','recognition','local_export']:(out/name).symlink_to(base/name,target_is_directory=True)
 P=importlib.import_module('experiments.v2_cost_round7.rapid_hybrid.runtime_portable');P.OUT=out;P.DEST=out/'portable_bundle';P.main()
 M=importlib.import_module('experiments.v2_cost_round7.rapid_hybrid.runtime_portable_metadata');M.OUT=out;M.DEST=P.DEST;M.P=P;M.main()
 reader=P.module(P.DEST/'suite_reader.py','overlay_portable_reader');readback=list(reader.iter_pages(P.DEST/'suite_index.json'))
 value=graph(P.DEST,readback);write(P.DEST/'evidence_graph.json',value);index=read(P.DEST/'suite_index.json');index['evidence_graph']={'path':'evidence_graph.json','sha256':sha(P.DEST/'evidence_graph.json')};write(P.DEST/'suite_index.json',index)
 assert sha(base/'portable_bundle/suite_index.json')==base_index_sha
 write(out/'overlay_report.json',{'status':'new_isolated_portable_overlay_built','base_runtime':str(base),'base_package_unchanged':True,'changes':changes,
  'pages':len(readback),'source_files':value['source_files'],'evidence_nodes':len(value['nodes']),'evidence_edges':len(value['edges']),
  'physical_requests':value['physical_API_keys'],'cold_API_CNY':value['cold_API_CNY'],'new_paid_calls':0,'human_gold_pages':0,'suite_index':ref(P.DEST/'suite_index.json'),
  'candidate':candidate_ref,'generation_review_status':'unreviewed; no business approval implied','new_API_calls':0})
 print(json.dumps(read(out/'overlay_report.json'),ensure_ascii=False));return out/'portable_bundle'
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--base-runtime',required=True);p.add_argument('--out',required=True);p.add_argument('--replacement-core',action='append',required=True);a=p.parse_args();build(a.base_runtime,a.out,a.replacement_core)
