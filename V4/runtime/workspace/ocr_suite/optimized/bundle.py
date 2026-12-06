"""Public 1.2 composition: explicit guarded recognition, local review and export."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import copy
from pathlib import Path
import os
import subprocess
import sys
import time

from ocr_suite.core import engine as E,u_gate as G
from ocr_suite import __version__
from .workflow import PROTOCOL as WORKFLOW_PROTOCOL,current_predictions_only

POLICY='v2_optimized_1_2'
POLICIES={'recognition_policy':POLICY,'quality_mode':'both','retry_mode':'bounded',
          'coverage_mode':'pack','vertical_mode':'pack','guard_mode':'numeric_image',
          'original_recovery_policy':'sequential_main_then_source_gap_coverage',
          'local_comparison_policy':'derived_paid_P2_main_only',
          'export_policy':'actual_paid_packed_mixed'}
PACK_PATHS=('coverage_plan','coverage_mapping','coverage_index','vertical_plan','vertical_mapping','vertical_index','qr_plan','inverse_mapping')
COHORT_PATHS=('contract','manifest','request_plan','supplemental_plan','u_plan','geometry_cache_root','source_extraction')


def resolve_config(path,output=None):
    path=Path(path).resolve();config=copy.deepcopy(E.read_json(path))
    if config.get('schema_version')!='ocr-suite-config:1.0.0':raise ValueError('Unsupported recognition configuration schema')
    for key,value in POLICIES.items():
        if config.get(key)!=value:raise ValueError('Unknown or omitted 1.2 policy: '+key)
    unknown=[k for k in config if k.endswith('_policy') and k not in POLICIES]
    if unknown:raise ValueError('Unknown recognition policy fields: '+', '.join(unknown))
    root=(path.parent/config.get('workspace_root','.')).resolve()
    config['workspace_root']=str(root)
    for name in ('source_root','state_dir','output','model_default_config')+PACK_PATHS:
        if not config.get(name):raise ValueError('Required explicit 1.2 path omitted: '+name)
        config[name]=str((root/config[name]).resolve())
        if name!='output' and not Path(config[name]).exists():raise ValueError('Configured input does not exist: '+name)
    if output:config['output']=str(Path(output).resolve())
    seen=set();names=set()
    for cohort in config.get('cohorts',[]):
        if set(cohort)&{'compare_prediction','compare_intermediate'}:raise ValueError('Historical predictions are not online 1.2 configuration inputs')
        name=cohort.get('name')
        if name not in ('original','external','holdout') or name in names:raise ValueError('Explicit three unique benchmark cohorts required')
        names.add(name)
        for field in COHORT_PATHS:
            if field=='source_extraction' and not cohort.get(field):continue
            if not cohort.get(field):raise ValueError('Required cohort input omitted: '+field)
            cohort[field]=str((root/cohort[field]).resolve())
            if not Path(cohort[field]).exists():raise ValueError('Configured cohort input missing: '+field)
        rows=E.read_json(cohort['manifest']);pages={r['page_id'] for r in rows}
        contract=E.contract(cohort['contract']);actual=[pid for sg in contract['segments'] for pid in sg['page_map'].values()]
        if pages&seen or len(rows)!=len(pages) or len(actual)!=len(set(actual)) or pages!=set(actual):
            raise ValueError('Configured source page identities differ')
        seen|=pages
        if cohort.get('local_review')!=(name=='holdout'):raise ValueError('1.2 benchmark local-review scope must preserve original holdout-only policy')
    if names!={'original','external','holdout'}:raise ValueError('All benchmark cohorts must be explicit')
    runtime=config.get('local_runtime')
    if not runtime:raise ValueError('Holdout local review requires explicit model/runtime inputs')
    for field in ('dependency_path','model_protocol'):
        if not runtime.get(field):raise ValueError('Local runtime path omitted: '+field)
        runtime[field]=str((root/runtime[field]).resolve())
    if not runtime.get('model_protocol_sha256') or runtime.get('variant')!='default_cpu':
        raise ValueError('Frozen default CPU local model protocol is required')
    return config


def _recognition_config(config,cohort,out,cwd):
    forbidden=[]
    for row in config['cohorts']:
        forbidden.extend(str(Path(s['orig_scheme_a'])/'raw') for s in E.contract(row['contract'])['segments'])
    hashes={}
    for key in ('coverage_index','vertical_index'):
        for row in E.read_json(config[key])['responses'].values():hashes[row['canonical_response']]=E.sha(row['canonical_response'])
    return {**{k:config[k] for k in ('source_root','state_dir','coverage_mode','vertical_mode','guard_mode')+PACK_PATHS},
            **{k:cohort[k] for k in ('contract','request_plan','supplemental_plan','u_plan','geometry_cache_root')},
            'cohort':cohort['name'],'out':str(out),'subprocess_cwd':str(cwd),'workers':int(config.get('workers',2)),
            'all_original_raw_prefixes':forbidden,'derived_hashes':hashes}


def _compose(config,resume=False):
    if resume:raise ValueError('Optimized 1.2 composition requires a fresh nonresume output')
    # New packed/mixed export is required before starting a long recognition run.
    from .exporters.corpus import export_runs
    out=Path(config['output'])
    if out.exists():raise ValueError('Optimized composition requires a fresh output; use --output with a new directory')
    out.mkdir(parents=True);cwd=out/'runtime_cwd';cwd.mkdir();started=time.monotonic()
    E.write_json(out/'resolved_config.json',config);E.write_json(out/'protocol_before_predictions.json',{'policy':POLICIES,'workflow':WORKFLOW_PROTOCOL})
    code=Path(__file__).resolve().parents[1];code_root=code.parent
    frozen={str(p):E.sha(p) for p in code.rglob('*.py')}
    ledger=Path(config['state_dir'])/'ledger.json';ledger_sha=E.sha(ledger)
    for key in PACK_PATHS:frozen[config[key]]=E.sha(config[key])
    E.write_json(out/'input_code_freeze.json',frozen)
    def recognize(cohort):
        name=cohort['name'];cfg=_recognition_config(config,cohort,out/'recognition'/name,cwd)
        path=out/'recognition_configs'/f'{name}.json';E.write_json(path,cfg)
        env=os.environ.copy();env['PYTHONPATH']=str(code_root);env['PYTHONDONTWRITEBYTECODE']='1'
        with (out/f'{name}_recognition.log').open('w') as log:
            p=subprocess.run([sys.executable,'-B','-m','ocr_suite.optimized.workflow','run','--config',str(path)],cwd=cwd,env=env,stdout=log,stderr=subprocess.STDOUT)
        if p.returncode:raise RuntimeError(str(out/f'{name}_recognition.log'))
        return name
    with ThreadPoolExecutor(max_workers=int(config.get('cohort_workers',3))) as pool:names=list(pool.map(recognize,config['cohorts']))
    protected=[str(out/'recognition'/co['name']/'coverage'/field) for co in config['cohorts'] for field in ('prediction.json','request_schedule.json','execution_contract.json')]
    local_root=None
    for cohort in config['cohorts']:
        if not cohort['local_review']:continue
        from .local_review import run as fresh_local_review
        final=out/'recognition'/cohort['name']/'coverage';rcfg=E.read_json(final/'config.json')
        local_root=out/'local_review'/cohort['name']
        lcfg={**{k:rcfg[k] for k in ('state_dir','all_original_raw_prefixes','request_plan','supplemental_plan','u_plan','coverage_plan','vertical_plan')},
              'out':str(local_root),'manifest':cohort['manifest'],'execution_contract':str(final/'execution_contract.json'),
              'request_schedule':str(final/'request_schedule.json'),'local_runtime':config['local_runtime'],
              'model_default_config':config['model_default_config'],'protected_recognition_files':protected,'audit_rate':.1}
        E.write_json(out/'local_review_configs'/f'{cohort["name"]}.json',lcfg);fresh_local_review(lcfg)
    # Actual packed/mixed export is a mandatory explicit implementation boundary.
    # Never fall back to the old original-A exporter/local-comparison code.
    exported=export_runs(out/'recognition',out/'bundle',local_review_root=local_root)
    if E.sha(ledger)!=ledger_sha or any(E.sha(path)!=sha for path,sha in frozen.items()):
        raise ValueError('Frozen code/input or cloud ledger changed during 1.2 composition')
    evidence=exported['evidence_first_import']
    report={'status':'passed','software_version':__version__,'recognition_policy':POLICY,'recognition_cohorts':names,'export':exported,
            'page_count':exported['page_count'],'source_files':evidence['source_files'],
            'physical_identity_count':exported['physical_identity_count'],'cold_API_list_price_CNY':exported['cold_API_list_price_CNY'],
            'evidence_nodes':evidence['total_nodes'],'evidence_edges':evidence['total_edges'],
            'local_auxiliary_pages':exported['local_auxiliary_pages'],
            'suite_index':str(out/'bundle/suite_index.json'),'portable_reader':str(out/'bundle/suite_reader.py'),
            'local_review':str(local_root) if local_root else None,'main_outputs_automatically_corrected':False,
            'cloud_ledger_unchanged':True,'new_API_calls':0,'elapsed_seconds':time.monotonic()-started}
    E.write_json(out/'suite_report.json',report);print(report);return report


def run(config_path,output=None,resume=False):
    config=resolve_config(config_path,output)
    with current_predictions_only(config['output']):
        return _compose(config,resume)
