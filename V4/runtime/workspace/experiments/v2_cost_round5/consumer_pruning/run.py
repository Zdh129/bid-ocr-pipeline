"""Zero-network R5 consumer gate replay; output only in the new experiment tree."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse,copy,json,shutil,subprocess,sys
from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.rules.quality import quality_guards
from .adapter import block_original_raw,original_empty_consumers
from .scanner import late_original_pre_call_decision as plan_original_empty

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'test_run/v2_cost_round5/consumer_pruning'
BASE=ROOT/'test_run/v2_cost_round4/integrated_1_1/runs'


def copy_line_cache(source,dest):
    for folder in ('lines_cache','renders300'):(dest/folder).mkdir(parents=True,exist_ok=True)
    for f in (source/'lines_cache').glob('*.json'):shutil.copy2(f,dest/'lines_cache'/f.name)


def worker(cohort,tag):
    E.install_offline_guard();config=E.read_json(BASE/cohort/'worker_config.json');selected=E.prepare_modules(config['source_root'])
    old=BASE/cohort/'intermediate'/tag;work=OUT/'orig_empty'/cohort/'intermediate'/tag;work.mkdir(parents=True,exist_ok=True)
    sg=E.read_json(old/'execution_segment.json');phase={'name':'planning','dropped':set()}
    original_plan=G.load_request_plan(config['request_plan']);supp=G.load_request_plan(config['supplemental_plan'])
    baseline_gate=E.read_json(old/'gate_plan.json');paid={int(q) for q,pid in sg['page_map'].items() if pid in baseline_gate['retained_U_paid_page_ids']}
    copy_line_cache(old/'lines',work/'lines')
    from baidu_ocr.postprocess import seal_fill_guard
    old_seal=seal_fill_guard.seal_boxes
    # The frozen variant has no guard: original route boxes are not consumed.
    import yaml
    variant=yaml.safe_load((selected/'config_方案E.yaml').read_text())['方案E']['variant']
    if variant.get('guard'):raise ValueError('Unsupported original route consumer')
    seal_fill_guard.seal_boxes=lambda doc,path:old_seal(doc,None)
    with block_original_raw(sg['orig_scheme_a'],phase) as reads:
        try:
            with G.scheduled_fill(baseline_gate,paid):c,base_log=E.make_scheme_e(sg,selected,work)
            pre,stacklog=E.run_stack(c,sg,selected,work,sg['p2_scheme_a'])
            decision=plan_original_empty(pre,E.read_json(sg['orig_b_doc']),sg['page_map'])
            E.write_json(work/'decision_before_original_response.json',decision)
        finally:seal_fill_guard.seal_boxes=old_seal
        phase.update(name='execute_after_frozen_decision',dropped=set(decision['dropped_local_pages']))
        with original_empty_consumers(sg['orig_scheme_a'],phase['dropped']) as skipped:
            with quality_guards(work/'quality',certificate=True,table=True,page_map=sg['page_map']):
                pred,log=E.run_v2(c,sg,selected,work)
    pages={sg['page_map'][q]:{**pg,'text':'\n'.join(s.get('text') or '' for s in pg['sections'])} for q,pg in pred.items()}
    # Baseline is opened only after the selection and candidate execution.
    baseline=E.read_json(BASE/cohort/'prediction.json')['pages']
    drops=[r['request_id'] for r in original_plan+supp if r.get('file_id',r.get('segment'))==tag and r.get('page') in phase['dropped']
           and '_orig_' in r['request_id'] and r['kind'] in {'scheme_a_main','coverage','coverage_retry'}]
    report={'tag':tag,'cohort':cohort,'pages':len(pages),'dropped_request_ids':drops,'dropped_local_pages':decision['dropped_local_pages'],
            'changed_page_ids':[pid for pid,pg in pages.items() if pg!=baseline[pid]],'all_page_objects_exact':all(pg==baseline[pid] for pid,pg in pages.items()),
            'original_response_read_audit':reads,'short_circuit_consumer_calls':skipped,'new_API_calls':0,'retained_upstream_B_P2_requests_still_billed':True,
            'original_route_metadata_recomputed_locally_or_retained_as_local_only':True,'observation_export_note':'No old original A or coverage observation may be emitted for omitted requests. This experimental replay verifies final recognition page objects, not raw observation identity.'}
    E.write_json(work/'prediction.json',{'pages':pages});E.write_json(work/'report.json',report)
    if report['changed_page_ids']:raise ValueError('Candidate changed output:'+str(report['changed_page_ids']))
    return report


def run(workers=3):
    OUT.mkdir(parents=True,exist_ok=True)
    from ocr_suite.core.request_cache import request_identity
    byid={};cohorts={};configs={}
    for co in ('original','external','holdout'):
        config=E.read_json(BASE/co/'worker_config.json');configs[co]=config
        for k in ('request_plan','supplemental_plan','u_plan'):
            for r in G.load_request_plan(config[k]):
                if r['request_id'] in byid and byid[r['request_id']]!=r:raise ValueError('Request ID conflict')
                byid[r['request_id']]=r
        cohorts[co]=E.read_json(BASE/co/'request_schedule.json')
    code_before={str(p):E.sha(p) for p in (ROOT/'ocr_suite').rglob('*.py')}
    cases=[(co,s['tag']) for co in cohorts for s in E.contract(configs[co]['contract'])['segments']]
    def one(case):
        co,tag=case;log=OUT/'orig_empty'/co/(tag+'.log');log.parent.mkdir(parents=True,exist_ok=True)
        with log.open('w') as output:
            result=subprocess.run([sys.executable,'-B','-m','experiments.v2_cost_round5.consumer_pruning.run','worker','--cohort',co,'--tag',tag],cwd=ROOT,stdout=output,stderr=subprocess.STDOUT)
        if result.returncode:raise RuntimeError('See '+str(log))
        return E.read_json(OUT/'orig_empty'/co/'intermediate'/tag/'report.json')
    with ThreadPoolExecutor(max_workers=workers) as pool:reports=list(pool.map(one,cases))
    if code_before!={str(p):E.sha(p) for p in (ROOT/'ocr_suite').rglob('*.py')}:raise ValueError('Production code changed')
    dropped={rid for r in reports for rid in r['dropped_request_ids']}
    selected={rid for sched in cohorts.values() for rid in sched['request_ids']}
    old={request_identity(byid[rid])[0]:byid[rid] for rid in selected};new={request_identity(byid[rid])[0]:byid[rid] for rid in selected-dropped}
    before=sum(G.price_fen(r) for r in old.values());after=sum(G.price_fen(r) for r in new.values())
    result={'status':'full167_exact_consumer_gate_replay','pages':sum(r['pages'] for r in reports),'all_page_objects_exact':all(r['all_page_objects_exact'] for r in reports),
            'before_cold_API_CNY':before/100,'after_cold_API_CNY':after/100,'saving_CNY':(before-after)/100,
            'dropped_logical_request_ids':sorted(dropped),'eliminated_cold_request_keys':sorted(old.keys()-new.keys()),
            'removed_request_keys_still_required_by_other_consumers':sorted({request_identity(byid[rid])[0] for rid in dropped}&new.keys()),
            'reports':reports,'production_code_sha256':code_before,'new_API_calls':0,'production_modified':False,
            'admission_scope':'Final page object regression only; source/source-raster image evidence must remain. Raw observations for unpaid original calls must not be fabricated.'}
    E.write_json(OUT/'orig_empty/report.json',result)
    for co in cohorts:
        ids=[rid for rid in cohorts[co]['request_ids'] if rid not in dropped]
        rows={request_identity(byid[rid])[0]:byid[rid] for rid in ids}
        E.write_json(OUT/'orig_empty'/co/'request_schedule.json',{'request_ids':ids,'request_key_sha256s':sorted(rows),'cold_list_price_cny':sum(G.price_fen(r) for r in rows.values())/100,
                    'dropped_request_ids':sorted(set(cohorts[co]['request_ids'])&dropped),'new_API_calls':0})
        pages={pid:pg for r in reports if r['cohort']==co for pid,pg in E.read_json(OUT/'orig_empty'/co/'intermediate'/r['tag']/'prediction.json')['pages'].items()}
        E.write_json(OUT/'orig_empty'/co/'prediction.json',{'pages':pages})
    print(json.dumps({k:result[k] for k in ('status','pages','before_cold_API_CNY','after_cold_API_CNY','saving_CNY','dropped_logical_request_ids')},ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['run','worker']);p.add_argument('--cohort');p.add_argument('--tag');p.add_argument('--workers',type=int,default=3);a=p.parse_args()
    run(a.workers) if a.action=='run' else worker(a.cohort,a.tag)
