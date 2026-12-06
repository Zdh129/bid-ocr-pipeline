#!/usr/bin/env python3
"""Counterfactual baseline-supplement pruning cost from exact physical union.
Requires exhaustive classification plus gate evidence. Never claims quality admission.
"""
import argparse,hashlib,importlib.util,json
from decimal import Decimal
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];HERE=Path(__file__).resolve().parent;OUT=ROOT/'test_run/v2_cost_round7/acceptance'
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def run(plan,out):
 spec=importlib.util.spec_from_file_location('r7_prune_accept',HERE/'accept.py');acc=importlib.util.module_from_spec(spec);spec.loader.exec_module(acc);acc.offline();acc.verify()
 p=read(plan);records=read(OUT/'physical_requests.json');interface=read(OUT/'pruning_physical_interface.json');known=set(records);anchors=set(interface['retained_anchor_keys']);prunable=set(interface['eligible_supplemental_pruning_keys'])
 retained=set(p['retained_physical_keys']);attempted=set(p['attempted_physical_keys']);omitted=set(p['omitted_physical_keys'])
 if (retained|attempted|omitted)-known:raise ValueError('Unknown physical identity')
 if anchors-retained:raise ValueError('Required retained P2/B/U/original-main gate anchors missing')
 if omitted-prunable:raise ValueError('This interface only authorizes supplemental pruning')
 if known-(retained|attempted|omitted):raise ValueError('Unclassified baseline requests; missing expense may be concealed')
 if retained&omitted:raise ValueError('One request cannot be both retained and omitted')
 if p.get('selection_frozen_before_scoring') is not True:raise ValueError('Selection must be frozen before reference scoring')
 if omitted and not p.get('selector_evidence_refs'):raise ValueError('Pruning requires actual source/local/retained-anchor gate evidence')
 # Actual attempts are charged even if downstream fusion drops their outputs.
 union=retained|attempted;false_savings=sorted(attempted&omitted);fen=sum(records[k]['fee_fen'] for k in union);saved=sum(records[k]['fee_fen'] for k in known-union)
 extra=p.get('additional_API_attempts');extra_status=acc.account_attempts(extra) if extra is not None else {'status':'not_recorded_unknown','cold_API_CNY':None,'unaccounted_attempts':['additional_attempts_not_declared']}
 fee=Decimal(fen)/100;total=fee+Decimal(extra_status['cold_API_CNY']) if extra_status.get('cold_API_CNY') is not None else None
 value={'schema':'r7-supplement-pruning-full-cold:1.0','status':'counterfactual_fixed_pruning_not_new_API_run','plan':{'path':str(Path(plan).resolve()),'sha256':sha(plan)},'physical_request_union':sorted(union),'unique_physical_requests':len(union),'baseline_dependency_CNY':str(fee),'saved_baseline_API_CNY':str(Decimal(saved)/100),'attempted_omissions_still_charged':false_savings,'attempts':extra_status,'total_full_cold_API_CNY':str(total) if total is not None else None,'selector_evidence_refs':p.get('selector_evidence_refs',[]),'quality_and_full_contract_admission':False,'local_compute_CNY':None,'wall_time_ms':None,'provider_invoice_verified':False,'new_API_calls':0}
 out=Path(out);out.parent.mkdir(parents=True,exist_ok=True)
 with out.open('x') as f:json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n')
 print(json.dumps({k:value[k] for k in ('unique_physical_requests','baseline_dependency_CNY','saved_baseline_API_CNY','total_full_cold_API_CNY')}));return value
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--plan',required=True);p.add_argument('--out',required=True);a=p.parse_args();run(a.plan,a.out)
