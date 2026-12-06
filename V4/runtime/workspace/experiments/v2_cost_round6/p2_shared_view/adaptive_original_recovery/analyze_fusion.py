"""Read-only frozen scoring and cold API accounting for a new first-pass fusion."""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
from ocr_suite.core import engine as E,u_gate as G
from .run import ROOT,BASE,STABLE


def run(label,gate='all_alnum_or_tax',mode='main_plus_coverage'):
    output=BASE/'adaptive_original_recovery'/label/gate/mode;byid={};ids=set();extra=set();before_ids=set();cohorts=[]
    def score(c):
        p=output/c
        if not (p/'report.json').exists():raise ValueError('Complete every cohort first')
        if not (p/'quality.json').exists():
            with (p/'quality.log').open('w') as f:r=subprocess.run([sys.executable,'-B','-m','experiments.v2_cost_round4.audit.acceptance_v11.quality','--prediction',str(p/'prediction.json'),'--cohort',c,'--out',str(p/'quality.json')],cwd=ROOT,stdout=f,stderr=subprocess.STDOUT)
            if r.returncode:raise RuntimeError(str(p/'quality.log'))
    with ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(score,['original','external','holdout']))
    for c in ['original','external','holdout']:
        p=output/c;cfg=E.read_json(p/'config.json');first=Path(cfg['first_pass']);firstcfg=E.read_json(first/'config.json')
        for key in ['request_plan','supplemental_plan','u_plan','coverage_plan','vertical_plan']:
            if firstcfg.get(key):byid.update({r['request_id']:r for r in G.load_request_plan(firstcfg[key])})
        for key in ['recovery_main_plan','recovery_coverage_plan','recovery_coverage_off_plan']:
            if cfg.get(key):byid.update({r['request_id']:r for r in G.load_request_plan(cfg[key])})
        schedule=E.read_json(p/'request_schedule.json');ids.update(schedule['request_ids']);extra.update(schedule['added_original_request_ids']);before_ids.update(E.read_json(first/'request_schedule.json')['request_ids'])
        q=E.read_json(p/'quality.json');r=E.read_json(p/'report.json');pred=E.read_json(p/'prediction.json')['pages'];old=E.read_json(STABLE/c/'prediction.json')['pages']
        cohorts.append({'cohort':c,'pages':r['pages'],'changed_page_ids':r['changed_page_ids'],'seal_changed_page_ids':r['seal_changed_page_ids'],
            'recovery_selected_actual_original_page_ids':r['actual_original_page_ids'],
            'recovered_page_objects_still_changed':sorted(pid for pid in r['actual_original_page_ids'] if pred[pid]!=old[pid]),
            'strict_frozen_quality':q['aggregate'],'per_page_CER_regressions':q['per_page_CER_regressions'],'keyfields_lost':q['previously_present_keyfields_lost'],
            'unscored_changed_pages':q['changed_pages_without_complete_body_reference']})
    unique={G.identity(byid[r])[0]:byid[r] for r in ids};before={G.identity(byid[r])[0]:byid[r] for r in before_ids};newkeys=set(unique)-set(before)
    groups=defaultdict(lambda:{'unique_requests':0,'billable_units':0,'fen':0})
    for r in unique.values():
        group=r['endpoint']+':'+r['kind']+(':original' if '_orig_scheme_a_' in r['request_id'] else '')
        groups[group]['unique_requests']+=1;groups[group]['billable_units']+=r.get('page_count',1) if r['kind']=='docparser' else 1;groups[group]['fen']+=G.price_fen(r)
    ledger=E.read_json(cfg['state_dir']+'/ledger.json')['requests']
    if any(ledger.get(k,{}).get('status')!='success' for k in unique):raise ValueError('Unsuccessful physical request in cold closure')
    result={'status':'development_fusion_not_yet_source_admitted','pages':sum(r['pages'] for r in cohorts),'full167_cold_API_CNY':sum(G.price_fen(r) for r in unique.values())/100,
        'firstpass_actual_cold_API_CNY':sum(G.price_fen(r) for r in before.values())/100,'additional_unique_original_recovery_CNY':sum(G.price_fen(unique[k]) for k in newkeys)/100,
        'actual_original_selected_page_count':sum(len(r['recovery_selected_actual_original_page_ids']) for r in cohorts),'unique_physical_requests':len(unique),
        'cost_components':dict(groups),'request_ids':sorted(ids),'request_key_sha256s':sorted(unique),'cohorts':cohorts,
        'logical_cross_cohort_aliases_deduplicated_only_by_actual_physical_identity':True,'all_success_receipts_verified_by_workers_and_ledger':True,
        'new_API_calls_in_replay':0,'tariff_unchanged_no_quota_discount':True,'under_20':sum(G.price_fen(r) for r in unique.values())<2000,'quality_admitted':False}
    E.write_json(output/'combined_report.json',result)
    print({k:v for k,v in result.items() if k in ['pages','full167_cold_API_CNY','firstpass_actual_cold_API_CNY','additional_unique_original_recovery_CNY','actual_original_selected_page_count','under_20']})
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--label',required=True);p.add_argument('--gate',default='all_alnum_or_tax');p.add_argument('--mode',default='main_plus_coverage');a=p.parse_args();run(a.label,a.gate,a.mode)
