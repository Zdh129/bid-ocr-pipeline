"""Pre-response scan for B-only vertical text; no target OCR payload opened."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse,builtins,copy,io,json,subprocess,sys
from ocr_suite.core import engine as E,u_gate as G
from .adapter import simulate_B_only_vertical
from .run import ROOT,OUT,BASE


def worker(cohort,tag):
    E.install_offline_guard();config=E.read_json(BASE/cohort/'worker_config.json');selected=E.prepare_modules(config['source_root'])
    old=BASE/cohort/'intermediate'/tag;work=OUT/'vertical_preflight'/cohort/tag;work.mkdir(parents=True,exist_ok=True)
    sg=E.read_json(old/'execution_segment.json');api=E.read_json(config['supplemental_plan'])
    srcpath=Path(api['source_plan']);srcpath=srcpath if srcpath.is_absolute() else Path(config['supplemental_plan']).parent/srcpath
    sources={r['request_id']:r for r in E.read_json(srcpath)['requests']}
    requests=[r for r in api['requests'] if r.get('segment')==tag and r['kind']=='vertical']
    groups={}
    for req in requests:
        src=sources[req['request_id']];groups.setdefault(src['strip_id'],{**src['unit'],'reads':{},'best':None})
    geom=work/'pre_response_geometry_only.json';E.write_json(geom,{'units':list(groups.values()),'_purpose':'local strip metadata only, not a claimed OCR response'})
    staged={**sg,'vertical_results':str(geom)}
    original_gate=E.read_json(old/'gate_plan.json');paid={int(q) for q,pid in sg['page_map'].items() if pid in original_gate['retained_U_paid_page_ids']}
    from baidu_ocr.postprocess import vertical_margin as V
    original_apply=V.apply;capture={}
    def observing(doc,units,log,marker_text=False):
        V.apply=original_apply
        try:capture.update(simulate_B_only_vertical(doc,units))
        finally:V.apply=observing
        return original_apply(doc,units,log,marker_text=marker_text)
    # Block aggregate and every per-request vertical response, including ledger.
    from ocr_suite.core.request_cache import request_identity
    forbidden={Path(sg['vertical_results']).resolve()}
    for req in requests:
        forbidden.add((Path(config['state_dir'])/'responses'/(request_identity(req)[0]+'.json')).resolve())
        for key in ('api_raw_output','canonical_raw_output'):
            if req.get(key):forbidden.add(Path(req[key]).resolve())
    old_open,old_io=builtins.open,io.open;attempts=[]
    def check(file,mode):
        if isinstance(file,(str,bytes,Path)) and ('r' in str(mode) or '+' in str(mode)) and Path(file).resolve() in forbidden:
            attempts.append(str(file));raise RuntimeError('Target vertical result is forbidden before selection')
    def op(file,mode='r',*a,**kw):check(file,mode);return old_open(file,mode,*a,**kw)
    def iop(file,mode='r',*a,**kw):check(file,mode);return old_io(file,mode,*a,**kw)
    builtins.open,io.open,V.apply=op,iop,observing
    try:
        with G.scheduled_fill(original_gate,paid):E.make_scheme_e(staged,selected,work)
    finally:builtins.open,io.open,V.apply=old_open,old_io,original_apply
    result={'cohort':cohort,'tag':tag,'pages':len(sg['page_map']),'vertical_logical_requests':len(requests),'strip_count':len(groups),
            **capture,'candidate_page_ids':[sg['page_map'][str(p)] for p in capture.get('all_B_inside_local_pages',[])],
            'target_response_read_attempts':attempts,'target_response_reads':0,'new_API_calls':0,
            'next_required_proof':'For these pages independently derive pre-dedup output and prove no possible deletion pairs; do not omit based on B-only vertical_margin alone.'}
    E.write_json(work/'report.json',result);return result


def run(workers=3):
    cases=[]
    for co in ('original','external','holdout'):
        config=E.read_json(BASE/co/'worker_config.json')
        cases.extend((co,s['tag']) for s in E.contract(config['contract'])['segments'])
    def one(case):
        co,tag=case;log=OUT/'vertical_preflight'/co/(tag+'.log');log.parent.mkdir(parents=True,exist_ok=True)
        with log.open('w') as out:p=subprocess.run([sys.executable,'-B','-m','experiments.v2_cost_round5.consumer_pruning.vertical_scan','worker','--cohort',co,'--tag',tag],cwd=ROOT,stdout=out,stderr=subprocess.STDOUT)
        if p.returncode:raise RuntimeError('See '+str(log))
        return E.read_json(OUT/'vertical_preflight'/co/tag/'report.json')
    with ThreadPoolExecutor(max_workers=workers) as pool:reports=list(pool.map(one,cases))
    result={'status':'completed_all167_pre_response_vertical_consumer_scan','pages':sum(r['pages'] for r in reports),'candidate_page_ids':[p for r in reports for p in r['candidate_page_ids']],
            'vertical_logical_requests':sum(r['vertical_logical_requests'] for r in reports),'strips':sum(r['strip_count'] for r in reports),'reports':reports,'new_API_calls':0}
    E.write_json(OUT/'vertical_preflight/report.json',result);print(json.dumps({k:v for k,v in result.items() if k!='reports'},ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['run','worker']);p.add_argument('--cohort');p.add_argument('--tag');p.add_argument('--workers',type=int,default=3);a=p.parse_args()
    run(a.workers) if a.action=='run' else worker(a.cohort,a.tag)
