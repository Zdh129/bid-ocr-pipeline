"""One explicit entry for all configured mixed/packed cohorts and their evidence."""
from __future__ import annotations
import argparse
import hashlib
import importlib.util
import inspect
import json
from pathlib import Path
import shutil

from . import common as S
from .risk_export import export
from ocr_suite.core import engine as E,u_gate as G
from ocr_suite import __version__
from ocr_suite.core.request_cache import LedgerReceiptCache


def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def iter_pages(index_path,expected_project_key=None,verify_hashes=True):
    path=Path(index_path).resolve();root=path.parent;index=read(path);seen=set()
    paid=index['physical_request_manifest'];paidpath=(root/paid['path']).resolve()
    if not paidpath.is_relative_to(root) or (verify_hashes and sha(paidpath)!=paid['sha256']):raise ValueError('Paid physical request manifest SHA changed')
    for cohort in index['cohorts']:
        refs=[]
        for name in ('index','reader'):
            item=cohort[name];child=(root/item['path']).resolve()
            if not child.is_relative_to(root) or (verify_hashes and sha(child)!=item['sha256']):raise ValueError('Cohort reader/index SHA changed')
            refs.append(child)
        spec=importlib.util.spec_from_file_location('_optimized_cohort_'+sha(refs[1])[:12],refs[1]);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        count=0
        for record in module.iter_round3_pages(refs[0],expected_project_key,verify_hashes):
            if record['page_id'] in seen:raise ValueError('Cross-cohort duplicate page identity')
            seen.add(record['page_id']);count+=1;record['cohort_name']=cohort['name'];yield record
        if count!=cohort['page_count']:raise ValueError('Cohort page coverage changed')
    if len(seen)!=index['page_count']:raise ValueError('Full configured page coverage changed')


def physical_manifest(configs):
    chosen={};aliases={};cache=LedgerReceiptCache(configs[0]['state_dir'])
    for config in configs:
        known={r['request_id']:r for name in ('request_plan','supplemental_plan','u_plan','coverage_plan','vertical_plan') for r in G.load_request_plan(config[name])}
        for rid in S.read(Path(config['out'])/'request_schedule.json')['request_ids']:
            request=known[rid];key,identity=G.identity(request)
            if key in chosen and G.price_fen(chosen[key])!=G.price_fen(request):raise ValueError('Aliased actual request has inconsistent page billing units')
            chosen[key]=request;aliases.setdefault(key,[]).append({'cohort':config['cohort'],'request_id':rid})
    rows=[]
    for key,request in sorted(chosen.items()):
        cache.get_request(request,verify_input=True)
        rows.append({'key':key,'endpoint':request['endpoint'],'params':request['params'],'input_sha256':request['input_sha256'],
            'actual_input_file':S.ref(request.get('pdf_path') if request['kind']=='docparser' else request['image_path']),
            'actual_receipt':S.ref(Path(configs[0]['state_dir'])/'responses'/(key+'.json')),'cold_list_price_fen':G.price_fen(request),
            'billable_page_units':int(request['page_count']) if request['kind']=='docparser' else 1,'actual_scheduled_aliases':aliases[key]})
    return {'schema':'actual-physical-request-closure:1.0','physical_identity_count':len(rows),'cold_API_list_price_CNY':sum(r['cold_list_price_fen'] for r in rows)/100,
        'identity_policy':'exact endpoint + options + submitted byte SHA; one physical key counted once, including retained probes/fallbacks',
        'cost_exclusions':['free quota or package discount','invoice reconciliation','local compute and manual review cost'],
        'cold_scope':'required real successful physical identity closure replay; validation makes no new cloud submissions',
        'QR_policy':'logical graphics exclusions may remain as surplus pixels in paid complete shared V parents; no per-tile cost subtraction',
        'requests':rows,'new_API_calls':0}


