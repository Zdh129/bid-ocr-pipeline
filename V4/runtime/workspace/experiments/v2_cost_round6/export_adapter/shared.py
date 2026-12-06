"""Honest handoff for a single real P2 OCR observation used in two views.

The schema-compatible core exports only actual P2 observations. A derived
original-coordinate consumer view is explicitly declared in a hash-bound
sidecar and quality provenance, never as a second independent OCR observation.
"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import copy
import hashlib
import importlib.util
import inspect
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import threading

from ocr_suite.core import engine as E, u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.export import base, handoff, trace
from ocr_suite.rules.retry import _canonical_response

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'test_run/v2_cost_round6/export_adapter'
POLICY='derived_P2_consumer_view_not_original_API'
_LOCK=threading.RLock()


def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def ref(path):return {'path':str(Path(path).resolve()),'sha256':sha(path)}
def checked_ref(value):
    if not isinstance(value,dict) or set(value)!={'path','sha256'} or sha(value['path'])!=value['sha256']:
        raise ValueError('Shared P2 source reference SHA mismatch')
    return Path(value['path']).resolve()


def transformed(value,sx,sy):
    if isinstance(value,dict):
        result={k:transformed(v,sx,sy) for k,v in value.items()}
        if all(k in value for k in ('left','top','width','height')):
            for key,scale in [('left',sx),('top',sy),('width',sx),('height',sy)]:result[key]=round(value[key]*scale)
        elif 'x' in value and 'y' in value:
            result.update(x=round(value['x']*sx),y=round(value['y']*sy))
        return result
    if isinstance(value,list):return [transformed(v,sx,sy) for v in value]
    return copy.deepcopy(value)


def validate_page(original_folder,p2_folder,q):
    """Verify declaration, real source SHA, geometry and every derived word."""
    original_folder,p2_folder=Path(original_folder).resolve(),Path(p2_folder).resolve()
    original=read(original_folder/'call_summary.json');p2=read(p2_folder/'call_summary.json')
    if original.get('observation_policy')!=POLICY or type(original.get('independent_observation_count')) is not int or original.get('independent_observation_count')!=1:
        raise ValueError('Derived original view must declare exactly one real observation')
    if original.get('original_A_API_requests')!=0 or original.get('original_coverage_API_requests')!=0:
        raise ValueError('Derived consumer view must not declare original API requests')
    page=next(p for p in original['pages'] if int(p['page'])==q)
    source=next(p for p in p2['pages'] if int(p['page'])==q)
    declaration=page.get('shared_observation') or {}
    if type(declaration.get('independent_observation_count')) is not int or declaration.get('independent_observation_count')!=1 or declaration.get('source_view')!='p2_scheme_a' or declaration.get('provider')!='Baidu_accurate_P2':
        raise ValueError('Invalid shared P2 observation declaration')
    if declaration.get('original_image_ref_role')!='source_geometry_only_not_OCR_input':
        raise ValueError('Original source image must not be represented as an OCR input')
    mapping=declaration.get('P2_canonical_to_original_canonical') or {}
    sx,sy=mapping.get('scale_x'),mapping.get('scale_y')
    if any(type(v) not in (int,float) or not math.isfinite(v) or v<=0 for v in (sx,sy)) or mapping.get('via')!='common_PDF_pt' or mapping.get('translation_x')!=0 or mapping.get('translation_y')!=0:
        raise ValueError('Unsupported common-PDF coordinate transform')
    expected=(source['width_pdf']/source['width_px']*page['width_px']/page['width_pdf'],
              source['height_pdf']/source['height_px']*page['height_px']/page['height_pdf'])
    if not math.isclose(sx,expected[0],rel_tol=1e-12) or not math.isclose(sy,expected[1],rel_tol=1e-12):
        raise ValueError('Declared transform differs from the two real PDF coordinate frames')
    source_main=checked_ref(declaration['actual_P2_raw_file'])
    expected_main=p2_folder/'raw'/f'p{q:02d}_main_{source["route"]["api"]}.json'
    if source_main!=expected_main.resolve() or source['route']['api']!='accurate':raise ValueError('Shared source is not the actual P2 main file')
    actual=read(source_main)
    derived_main=original_folder/'raw'/f'p{q:02d}_main_{page["route"]["api"]}.json'
    derived=read(derived_main)
    if derived.get('_observation_policy')!=POLICY or derived.get('_shared_P2_observation')!=declaration:
        raise ValueError('Derived raw payload lacks matching P2 lineage')
    if not isinstance(actual.get('words_result'),list) or derived.get('words_result')!=transformed(actual['words_result'],sx,sy):
        raise ValueError('Derived text, characters, geometry or probabilities differ from the real P2 source')
    retry=declaration.get('actual_P2_retry_mapped_file')
    source_retry=p2_folder/'raw'/f'p{q:02d}_retry_mapped.json'
    derived_retry=original_folder/'raw'/f'p{q:02d}_retry_mapped.json'
    if retry is None:
        if source_retry.exists() or derived_retry.exists() or declaration.get('actual_coverage_identity') is not None:
            raise ValueError('A coverage payload exists without a declared actual source')
    else:
        if checked_ref(retry)!=source_retry.resolve() or read(derived_retry)!=transformed(read(source_retry),sx,sy):
            raise ValueError('Derived coverage differs from the actual P2 mapped coverage')
        if not declaration.get('actual_coverage_identity'):raise ValueError('Coverage source request identity missing')
    return {'execution_page':q,'policy':POLICY,'independent_whole_page_observations':1,
            'derived_original_summary':ref(original_folder/'call_summary.json'),
            'derived_original_main':ref(derived_main),'derived_original_retry':ref(derived_retry) if retry else None,
            'original_image_ref_role':'source_geometry_only_not_OCR_input','original_source_geometry_image':ref(page['image_ref']),
            'actual_P2_summary':ref(p2_folder/'call_summary.json'),'actual_P2_image':ref(source['image_ref']),
            'shared_observation':copy.deepcopy(declaration)}


def validate_contract(contract_path,config):
    """Bind actual P2 main/coverage to successful immutable ledger receipts."""
    selected=E.prepare_modules(config['source_root'])
    import opt2_scheme_a_call as A
    requests=G.load_request_plan(config['request_plan'])+G.load_request_plan(config['supplemental_plan'])
    lookup={r['request_id']:r for r in requests}
    api=read(config['supplemental_plan']);source_path=Path(api['source_plan'])
    if not source_path.is_absolute():source_path=Path(config['supplemental_plan']).parent/source_path
    if sha(source_path)!=api['source_plan_sha256']:raise ValueError('P2 crop source plan SHA changed')
    sources={r['request_id']:r for r in read(source_path)['requests']}
    cache=LedgerReceiptCache(config['state_dir']);entries={};folders=set();p2_folders=set()
    for segment in E.contract(contract_path)['segments']:
        original,p2=Path(segment['orig_scheme_a']),Path(segment['p2_scheme_a'])
        folders.add(original.resolve());p2_folders.add(p2.resolve())
        for q,pid in segment['page_map'].items():
            row=validate_page(original,p2,int(q));declaration=row['shared_observation']
            main=lookup.get(declaration['actual_main_request_id'])
            if main is None or main['kind']!='scheme_a_main' or main['endpoint']!='accurate' or '_p2_scheme_a_' not in main['request_id'] or int(main['page'])!=int(q) or main.get('file_id',main.get('segment'))!=segment['tag']:
                raise ValueError('Actual main identity is not this page P2 request')
            key,_=G.identity(main)
            if key!=declaration['actual_main_request_key_sha256']:raise ValueError('Actual P2 main request key mismatch')
            payload=cache.get_request(main,verify_input=True)
            canonical=_canonical_response(payload,main)
            actual=read(declaration['actual_P2_raw_file']['path'])
            declared_source=actual.get('_actual_P2_source') or {}
            if declared_source.get('request_id')!=main['request_id'] or declared_source.get('request_key_sha256')!=key:
                raise ValueError('Actual P2 materialized file names a different source receipt')
            if actual.get('words_result')!=canonical.get('words_result'):raise ValueError('Actual P2 main words differ from its immutable real API receipt')
            row['actual_main_request']={'request_id':main['request_id'],'key':key,'input':ref(main['image_path']),'endpoint':main['endpoint'],'params':main['params']}
            coverage=declaration.get('actual_coverage_identity')
            row['actual_coverage_request']=None
            if coverage:
                request=lookup.get(coverage['request_id'])
                if request is None or request['kind']!='coverage_retry' or request.get('segment')!=segment['tag'] or int(request['page'])!=int(q):raise ValueError('Coverage identity belongs to another page')
                ckey,_=G.identity(request)
                crop=sources[request['request_id']]
                if ckey!=coverage['request_key_sha256'] or crop.get('scheme_a')!='p2_scheme_a':raise ValueError('Actual coverage key/source-view mismatch')
                response=_canonical_response(cache.get_request(request,verify_input=True),request)
                mapped=A.map_back(response.get('words_result') or [],crop['metas'],crop['scale'])
                if read(declaration['actual_P2_retry_mapped_file']['path'])!=mapped:raise ValueError('Actual P2 coverage differs from real receipt and unchanged crop mapping')
                row['actual_coverage_request']={'request_id':request['request_id'],'key':ckey,'endpoint':request['endpoint'],'input':ref(request['image_path']),'source_plan':ref(source_path),
                    'export_endpoint_origin':'verified immutable API request receipt; actual_p2 retry summary omitted retry_api'}
            row.update(page_id=pid,file_id=segment['tag'])
            entries[pid]=row
    return entries,folders,p2_folders


@contextmanager
def actual_observations_only(original_folders,p2_folders,entries=None):
    """Use only actual processed-P2 main/coverage in schema-bound observations."""
    with _LOCK:
        original=base._observations
        coverage_endpoints={}
        for entry in (entries or {}).values():
            if entry['actual_coverage_request']:
                folder=Path(entry['actual_P2_summary']['path']).resolve().parent
                coverage_endpoints[folder,entry['execution_page']]=entry['actual_coverage_request']['endpoint']
        def observed(inputs,folder,q,variant):
            folder=Path(folder).resolve()
            if variant=='original':
                if folder not in original_folders:raise ValueError('Unvalidated original observation folder')
                return []
            if variant!='P2_processed' or folder not in p2_folders:raise ValueError('Unvalidated actual P2 observation folder')
            observations=original(inputs,folder,q,variant)
            for item in observations:
                if item['source_role']=='coverage_retry_mapped':
                    endpoint=coverage_endpoints.get((folder,q))
                    if endpoint is None:raise ValueError('Coverage export lacks a validated receipt endpoint')
                    if item['endpoint'] not in ('unknown',endpoint):raise ValueError('Coverage summary endpoint conflicts with the real receipt')
                    item['endpoint']=endpoint
            return observations
        base._observations=observed
        try:yield
        finally:base._observations=original


def iter_round3_pages(index_path,expected_project_key=None,verify_hashes=True):
    """Portable standard-library reader, including shared-observation manifest."""
    path=Path(index_path).resolve();root=path.parent;index=read(path)
    refs=[index[k] for k in ('standard_index','standard_reader','shared_source_manifest')]
    children=[]
    for item in refs:
        child=(root/item['path']).resolve()
        if not child.is_relative_to(root):raise ValueError('Shared-view index reference escapes the handoff root')
        if verify_hashes and sha(child)!=item['sha256']:raise ValueError('Shared-view sidecar or reader SHA changed')
        children.append(child)
    standard_index,standard_reader,manifest_path=children
    source=read(manifest_path)
    if source.get('observation_policy')!='derived_P2_consumer_view_not_original_API':raise ValueError('Unknown shared-observation source policy')
    spec=importlib.util.spec_from_file_location('_verified_standard_round3_'+sha(standard_reader)[:12],standard_reader)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    seen=set()
    for record in module.iter_round3_pages(standard_index,expected_project_key,verify_hashes):
        pid=record['page_id']
        if pid in seen or pid not in source['pages']:raise ValueError('Shared source manifest page coverage changed')
        declaration=record['quality_views']['provenance'].get('shared_P2_consumer_view')
        if declaration!=source['pages'][pid] or declaration['independent_whole_page_observations']!=1:
            raise ValueError('Quality provenance differs from the shared source manifest')
        if any(o['variant']!='P2_processed' for o in record['ocr_observations']):raise ValueError('Derived original view was exported as an independent observation')
        main=[o for o in record['ocr_observations'] if o['source_role']=='main']
        coverage=[o for o in record['ocr_observations'] if o['source_role']=='coverage_retry_mapped']
        shared=declaration['shared_observation']
        if len(main)!=1 or main[0]['raw_file']!=shared['actual_P2_raw_file'] or main[0]['endpoint']!=declaration['actual_main_request']['endpoint']:
            raise ValueError('Portable main observation differs from the proven actual P2 source')
        expected_retry=shared['actual_P2_retry_mapped_file']
        if len(coverage)!=(1 if expected_retry else 0) or (coverage and (coverage[0]['raw_file']!=expected_retry or coverage[0]['endpoint']!=declaration['actual_coverage_request']['endpoint'])):
            raise ValueError('Portable coverage observation differs from the proven actual P2 source')
        record['shared_observation_manifest']=copy.deepcopy(declaration)
        seen.add(pid);yield record
    if seen!=set(source['pages']) or len(seen)!=index['page_count']:raise ValueError('Shared source manifest has missing/unexpected pages')


def attach_manifest(output,entries):
    output=Path(output).resolve()
    manifest={'schema':'shared-P2-observation-provenance:1.0.0','observation_policy':POLICY,'page_count':len(entries),
              'pages':entries,'adapter_code_sha256':sha(__file__),'original_view_is_independent_API':False,
              'probability_policy':'actual P2 API probabilities retained unchanged; final fused confidence remains unknown',
              'raw_layout_provider':'existing genuine paid B; not changed or relabelled by this adapter','new_API_calls':0,
              'release_status':'experimental interface and provenance validation; not a full-corpus recognition quality admission'}
    write(output/'shared_source_manifest.json',manifest)
    views=read(output/'quality_views.json')
    for pid,entry in entries.items():
        if pid not in views['pages']:raise ValueError('Shared-view page missing from the handoff')
        views['pages'][pid]['provenance'].update(shared_P2_consumer_view=entry,
            processing_profile={'observation_policy':POLICY,'whole_page_API_views':1,'original_coordinates':'derived_from_actual_P2','raw_B_provider':'unchanged genuine paid B'})
    write(output/'quality_views.json',views)
    index=read(output/'round3_index.json')
    if 'standard_index' in index:raise ValueError('Shared manifest already attached; use a fresh export')
    index['quality_views']['sha256']=sha(output/'quality_views.json')
    shutil.copyfile(output/'round3_reader.py',output/'round3_standard_reader.py')
    index['reader']={'path':'round3_standard_reader.py','sha256':sha(output/'round3_standard_reader.py')}
    write(output/'round3_standard_index.json',index)
    code='"""Portable source-honest shared-P2 reader; standard library only."""\nfrom __future__ import annotations\nimport copy\nimport hashlib\nimport importlib.util\nimport json\nfrom pathlib import Path\n\n'
    code+='\n\n'.join(inspect.getsource(f) for f in (read,sha,iter_round3_pages))
    (output/'round3_reader.py').write_text(code,encoding='utf-8')
    local_ref=lambda name:{'path':name,'sha256':sha(output/name)}
    index.update(reader=local_ref('round3_reader.py'),standard_index=local_ref('round3_standard_index.json'),
                 standard_reader=local_ref('round3_standard_reader.py'),shared_source_manifest=local_ref('shared_source_manifest.json'))
    write(output/'round3_index.json',index)
    records=list(iter_round3_pages(output/'round3_index.json'))
    if len(records)!=len(entries):raise ValueError('Shared-view portable readback has incomplete pages')
    return {'pages':len(records),'actual_P2_observations':sum(len(r['ocr_observations']) for r in records),
            'derived_original_observations_exported':0,'portable_source_manifest_verified':True}


def trace_worker(config,tag):
    E.prepare_modules(config['source_root'])
    from experiments.v2_cost_round6.p2_shared_view.run import one_P2_alternative
    with one_P2_alternative():trace.worker(config,tag)


def build_trace(prediction,contract,intermediate,out,source_root,quality_mode='both'):
    from ocr_suite.core.scheduler import source_audit
    before=source_audit(source_root)
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    config={'prediction':str(Path(prediction).resolve()),'contract':str(Path(contract).resolve()),
            'intermediate_root':str(Path(intermediate).resolve()),'out':str(out.resolve()),'source_root':str(Path(source_root).resolve()),'quality_mode':quality_mode}
    write(out/'config.json',config)
    tags=[s['tag'] for s in E.contract(contract)['segments']]
    results=[]
    for tag in tags:
        with (out/(tag+'.log')).open('w') as log:
            result=subprocess.run([sys.executable,'-B','-m','experiments.v2_cost_round6.export_adapter.shared','_trace','--config',str(out/'config.json'),'--tag',tag],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        if result.returncode:raise RuntimeError('Shared-P2 trace replay failed: '+str(out/(tag+'.log')))
        result=read(out/tag/'trace.json')
        results.append({'tag':tag,'trace':ref(out/tag/'trace.json'),'pages':result['pages'],'tables':len(result['surviving_final_source_ids'])})
    if source_audit(source_root)!=before:raise ValueError('Frozen original rule sources changed during trace replay')
    index={'valid':True,'pages':sum(x['pages'] for x in results),'tables':sum(x['tables'] for x in results),
           'prediction':ref(prediction),'contract':ref(contract),'segments':results,
           'all_source_hashes_unchanged':True,'all_final_objects_equal_after_strip':True,
           'network_calls':0,'reference_read':False,'shared_P2_not_second_independent_vote':True}
    write(out/'index.json',index)
    return index


def export(prediction,manifest,contract,intermediate,output,config,source_extraction=None):
    output=Path(output).resolve()
    if not output.is_relative_to(OUT.resolve()):raise ValueError('Experimental export writes only under export_adapter')
    if (output/'round3_index.json').exists():raise ValueError('Use a fresh output directory')
    entries,originals,p2s=validate_contract(contract,config)
    output.mkdir(parents=True,exist_ok=True)
    traced=output.parent/(output.name+'_trace')
    build_trace(prediction,contract,intermediate,traced,config['source_root'])
    from ocr_suite.export.integrated import export_handoff
    with actual_observations_only(originals,p2s,entries):
        report=export_handoff(prediction,manifest,contract,output,intermediate,source_root=config['source_root'],trace_root=traced,source_extraction_path=source_extraction)
        extension=handoff.extend_handoff(output,intermediate)
        from ocr_suite.export.lineage import validate as validate_lineage
        validation=validate_lineage(output,prediction,trace_root=traced)
    attached=attach_manifest(output,entries)
    result={'status':'passed','schema_compatible_actual_P2_only':True,'base':report,'extension':extension,'validation':validation,**attached,'new_API_calls':0}
    write(output/'shared_export_validation.json',result)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();sub=parser.add_subparsers(dest='action',required=True)
    worker=sub.add_parser('_trace');worker.add_argument('--config',required=True);worker.add_argument('--tag',required=True)
    run=sub.add_parser('export')
    for name in ('prediction','manifest','contract','intermediate','output','config'):run.add_argument('--'+name,required=True)
    run.add_argument('--source-extraction')
    args=parser.parse_args()
    if args.action=='_trace':trace_worker(read(args.config),args.tag)
    else:
        result=export(args.prediction,args.manifest,args.contract,args.intermediate,args.output,read(args.config),args.source_extraction)
        print(json.dumps({k:result[k] for k in ('status','pages','actual_P2_observations','derived_original_observations_exported')},ensure_ascii=False))
