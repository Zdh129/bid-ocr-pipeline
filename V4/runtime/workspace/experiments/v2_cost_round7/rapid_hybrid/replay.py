"""Counterfactual source-gated fallback replay using actual 1.2 paid receipts.

This is neither a new cold API run nor a claim that local OCR passed. Decisions
were frozen from source/local output before scores. Every fallback request is a
full actual physical source dependency. Pricing lives in independent acceptance.
"""
from __future__ import annotations
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from experiments.v2_cost_round7.acceptance import accept as A
OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid'

def main():
 A.offline();A.verify()
 plan=A.read(OUT/'fallback_plan_before_scoring.json');base=A.read(A.OUT/'baseline_pages.json');physical=A.read(A.OUT/'physical_requests.json')
 rows=A.load_candidate(OUT/'candidate_B.jsonl');selected={p['page_id'] for p in plan['fallback_page_ids']};output=[]
 for pid,row in rows.items():
  row.pop('_prediction',None)
  if pid not in selected:
   row['route']='C_source_gated_local_B_candidate';row['counterfactual']=True;output.append(row);continue
  b=base[pid];pred=b['prediction'];deps={k:r for k,r in physical.items() if pid in r['page_ids']}
  refs=[{'kind':'actual_1_2_response_receipt','path':r['receipt_path'],'sha256':r['receipt_file_sha256'],
    'request_id':r['request_id'],'physical_key':k} for k,r in deps.items()]
  refs.extend([b['raster_ref'],b['handoff_page_ref']])
  output.append({'cohort':b['cohort'],'page_id':pid,'document_id':row['document_id'],
    'page_number':row['page_number'],'execution_page_number':row['execution_page_number'],
    'route':'C_source_gated_entire_source_1_2_fallback_replay','text':'\n'.join(s['text'] for s in pred['sections']),
    'sections':pred['sections'],'seal':pred.get('seal',''),'seals':None,
    'tables':b['corpus']['tables'],'fields':None,'capabilities':{'structure':'retained_baseline','tables':'retained_baseline',
      'seals':'retained_baseline','fields':'unknown','source_provenance':'retained_baseline'},
    'source_refs':refs,'api_request_ids':[r['request_id'] for r in deps.values()],
    'physical_keys':list(deps),'handoff_page_ref':b['handoff_page_ref'],'local_latency_ms':row['local_latency_ms'],
    'new_API_calls':0,'counterfactual':True,
    'warnings':['Fresh RapidOCR cost/latency precedes this baseline fallback.',
     'Actual frozen 1.2 paid receipt replay; no new cold API latency observed.']})
 with (OUT/'candidate_C_source_gated.jsonl').open('x',encoding='utf-8') as f:
  for row in output:f.write(json.dumps(row,ensure_ascii=False)+'\n')
 A.write(OUT/'empty_new_attempts.json',[])
 value=A.cost(OUT/'fallback_plan_before_scoring.json',True,OUT/'counterfactual_fullcold_schedule.json',attempts=OUT/'empty_new_attempts.json')
 print(json.dumps({'candidate_C_pages':len(output),'fallback_pages':len(selected),'cold_API_CNY':value['total_full_cold_API_CNY']}))

if __name__=='__main__':main()
