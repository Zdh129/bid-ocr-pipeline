"""Post-route comparison and exact frozen-tariff physical request accounting."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
from ocr_suite.core import engine as E,u_gate as G
from .run import ROOT,BASE,STABLE


def run():
    folder=BASE/'adaptive_original_recovery/v1';byid={}
    for c in ['original','external','holdout']:
        cfg=E.read_json(STABLE/c/'worker_config.json')
        for key in ['request_plan','supplemental_plan','u_plan']:byid.update({r['request_id']:r for r in G.load_request_plan(cfg[key])})
    tasks=[(g,m,c,folder/g/m/c) for g in ['critical_or_tax','all_alnum_or_tax'] for m in ['main_only','main_plus_coverage'] for c in ['original','external','holdout']]
    if any(not (p/'report.json').exists() for g,m,c,p in tasks):raise ValueError('All four full167 routes must complete before final analysis')
    def quality(t):
        g,m,c,p=t
        if not (p/'quality.json').exists():
            with (p/'quality.log').open('w') as f:
                r=subprocess.run([sys.executable,'-B','-m','experiments.v2_cost_round4.audit.acceptance_v11.quality','--prediction',str(p/'prediction.json'),'--cohort',c,'--out',str(p/'quality.json')],cwd=ROOT,stdout=f,stderr=subprocess.STDOUT)
            if r.returncode:raise RuntimeError(str(p/'quality.log'))
    with ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(quality,tasks))
    result={'scope':167,'new_API_calls':0,'tariff':'Frozen per-success physical request keys, no free/prepaid/warm discounts','variants':[]}
    for g in ['critical_or_tax','all_alnum_or_tax']:
        for m in ['main_only','main_plus_coverage']:
            ids=set();extra=set();sources=[];cohorts=[]
            for c in ['original','external','holdout']:
                p=folder/g/m/c;schedule=E.read_json(p/'request_schedule.json');ids.update(schedule['request_ids']);extra.update(schedule['added_original_request_ids'])
                r=E.read_json(p/'report.json');q=E.read_json(p/'quality.json');sources+=r['actual_original_page_ids']
                old=E.read_json(STABLE/c/'prediction.json')['pages'];pred=E.read_json(p/'prediction.json')['pages']
                recovered_changed=[pid for pid in r['actual_original_page_ids'] if pred[pid]!=old[pid]]
                cohorts.append({'cohort':c,'pages':r['pages'],'changed_page_ids':r['changed_page_ids'],'seal_changed_page_ids':r['seal_changed_page_ids'],
                    'recovered_page_objects_still_different_from_1_1':recovered_changed,
                    'strict_frozen_quality':q['aggregate'],'per_page_CER_regressions':q['per_page_CER_regressions'],'keyfields_lost':q['previously_present_keyfields_lost'],
                    'unscored_changes_require_source_review':q['changed_pages_without_complete_body_reference']})
            unique={G.identity(byid[r])[0]:byid[r] for r in ids};basekeys={G.identity(byid[r])[0] for r in ids-extra};newkeys=set(unique)-basekeys
            groups=defaultdict(lambda:{'unique_requests':0,'billable_units':0,'fen':0})
            for key,r in unique.items():
                group=(r['endpoint'] if r['kind']=='docparser' else r['kind'])+(':original' if '_orig_scheme_a_' in r['request_id'] else '')
                groups[group]['unique_requests']+=1;groups[group]['billable_units']+=r.get('page_count',1) if r['kind']=='docparser' else 1;groups[group]['fen']+=G.price_fen(r)
            row={'gate_kind':g,'recovery_mode':m,'full167_cold_API_CNY':sum(G.price_fen(r) for r in unique.values())/100,
                'actual_original_selected_pages':sources,'actual_original_page_count':len(sources),'additional_unique_physical_requests':len(newkeys),
                'additional_fallback_CNY':sum(G.price_fen(unique[k]) for k in newkeys)/100,'cost_components':dict(groups),'unique_request_keys':sorted(unique),
                'all_original_request_ids':sorted(extra),'all_request_ids':sorted(ids),'cohorts':cohorts,
                'physical_P2_coverage_vertical_packing_not_included':True,'quality_admitted':False}
            E.write_json(folder/g/m/'combined_report.json',row);result['variants'].append(row)
    E.write_json(folder/'comparison.json',result)
    print([{k:v for k,v in row.items() if k in ['gate_kind','recovery_mode','full167_cold_API_CNY','actual_original_page_count','additional_fallback_CNY']} for row in result['variants']])


if __name__=='__main__':run()
