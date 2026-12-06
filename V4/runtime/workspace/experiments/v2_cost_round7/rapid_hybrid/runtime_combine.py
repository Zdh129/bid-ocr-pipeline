"""Combine newly executed fallback and local formal records without old finals."""
from __future__ import annotations
import hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT));OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/runtime_v1'
from ocr_suite.optimized.exporters.corpus import iter_pages
from ocr_suite.export.handoff import iter_round3_pages
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def ref(p):return {'path':str(Path(p).resolve()),'sha256':sha(p)}
def main():
 dec=read(OUT/'selector_decisions_before_fallback.json');physical=read(OUT/'actual_physical_request_manifest.json')['requests'];local={json.loads(s)['page_id']:json.loads(s) for s in (OUT/'accepted_local_formal_rows.jsonl').read_text().splitlines() if s}
 records=list(iter_pages(OUT/'fallback_bundle/suite_index.json'))
 for component in read(OUT/'local_export_completion.json')['cohorts']:
  for r in iter_round3_pages(Path(component['handoff_dir'])/'round3_index.json'):
   r['cohort_name']=component['cohort'];records.append(r)
 assert len(records)==167 and len({r['page_id'] for r in records})==167
 candidates=[]
 for r in records:
  pid=r['page_id'];deps=[p for p in physical if pid in p['page_ids']];ho=read(r['page_json_absolute_path'])['handoff']
  row={'cohort':r['cohort_name'],'page_id':pid,'document_id':r['source_file_id'],'page_number':r['source_page']['source_page_number'],
   'execution_page_number':r.get('execution_source_page',r['source_page'])['source_page_number'],
   'text':r['final_text'],'sections':[{'section':s['section'],'text':s['text'],**s.get('source_section_metadata',{})} for s in r['sections']],
   'seal':r['seal_text'],'tables':r['tables'],'fields':None,'route':'generic_runtime_fresh_local_paid_B' if pid in local else 'generic_runtime_late_actual_1_2_fallback',
   'capabilities':{'structure':'supported' if pid in local else 'retained_baseline','tables':'supported' if pid in local else 'retained_baseline','seals':'retained_baseline','fields':'unknown','source_provenance':'supported'},
   'source_refs':[ref(r['page_json_absolute_path']),ref(r['canonical_image_absolute_path']),ho['source']['original_file'],
     *[{'path':p['receipt_ref']['path'],'sha256':p['receipt_ref']['sha256'],'request_id':p['request_id'],'physical_key':p['physical_key']} for p in deps]],
   'api_request_ids':[p['request_id'] for p in deps],'physical_keys':[p['physical_key'] for p in deps],
   'handoff_page_ref':ref(r['page_json_absolute_path']),'local_latency_ms':local[pid]['local_latency_ms'] if pid in local else None,'new_API_calls':0}
  candidates.append(row)
 with (OUT/'runtime_candidate.jsonl').open('x',encoding='utf-8') as f:
  for r in candidates:f.write(json.dumps(r,ensure_ascii=False)+'\n')
 with (OUT/'working_full_records.jsonl').open('x',encoding='utf-8') as f:
  for r in records:f.write(json.dumps(r,ensure_ascii=False)+'\n')
 (OUT/'combine_report.json').write_text(json.dumps({'pages':len(records),'fresh_local_primary_pages':len(local),'late_fallback_pages':len(records)-len(local),
  'actual_unique_physical_requests':len(physical),'cold_API_CNY':sum(r['fee_fen'] for r in physical)/100,'candidate':ref(OUT/'runtime_candidate.jsonl'),
  'old_final_prediction_read':False,'gold_read':False,'new_API_calls':0},ensure_ascii=False,indent=2),encoding='utf-8')
 print((OUT/'combine_report.json').read_text())
if __name__=='__main__':main()
