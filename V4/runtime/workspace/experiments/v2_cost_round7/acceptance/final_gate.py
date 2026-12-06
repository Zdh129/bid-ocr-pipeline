#!/usr/bin/env python3
"""Combine frozen reference, formal export contract, physical cost and runtime gates.
Input candidate rows: name, quality_report, contract_report, cost_report, optional wall_ms.
Absent formal contract or full cost is ineligible, even if the text comparator passed.
"""
import argparse,hashlib,json
from decimal import Decimal
from pathlib import Path
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def run(path,out):
 rows=[]
 for c in read(path)['candidates']:
  q=read(c['quality_report']);k=read(c['contract_report']) if c.get('contract_report') else None;cost=read(c['cost_report']);why=[]
  if not q.get('same167_full_output_gate_pass'):why.append('text_seal_source_or_measured_quality_gate_failed')
  if k is None or k.get('formal_output_contract_gate_pass') is not True:why.append('formal_full_output_contract_not_passed')
  if k is not None and k.get('uncharged_referenced_dependencies'):why.append('uncharged_export_source_dependencies')
  fee=cost.get('total_full_cold_API_CNY')
  if fee is None or cost.get('attempts',{}).get('unaccounted_attempts'):why.append('full_cold_API_usage_or_cost_unknown')
  rows.append({'name':c['name'],'eligible_quality_output_cost':not why,'reasons':why,'full_cold_API_CNY':fee,'wall_ms':c.get('wall_ms'),'dominated_by':[], 'evidence':{key:{'path':str(Path(c[key]).resolve()),'sha256':sha(c[key])} for key in ('quality_report','contract_report','cost_report') if c.get(key)}})
 eligible=[r for r in rows if r['eligible_quality_output_cost']]
 for r in eligible:
  for s in eligible:
   if r is s or r['wall_ms'] is None or s['wall_ms'] is None:continue
   a,b=Decimal(r['full_cold_API_CNY']),Decimal(s['full_cold_API_CNY'])
   if b<=a and s['wall_ms']<=r['wall_ms'] and (b<a or s['wall_ms']<r['wall_ms']):r['dominated_by'].append(s['name'])
 baseline=next((r for r in rows if r['name']=='formal_1.2_control'),None)
 cheaper=[r['name'] for r in eligible if baseline and Decimal(r['full_cold_API_CNY'])<Decimal(baseline['full_cold_API_CNY'])]
 value={'schema':'r7-combined-full-contract-selection:1.0','candidates':rows,'eligible':[r['name'] for r in eligible],'eligible_cheaper_than_formal1_2':cheaper,'pareto_with_measured_latency':[r['name'] for r in eligible if r['wall_ms'] is not None and not r['dominated_by']],'decision':'keep_formal1.2_no_complete_lower_cost_candidate' if not cheaper else 'cheaper_candidates_require_fresh_runtime_portable_and_source_review_acceptance','human_gold_pages':0,'all167_true_accuracy_established':False,'local_compute_CNY':None,'provider_invoice_verified':False,'new_API_calls':0}
 p=Path(out);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x') as f:json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n')
 print(json.dumps({k:value[k] for k in ('eligible','eligible_cheaper_than_formal1_2','decision')}))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--input',required=True);p.add_argument('--out',required=True);a=p.parse_args();run(a.input,a.out)
