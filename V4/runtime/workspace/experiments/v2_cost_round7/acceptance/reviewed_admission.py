#!/usr/bin/env python3
"""Apply pinned independent source review to changed-content admission.
Never waives measured regressions, seal/structure loss, uncharged refs or unknown fees.
"""
import argparse,hashlib,json
from pathlib import Path

def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def run(a):
 q=read(a.quality);c=read(a.contract);g=read(a.geometry);fee=read(a.cost);rt=read(a.runtime);review=read(a.source_review);issues=[];coverage={x['page_id']:x for x in review['reviewed_pages']}
 if not q.get('measured_text_nonregression') or q['quality_failures']:issues.append('measured_reference_or_critical_value_regression')
 for key in ('structure_failures','seal_changes','source_ref_errors','missing_pages','extra_pages','cohort_errors'):
  if q.get(key):issues.append(key)
 if c.get('formal_output_contract_gate_pass') is not True:issues.append('formal_output_contract_not_passed')
 if c.get('uncharged_referenced_dependencies'):issues.append('uncharged_export_dependencies')
 if g.get('geometry_nonexpansion_gate_pass') is not True:issues.append('new_or_expanded_geometry_issues')
 for changed in q['source_review_required']:
  r=coverage.get(changed['page_id'])
  if not r or r.get('verdict')!='source_supported_nonregression':issues.append('independent_source_review_missing:'+changed['page_id']);continue
  for key in ('baseline_text_sha256','candidate_text_sha256'):
   if r[key]!=changed[key]:issues.append('stale_review_'+key+':'+changed['page_id'])
  sr=r['source_ref']
  if sha(sr['path'])!=sr['sha256']:issues.append('source_image_changed_after_review')
 if review.get('human_gold_pages')!=0 or review.get('new_blind_test') is not False:issues.append('reference_scope_claim_mismatch')
 if fee.get('total_full_cold_API_CNY') is None or fee.get('actual_receipts_inputs_payloads_and_units_verified') is not True:issues.append('actual_full_cold_API_union_not_verified')
 if rt.get('status')!='passed' or rt.get('active_export_unpaid_refs'):issues.append('runtime_or_export_dependency_audit_not_passed')
 # Require all quality/output/geometry audits to bind the same candidate file.
 for report in (c,g):
  if report.get('candidate',{}).get('sha256')!=q['candidate']['sha256']:issues.append('candidate_hash_differs_between_audits')
 if sha(q['candidate']['path'])!=q['candidate']['sha256']:issues.append('candidate_changed')
 value={'schema':'r7-reviewed-quality-output-cost-admission:1.0','quality_output_cost_eligible':not issues,'issues':issues,'candidate':q['candidate'],'full_cold_API_CNY':fee.get('total_full_cold_API_CNY'),'source_reviewed_changed_pages':sorted(coverage),'human_gold_pages':0,'new_blind_test':False,'true_accuracy_all167_established':False,'known_geometry_limit':'Frozen baseline contains38 legacy evidence bounds issues; this candidate adds none. In-bounds/schema-valid coordinates are not proved character-aligned.','known_source_review_residuals':[z for r in review['reviewed_pages'] for z in r.get('known_residuals',[])],'portable167_release_acceptance':'pending_separate_verification','release_complete':False,'local_compute_CNY':None,'provider_invoice_verified':False,'evidence':{key:{'path':str(Path(getattr(a,key)).resolve()),'sha256':sha(getattr(a,key))} for key in ('quality','contract','geometry','cost','runtime','source_review')},'new_API_calls':0}
 with Path(a.out).open('x') as f:json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n')
 print(json.dumps({k:value[k] for k in ('quality_output_cost_eligible','issues','full_cold_API_CNY','portable167_release_acceptance')}))
if __name__=='__main__':
 p=argparse.ArgumentParser()
 for key in ('quality','contract','geometry','cost','runtime','source-review','out'):p.add_argument('--'+key,required=True)
 run(p.parse_args())
