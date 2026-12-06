"""Full167 replay of the two independently frozen no-op consumer proofs."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse,builtins,io,json,subprocess,sys
from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.scheduler import source_audit
from ocr_suite.core.request_cache import request_identity
from . import run as original

ROOT,OUT,BASE=original.ROOT,original.OUT,original.BASE


def worker(cohort,tag):
    E.install_offline_guard()
    config=E.read_json(BASE/cohort/'worker_config.json')
    selected=E.prepare_modules(config['source_root'])
    sg=E.read_json(BASE/cohort/'intermediate'/tag/'execution_segment.json')
    gate=E.read_json(BASE/cohort/'intermediate'/tag/'gate_plan.json')
    paid={int(q) for q,pid in sg['page_map'].items() if pid in gate['retained_U_paid_page_ids']}
    from .scanner import vertical_pre_call_decision
    scan_work=OUT/'combined'/'fresh_scanner'/cohort/tag
    original.copy_line_cache(BASE/cohort/'intermediate'/tag/'lines',scan_work/'lines')
    staged,decision=vertical_pre_call_decision(sg,selected,scan_work,gate=gate,paid=paid,
        requests=G.load_request_plan(config['supplemental_plan']),state_dir=config['state_dir'])
    drop_pages=set(decision['dropped_local_pages'])
    api=E.read_json(config['supplemental_plan'])
    vertical=[r for r in api['requests'] if r.get('segment')==tag and r['kind']=='vertical' and r['page'] in drop_pages]
    source_segment=(BASE/cohort/'intermediate'/tag/'execution_segment.json').resolve()
    old_read=E.read_json;target_files=set()
    if vertical:
        sg=old_read(source_segment);target_files.add(Path(sg['vertical_results']).resolve())
        for req in vertical:
            target_files.add((Path(config['state_dir'])/'responses'/(request_identity(req)[0]+'.json')).resolve())
            for key in ('canonical_raw_output','api_raw_output'):
                if req.get(key):target_files.add(Path(req[key]).resolve())
    def read(path):
        obj=old_read(path)
        if Path(path).resolve()==source_segment and drop_pages:
            return staged
        return obj
    old_open,old_io=builtins.open,io.open;blocked=[]
    def check(file,mode):
        if isinstance(file,(str,bytes,Path)) and ('r' in str(mode) or '+' in str(mode)) and Path(file).resolve() in target_files:
            blocked.append(str(file));raise RuntimeError('Deleted vertical response read forbidden: '+str(file))
    def op(file,mode='r',*a,**kw):check(file,mode);return old_open(file,mode,*a,**kw)
    def iop(file,mode='r',*a,**kw):check(file,mode);return old_io(file,mode,*a,**kw)
    original.OUT=OUT/'combined';E.read_json=read;builtins.open,io.open=op,iop
    try:result=original.worker(cohort,tag)
    finally:E.read_json=old_read;builtins.open,io.open=old_open,old_io
    result['dropped_request_ids']=sorted(set(result['dropped_request_ids'])|{r['request_id'] for r in vertical})
    result['omitted_vertical_local_pages']=sorted(drop_pages)
    result['omitted_vertical_response_read_attempts']=blocked
    result['vertical_proof_sources']={str(scan_work/'fresh_consumer_decision.json'):E.sha(scan_work/'fresh_consumer_decision.json')}
    result['upstream_proof_dependency_note']='Both proofs recompute actual staged states before target reads. Every B/P2 and each retained original/coverage/reread request remains billed.'
    E.write_json(OUT/'combined'/'orig_empty'/cohort/'intermediate'/tag/'report.json',result)
    return result


def run(workers=3):
    OUT.mkdir(parents=True,exist_ok=True);byid={};schedules={};configs={};source_before={}
    source_files=list((ROOT/'experiments/v2_cost_round5/consumer_pruning').glob('*.py'))+list((ROOT/'ocr_suite').rglob('*.py'))
    code_before={str(p):E.sha(p) for p in source_files}
    for co in ('original','external','holdout'):
        config=E.read_json(BASE/co/'worker_config.json');configs[co]=config;schedules[co]=E.read_json(BASE/co/'request_schedule.json')
        source_before[co]=source_audit(config['source_root'])
        for name in ('request_plan','supplemental_plan','u_plan'):
            for req in G.load_request_plan(config[name]):
                if req['request_id'] in byid and byid[req['request_id']]!=req:raise ValueError('Conflicting request ID')
                byid[req['request_id']]=req
    cases=[(co,s['tag']) for co in configs for s in E.contract(configs[co]['contract'])['segments']]
    def one(case):
        co,tag=case;log=OUT/'combined'/co/(tag+'.log');log.parent.mkdir(parents=True,exist_ok=True)
        with log.open('w') as output:p=subprocess.run([sys.executable,'-B','-m','experiments.v2_cost_round5.consumer_pruning.combined','worker','--cohort',co,'--tag',tag],cwd=ROOT,stdout=output,stderr=subprocess.STDOUT)
        if p.returncode:raise RuntimeError('See '+str(log))
        return E.read_json(OUT/'combined'/'orig_empty'/co/'intermediate'/tag/'report.json')
    with ThreadPoolExecutor(max_workers=workers) as pool:reports=list(pool.map(one,cases))
    assert code_before=={str(p):E.sha(p) for p in source_files}
    assert all(source_before[co]==source_audit(configs[co]['source_root']) for co in configs)
    drop={rid for row in reports for rid in row['dropped_request_ids']};ids={rid for s in schedules.values() for rid in s['request_ids']}
    old={request_identity(byid[rid])[0]:byid[rid] for rid in ids};new={request_identity(byid[rid])[0]:byid[rid] for rid in ids-drop}
    result={'status':'full167_combined_consumer_proofs_replay_passed','pages':sum(r['pages'] for r in reports),'all_page_objects_exact':all(r['all_page_objects_exact'] for r in reports),
            'before_cold_API_CNY':sum(G.price_fen(r) for r in old.values())/100,'after_cold_API_CNY':sum(G.price_fen(r) for r in new.values())/100,
            'saving_CNY':(sum(G.price_fen(r) for r in old.values())-sum(G.price_fen(r) for r in new.values()))/100,
            'dropped_logical_request_ids':sorted(drop),'eliminated_unique_cold_keys':sorted(old.keys()-new.keys()),
            'removed_keys_still_required_by_other_requests':sorted({request_identity(byid[rid])[0] for rid in drop}&new.keys()),
            'dropped_requests_with_unchanged_required_response_identity':False,
            'new_API_calls':0,'production_modified':False,'reference_files_read_by_selection':False,
            'code_sha256':code_before,'frozen_source_audits':source_before,'reports':reports,
            'export_requirement':'Keep source/raster evidence. Mark omitted original/coverage/vertical observations as not_requested_no_consumer. Do not emit their old words/probabilities or claim empty OCR success.',
            'proof_limit':'Conditional on frozen suite1.1 consumer implementations and their page-local behavior. Changes to these modules require re-running the gate proof and all-object regression.'}
    for co in schedules:
        folder=OUT/'combined'/co;folder.mkdir(parents=True,exist_ok=True)
        kept=[rid for rid in schedules[co]['request_ids'] if rid not in drop];unique={request_identity(byid[rid])[0]:byid[rid] for rid in kept}
        E.write_json(folder/'request_schedule.json',{'request_ids':kept,'request_key_sha256s':sorted(unique),'cold_list_price_cny':sum(G.price_fen(r) for r in unique.values())/100,
                     'dropped_request_ids':sorted(set(schedules[co]['request_ids'])&drop),'new_API_calls':0})
        pages={pid:pg for report in reports if report['cohort']==co for pid,pg in E.read_json(OUT/'combined'/'orig_empty'/co/'intermediate'/report['tag']/'prediction.json')['pages'].items()}
        E.write_json(folder/'prediction.json',{'pages':pages})
    E.write_json(OUT/'combined/report.json',result)
    print(json.dumps({k:result[k] for k in ('status','pages','all_page_objects_exact','before_cold_API_CNY','after_cold_API_CNY','saving_CNY')},ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['run','worker']);p.add_argument('--cohort');p.add_argument('--tag');p.add_argument('--workers',type=int,default=3);a=p.parse_args()
    run(a.workers) if a.action=='run' else worker(a.cohort,a.tag)
