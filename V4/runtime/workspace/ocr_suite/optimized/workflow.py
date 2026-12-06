"""Three real recognition stages; isolated imports and no historical answers."""
from __future__ import annotations
import argparse
import builtins
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import importlib.abc
import io
import os
from pathlib import Path
import subprocess
import sys


class RejectExperiments(importlib.abc.MetaPathFinder):
    def find_spec(self,fullname,path=None,target=None):
        if fullname=='experiments' or fullname.startswith('experiments.'):
            raise ImportError('Recognition runtime rejects experimental module: '+fullname)
        return None


sys.meta_path.insert(0,RejectExperiments())
from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.scheduler import source_audit
from . import config as C

PROTOCOL={'name':'optimized_recognition_three_sequential_actual_stages:1.0',
          'stages':['actual_paid_P2_guarded_R_V_QR_firstpass','actual_gated_original_main_only','actual_source_gap_original_coverage'],
          'historical_predictions_online':False,'experimental_imports':False,'resume':False,'new_API_calls':0,
          'decisions':'Persist exact current observation and selected physical identities before target retrieval'}


@contextmanager
def current_predictions_only(out):
    root=Path(out).resolve();ob,oi=builtins.open,io.open
    def check(path,mode):
        if isinstance(path,(str,bytes,Path)) and not any(c in str(mode) for c in 'wax+'):
            p=Path(path).resolve()
            if p.name=='prediction.json' and not p.is_relative_to(root):
                raise RuntimeError('Historical prediction cannot be an online recognition input: '+str(p))
    def bo(path,mode='r',*a,**kw):check(path,mode);return ob(path,mode,*a,**kw)
    def io_(path,mode='r',*a,**kw):check(path,mode);return oi(path,mode,*a,**kw)
    builtins.open,io.open=bo,io_
    try:yield
    finally:builtins.open,io.open=ob,oi


def requests(config):
    return {r['request_id']:r for k in ('request_plan','supplemental_plan','u_plan','coverage_plan','vertical_plan') for r in G.load_request_plan(config[k])}


def run_stage(config,phase,previous=None,initial=None):
    stage=Path(config['out'])/phase;stage.mkdir(parents=True)
    cfg={**config,'out':str(stage),'workflow_root':config['out']}
    if previous:cfg['first_pass']=str(previous)
    if initial:cfg['initial_firstpass']=str(initial)
    E.write_json(stage/'config.json',cfg);E.write_json(stage/'protocol_before_predictions.json',{**PROTOCOL,'current_phase':phase})
    code=Path(__file__).resolve().parents[1]
    frozen={str(p):E.sha(p) for p in code.rglob('*.py')}
    for key in ('contract','request_plan','supplemental_plan','u_plan','coverage_plan','coverage_mapping','coverage_index','vertical_plan','vertical_mapping','vertical_index','qr_plan','inverse_mapping'):
        frozen[cfg[key]]=E.sha(cfg[key])
    frozen.update(cfg['derived_hashes'])
    E.write_json(stage/'input_code_freeze.json',frozen);audit=source_audit(cfg['source_root'])
    tags=[s['tag'] for s in E.contract(cfg['contract'])['segments']]
    def one(tag):
        with (stage/(tag+'.log')).open('w') as log:
            p=subprocess.run([sys.executable,'-B','-m','ocr_suite.optimized.workflow','worker','--config',str(stage/'config.json'),'--phase',phase,'--tag',tag],
                             cwd=cfg['subprocess_cwd'],env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT)
        if p.returncode:raise RuntimeError(str(stage/(tag+'.log')))
        return E.read_json(stage/'intermediate'/tag/'report.json')
    with ThreadPoolExecutor(max_workers=int(config.get('workers',2))) as pool:reports=list(pool.map(one,tags))
    if any(E.sha(p)!=sha for p,sha in frozen.items()) or source_audit(cfg['source_root'])!=audit:
        raise ValueError('Frozen recognition code/input changed')
    pages={};segments=[]
    for tag in tags:
        pages.update(E.read_json(stage/'intermediate'/tag/'prediction.json')['pages'])
        segments.append(E.read_json(stage/'intermediate'/tag/'execution_segment.json'))
    E.write_json(stage/'prediction.json',{'pages':pages,'version':PROTOCOL['name'],'phase':phase,'new_API_calls':0,'historical_answer_input':False})
    contract=E.read_json(cfg['contract']);contract['segments']=segments;E.write_json(stage/'execution_contract.json',contract)
    ids=sorted({i for r in reports for i in r['request_ids']});known=requests(cfg);unique={G.identity(known[i])[0]:known[i] for i in ids}
    E.write_json(stage/'request_schedule.json',{'request_ids':ids,'request_key_sha256s':sorted(unique),'only_actual_physical_observations_and_explicit_fallbacks':True})
    report={'status':'completed_nonresume_recognition_stage','phase':phase,'pages':len(pages),'segments':len(segments),'physical_keys':len(unique),
            'cold_API_CNY_cohort_closure':sum(G.price_fen(r) for r in unique.values())/100,'historical_prediction_input':False,
            'experimental_runtime_imports':False,'source_audit':audit,'new_API_calls':0,'global_cross_cohort_cost_requires_union':True}
    E.write_json(stage/'report.json',report)
    return stage


def run(path):
    config=C.load(path);out=Path(config['out'])
    if out.exists():raise ValueError('Nonresume recognition requires a fresh output directory')
    out.mkdir(parents=True);E.write_json(out/'input_config.json',config);E.write_json(out/'protocol_before_predictions.json',PROTOCOL)
    if not Path(config['subprocess_cwd']).is_dir():raise ValueError('Explicit isolated subprocess_cwd missing')
    with current_predictions_only(out):
        first=run_stage(config,'firstpass');main=run_stage(config,'main',first,first);final=run_stage(config,'coverage',main,first)
    E.write_json(out/'recognition_result.json',{'protocol':PROTOCOL,'prediction':str(final/'prediction.json'),
                 'execution_contract':str(final/'execution_contract.json'),'request_schedule':str(final/'request_schedule.json'),
                 'stages':[str(first),str(main),str(final)],'new_API_calls':0})
    print({'status':'completed_nonresume_recognition','result':str(out/'recognition_result.json')})


def worker(path,phase,tag):
    cfg=E.read_json(path)
    with current_predictions_only(cfg['workflow_root']):
        if phase=='firstpass':
            from .firstpass import worker as firstpass
            firstpass(cfg,tag)
        else:
            from .recovery import worker as recovery
            recovery(cfg,tag,phase)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['run','worker']);parser.add_argument('--config',required=True)
    parser.add_argument('--phase',choices=['firstpass','main','coverage']);parser.add_argument('--tag')
    args=parser.parse_args()
    if args.action=='run':run(args.config)
    else:worker(args.config,args.phase,args.tag)