def export_runs(runs_root,output,local_review_root=None):
    runs_root=Path(runs_root).resolve();output=Path(output).resolve()
    if output.exists():raise ValueError('Use a fresh output directory')
    # The caller explicitly selects its authorized output; child exports share this boundary.
    S.OUT=output;output.mkdir(parents=True);configs=[];cohorts=[]
    for name in ('original','external','holdout'):
        run=runs_root/name/'coverage';config=S.read(run/'config.json');configs.append(config)
        config={**config,'_export_work_root':str(output.parent/(output.name+'_build')/name)}
        if local_review_root and name=='holdout':
            local=Path(local_review_root).resolve();aux=local/'auxiliary_reviews.json'
            if not aux.is_file():raise ValueError('Configured fresh local review is not complete')
            config={**config,'_auxiliary_reviews_file':str(aux)}
        contract=run/'execution_contract.json';manifest=E.contract(contract)['manifest_path'];extraction=Path(manifest).parent/'source_extraction.json'
        result=export(run/'prediction.json',manifest,contract,output/name/'handoff',config,extraction if extraction.is_file() else None)
        cohorts.append({'name':name,'page_count':result['pages'],'index':{'path':name+'/handoff/round3_index.json','sha256':S.sha(output/name/'handoff/round3_index.json')},
            'reader':{'path':name+'/handoff/round3_reader.py','sha256':S.sha(output/name/'handoff/round3_reader.py')}})
        if local_review_root and name=='holdout':shutil.copytree(Path(local_review_root),output/name/'local_review')
    paid=physical_manifest(configs);S.write(output/'physical_request_manifest.json',paid)
    code='"""Portable full mixed/packed suite reader; standard library only."""\nfrom __future__ import annotations\nimport hashlib\nimport importlib.util\nimport json\nfrom pathlib import Path\n\n'
    code+='\n\n'.join(inspect.getsource(f) for f in (read,sha,iter_pages));(output/'suite_reader.py').write_text(code,encoding='utf-8')
    local=lambda name:{'path':name,'sha256':S.sha(output/name)}
    index={'schema_version':'ocr-suite-bundle:1.0.0','software_version':__version__,'page_count':sum(c['page_count'] for c in cohorts),
        'coverage_scope':'complete configured source pages; API, local auxiliary evidence and human review statuses remain separate',
        'cohorts':cohorts,'reader':local('suite_reader.py'),'physical_request_manifest':local('physical_request_manifest.json'),
        'human_review_status':'unreviewed','final_bid_pagination':'not_generated'}
    S.write(output/'suite_index.json',index);records=list(iter_pages(output/'suite_index.json'))
    with (output/'final_text.jsonl').open('w',encoding='utf-8') as stream:
        for record in records:stream.write(json.dumps({k:record[k] for k in ('page_id','cohort_name','source_sha256','original_source','source_page','final_text','seal_text')},ensure_ascii=False)+'\n')
    from ocr_suite.bundle import fixed_audit_sample
    from ocr_suite.evidence.api import build_evidence_store
    S.write(output/'review_sample.json',fixed_audit_sample(records,.15))
    indexes=[output/c['name']/'handoff/integrated_index.json' for c in cohorts];extras={r['page_id']:r['quality_views'] for r in records}
    profile={'recognition_version':'ocr_suite:'+__version__,'source_policy':'actual paid parent→lossless tile→canonical crop→page mapping; per-page actual original risk recovery',
        'local_role':'optional auxiliary review only, never a second original OCR observation','export_code_sha256':{str(p.relative_to(Path(__file__).parent)):S.sha(p) for p in Path(__file__).parent.glob('*.py')}}
    cold=build_evidence_store(indexes,output/'evidence_store',processing_profile=profile,extras_by_page=extras)
    warm=build_evidence_store(indexes,output/'evidence_store',processing_profile=profile,extras_by_page=extras)
    if warm['nodes_inserted'] or warm['assets_built']:raise ValueError('Exact repeated evidence import duplicates nodes or assets')
    S.write(output/'evidence_build.json',{'first_import':cold,'exact_repeat':warm})
    summary={'status':'passed','page_count':len(records),'actual_original_pages':sum(r['mixed_observation_manifest']['observation_policy']=='actual_original_API_after_risk_gate' for r in records),
        'actual_original_coverage_pages':sum(bool(r['mixed_observation_manifest'].get('actual_original_retry')) for r in records),
        'derived_original_observations_exported':0,'physical_identity_count':paid['physical_identity_count'],'cold_API_list_price_CNY':paid['cold_API_list_price_CNY'],
        'local_auxiliary_pages':sum('auxiliary_review' in r['quality_views'] for r in records),'evidence_first_import':cold,'evidence_exact_repeat':warm,
        'source_lineage_verified_at_export':True,'source_review_status':'human0; targeted model reviews and residual QR artifacts remain disclosed','new_API_calls':0}
    S.write(output/'full_export_validation.json',summary);return summary


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--runs-root',required=True);parser.add_argument('--output',required=True);parser.add_argument('--local-review-root');args=parser.parse_args()
    print(json.dumps(export_runs(args.runs_root,args.output,args.local_review_root),ensure_ascii=False))
