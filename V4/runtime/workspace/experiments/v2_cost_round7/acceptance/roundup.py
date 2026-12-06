#!/usr/bin/env python3
"""Summarize existing independent acceptance reports without resampling/scoring."""
import argparse,hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];OUT=ROOT/'test_run/v2_cost_round7/acceptance'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def run(out):
 rows=[]
 for p in [OUT/'control_v1/quality/acceptance.json']+sorted(OUT.glob('*/acceptance.json')):
  q=json.loads(p.read_text());rows.append({'name':p.parent.name,'candidate':q['candidate'],'status':q['status'],'pages_provided':q['pages_provided'],'CER':{c:q['cohorts'][c]['aggregate']['body_and_tables']['candidate']['CER'] for c in ('original','external','holdout')},'readout':{c:q['cohorts'][c]['aggregate']['body_and_tables']['candidate']['readout'] for c in ('original','external','holdout')},'quality_failure_entries':len(q['quality_failures']),'quality_failure_unique_pages':len({r['page_id'] for r in q['quality_failures']}),'seal_changes':len(q['seal_changes']),'structure_gate_failures':len(q['structure_failures']),'source_review_changes':len(q['source_review_required']),'scope_warning':'Raw flat unpartitioned text comparisons to body references are exploratory. Zero seal differences with seal=null is unsupported, not retention. New rawB directed extraction remains reused regression, not blind gold.','score_report':{'path':str(p.resolve()),'sha256':sha(p)}})
 value={'schema':'r7-independent-summary:2.0','baseline_version':'1.2.0','scope_pages':167,'source_files':48,'complete_body_reference_scopes':{'original_old':37,'external_development':3,'prior_holdout':2},'old_all_visible_reference_scopes_separate':19,'human_gold_pages':0,'new_blind_test':False,'true_accuracy_all167_established':False,'routes':rows,'required_gates':['accept.py complete same-page text/critical-value/seal/source gates','output_contract.py unchanged formal base+table_lineage schemas and downstream boundaries','geometry_sanity.py no new bounds/rotation/conservation defects; unknowns disclosed','runtime_dependency_audit.py selector isolation and actual full physical API union','relocated portable167 readers and generation-adapter validation'],'new_API_calls_by_independent_acceptance':0,'provider_invoice_verified':False,'local_compute_CNY':None}
 with Path(out).open('x') as f:json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n')
 print(json.dumps({'reports':len(rows),'out':str(Path(out).resolve())}))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--out',required=True);a=p.parse_args();run(a.out)
