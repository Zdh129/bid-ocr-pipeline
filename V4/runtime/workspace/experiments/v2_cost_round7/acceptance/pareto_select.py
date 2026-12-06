#!/usr/bin/env python3
"""Executable quality-first cost/latency Pareto selection; no network or writes outside --out.
Input: {candidates:[{name, quality_report, cost_report, end_to_end_wall_ms?}]}.
Missing/unknown quality, cost, or latency never silently becomes zero.
"""
import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path

def read(p):return json.loads(Path(p).read_text())
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def run(path,out):
 spec=read(path);rows=[]
 for c in spec['candidates']:
  q=read(c['quality_report']);cost=read(c['cost_report']);fee=cost.get('total_full_cold_API_CNY');reasons=[]
  if q.get('same167_full_output_gate_pass') is not True:reasons.append('quality_or_complete_output_gate_failed')
  if q.get('human_gold_pages',0)!=0:reasons.append('unexpected_reference_scope_requires_new_review')
  if fee is None:reasons.append('full_cold_API_cost_unknown')
  if cost.get('attempts',{}).get('unaccounted_attempts'):reasons.append('unaccounted_attempts_or_retries')
  if q.get('new_blind_test') is True:reasons.append('unvalidated_new_blind_claim')
  rows.append({'name':c['name'],'eligible_quality_cost':not reasons,'rejection_reasons':reasons,'full_cold_API_CNY':fee,'end_to_end_wall_ms':c.get('end_to_end_wall_ms'),'dominated_by':[],'evidence':{k:{'path':c[k],'sha256':digest(c[k])} for k in ('quality_report','cost_report')},'runtime_evidence_status':c.get('runtime_evidence_status','unknown')})
 eligible=[r for r in rows if r['eligible_quality_cost']]
 for a in eligible:
  for b in eligible:
   if a is b:continue
   ac=Decimal(a['full_cold_API_CNY']);bc=Decimal(b['full_cold_API_CNY']);at=a['end_to_end_wall_ms'];bt=b['end_to_end_wall_ms']
   # Unknown latency is not zero, and cannot dominate a measured value.
   if at is None or bt is None:continue
   if bc<=ac and bt<=at and (bc<ac or bt<at):a['dominated_by'].append(b['name'])
 result={'schema':'r7-quality-first-Pareto:1.0','candidates':rows,'quality_cost_eligible':[r['name'] for r in eligible],'pareto_fully_measured':[r['name'] for r in eligible if r['end_to_end_wall_ms'] is not None and not r['dominated_by']],'eligible_latency_unknown':[r['name'] for r in eligible if r['end_to_end_wall_ms'] is None],'selection_status':'keep_formal_1.2_until_complete_eligible_candidate_verified' if not any(r['eligible_quality_cost'] and r['name']!='formal_1.2_control' for r in rows) else 'eligible_candidates_require_runtime_and_release_verification','policy':'No per-page quality/output/source loss can be compensated by lower API fee. Cost dominates only after complete quality gates; local wall time and unknown compute cost remain separate.','new_API_calls':0}
 p=Path(out);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2);f.write('\n')
 print(json.dumps({k:result[k] for k in ('quality_cost_eligible','pareto_fully_measured','selection_status')}))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--input',required=True);p.add_argument('--out',required=True);a=p.parse_args();run(a.input,a.out)
