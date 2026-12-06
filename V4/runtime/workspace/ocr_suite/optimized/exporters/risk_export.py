"""Experimental per-page actual-original / derived-P2 export.

The frozen shared.py adapter and its twelve-page bundle are not modified.
Every gate is independently recomputed before any recovered original raw or
receipt is opened. Physical aliases are disclosed instead of counted twice.
"""
from __future__ import annotations
import argparse
from collections import Counter
from contextlib import contextmanager
import copy
import importlib.util
import inspect
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unicodedata

from . import common as S
from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules.retry import _canonical_response
from ocr_suite.export import base,handoff,trace

ACTUAL='actual_original_API_after_risk_gate'
DERIVED=S.POLICY
MIXED='mixed_page_specific_actual_or_derived'
ROOT=S.ROOT




















@contextmanager
def observations(entries,policies,endpoints):
    with S._LOCK:
        original=base._observations
        def observed(inputs,folder,q,variant):
            folder=Path(folder).resolve();policy=policies.get((folder,q))
            if variant=='original':
                if policy==DERIVED:return []
                if policy!=ACTUAL:raise ValueError('Unvalidated actual-original observation')
            elif variant!='P2_processed' or policy!='actual_P2':raise ValueError('Unvalidated actual-P2 observation')
            result=original(inputs,folder,q,variant)
            for item in result:
                if item['source_role']=='coverage_retry_mapped':
                    api=endpoints.get((folder,q))
                    if api is None or item['endpoint'] not in ('unknown',api):raise ValueError('Coverage endpoint lacks matching actual receipt')
                    item['endpoint']=api
            return result
        base._observations=observed
        try:yield
        finally:base._observations=original


def iter_round3_pages(index_path,expected_project_key=None,verify_hashes=True):
    root=Path(index_path).resolve().parent;index=S_read(index_path);children=[]
    for key in ('standard_index','standard_reader','mixed_source_manifest'):
        item=index[key];path=(root/item['path']).resolve()
        if not path.is_relative_to(root) or (verify_hashes and S_sha(path)!=item['sha256']):raise ValueError('Mixed source manifest or reader SHA changed')
        children.append(path)
    standard,reader,manifest=children;source=S_read(manifest)
    if source.get('observation_policy')!='mixed_page_specific_actual_or_derived':raise ValueError('Unknown mixed-view policy')
    spec=importlib.util.spec_from_file_location('_mixed_standard_'+S_sha(reader)[:12],reader);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    seen=set()
    for record in module.iter_round3_pages(standard,expected_project_key,verify_hashes):
        pid=record['page_id'];entry=source['pages'].get(pid)
        if pid in seen or entry is None or record['quality_views']['provenance'].get('mixed_actual_original_P2_views')!=entry:raise ValueError('Mixed provenance page coverage or content changed')
        expected=[('P2_processed','main',entry['P2_source_provenance']['shared_observation']['actual_P2_raw_file'])]
        p2retry=entry['P2_source_provenance']['shared_observation']['actual_P2_retry_mapped_file']
        if p2retry:expected.append(('P2_processed','coverage_retry_mapped',p2retry))
        if entry['observation_policy']=='actual_original_API_after_risk_gate':
            expected.append(('original','main',entry['actual_original_main']))
            if entry['actual_original_retry']:expected.append(('original','coverage_retry_mapped',entry['actual_original_retry']))
            recovery=entry['actual_original_recovery'];keys=set(recovery['actual_P2_request_keys'])|set(recovery['actual_original_request_keys'])
            if len(keys)!=entry['distinct_text_observation_request_count'] or bool(set(recovery['actual_original_request_keys'])-set(recovery['actual_P2_request_keys']))!=entry['independent_original_alternative']:
                raise ValueError('Mixed physical source alias independence changed')
        elif entry['observation_policy']!='derived_P2_consumer_view_not_original_API' or entry['distinct_whole_page_main_request_count']!=1:raise ValueError('Unknown derived source policy')
        actual=[(x['variant'],x['source_role'],x['raw_file']) for x in record['ocr_observations']]
        key=lambda x:(x[0],x[1],x[2]['path'],x[2]['sha256'])
        if sorted(actual,key=key)!=sorted(expected,key=key):raise ValueError('Mixed actual/derived observations differ from verified source declarations')
        record['mixed_observation_manifest']=copy.deepcopy(entry);seen.add(pid);yield record
    if seen!=set(source['pages']) or len(seen)!=index['page_count']:raise ValueError('Mixed provenance has missing or unexpected pages')


def S_read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def S_sha(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def attach_manifest(output,entries):
    output=Path(output);manifest={'schema':'mixed-actual-original-P2-provenance:1.0.0','observation_policy':MIXED,
        'pages':entries,'page_count':len(entries),'adapter_code_sha256':S.sha(__file__),
        'unknown_final_bbox_and_confidence':'remain null','actual_API_probability_policy':'actual raw word and character values unchanged',
        'independence_policy':'distinct request identities; aliases disclosed; no calibrated statistical independence implied',
        'B_provider':'existing genuine B unchanged; no synthetic raw_B','release_status':'experimental export; recognition/cost admission controlled separately','new_API_calls':0}
    S.write(output/'mixed_source_manifest.json',manifest);views=S.read(output/'quality_views.json')
    for pid,entry in entries.items():views['pages'][pid]['provenance'].update(mixed_actual_original_P2_views=entry,
        processing_profile={'observation_policy':entry['observation_policy'],'distinct_whole_page_main_requests':entry['distinct_whole_page_main_request_count'],'independent_original_alternative':entry['independent_original_alternative'],'raw_B_provider':'unchanged genuine paid B'})
    S.write(output/'quality_views.json',views);index=S.read(output/'round3_index.json')
    if 'standard_index' in index:raise ValueError('Mixed manifest already attached')
    index['quality_views']['sha256']=S.sha(output/'quality_views.json');shutil.copyfile(output/'round3_reader.py',output/'round3_standard_reader.py')
    index['reader']={'path':'round3_standard_reader.py','sha256':S.sha(output/'round3_standard_reader.py')};S.write(output/'round3_standard_index.json',index)
    code='"""Portable stdlib-only mixed actual-original/P2 reader."""\nfrom __future__ import annotations\nimport copy\nimport importlib.util\nimport json\nfrom pathlib import Path\n\n'
    code+='\n\n'.join(inspect.getsource(fn) for fn in (S_read,S_sha,iter_round3_pages));(output/'round3_reader.py').write_text(code,encoding='utf-8')
    local=lambda name:{'path':name,'sha256':S.sha(output/name)}
    index.update(reader=local('round3_reader.py'),standard_index=local('round3_standard_index.json'),standard_reader=local('round3_standard_reader.py'),mixed_source_manifest=local('mixed_source_manifest.json'))
    S.write(output/'round3_index.json',index);records=list(iter_round3_pages(output/'round3_index.json'))
    return {'pages':len(records),'observations_by_variant':dict(Counter(o['variant'] for r in records for o in r['ocr_observations'])),
        'actual_original_pages':sum(e['observation_policy']==ACTUAL for e in entries.values()),'derived_only_pages':sum(e['observation_policy']==DERIVED for e in entries.values())}


def intermediate_view(contract_path,config,view):
    view=Path(view);view.mkdir(parents=True,exist_ok=False)
    for segment in E.contract(contract_path)['segments']:
        old=Path(config['out'])/'intermediate'/segment['tag'];first=Path(config['first_pass'])/'intermediate'/segment['tag'];out=view/segment['tag'];out.mkdir()
        if S.read(old/'baseline_c.json')!=S.read(first/'baseline_c.json') or S.read(old/'round3_steps.json')!=S.read(first/'round3_steps.json'):
            raise ValueError('Adaptive route changed its claimed unchanged B/P2/U/R/S6 input')
        for path in old.iterdir():(out/path.name).symlink_to(path.resolve(),target_is_directory=path.is_dir())
        for name in ('postprocess_document.json','scheme_e.json'):
            if not (out/name).exists():
                ancestor=first;seen=set()
                while not (ancestor/name).is_file():
                    if ancestor in seen:raise ValueError('Cyclic first-pass source provenance')
                    seen.add(ancestor);cfg=S.read(ancestor.parents[1]/'config.json')
                    if not cfg.get('first_pass'):raise ValueError('Genuine first-pass structured source is missing')
                    ancestor=Path(cfg['first_pass'])/'intermediate'/segment['tag']
                (out/name).symlink_to((ancestor/name).resolve())
    S.write(view/'export_view_provenance.json',{'first_pass':config['first_pass'],'actual_recovery_run':config['out'],'upstream_states_exact':True,'source_files_modified':False,'new_API_calls':0})


def trace_worker(config,tag):
    E.prepare_modules(config['source_root'])
    from .alternatives import independent_alternatives
    from . import source_rules as SC
    segment=next(s for s in E.contract(config['contract'])['segments'] if s['tag']==tag);out=Path(config['out'])/tag;out.mkdir(parents=True,exist_ok=True)
    summary=S.read(Path(segment['orig_scheme_a'])/'call_summary.json')
    independent={str(p['page']) for p in summary['pages'] if p.get('actual_recovery',{}).get('independent_from_actual_P2')}
    original=E.run_v2
    def run(*args,**kwargs):
        pred,log=original(*args,**kwargs);pred,_=SC.identifier_boundaries(pred,segment,out);return pred,log
    E.run_v2=run
    try:
        with independent_alternatives(independent),SC.header_guard(segment,out):trace.worker(config,tag)
    finally:E.run_v2=original


def build_trace(prediction,contract,intermediate,out,source_root):
    from ocr_suite.core.scheduler import source_audit
    before=source_audit(source_root);out=Path(out);out.mkdir(parents=True)
    config={'prediction':str(Path(prediction).resolve()),'contract':str(Path(contract).resolve()),'intermediate_root':str(Path(intermediate).resolve()),'out':str(out.resolve()),'source_root':source_root,'quality_mode':'both'}
    S.write(out/'config.json',config);results=[]
    for segment in E.contract(contract)['segments']:
        tag=segment['tag']
        with (out/(tag+'.log')).open('w') as log:result=subprocess.run([sys.executable,'-B','-m',__package__+'.risk_export','_trace','--config',str(out/'config.json'),'--tag',tag],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        if result.returncode:raise RuntimeError('Mixed trace failed: '+str(out/(tag+'.log')))
        evidence=S.read(out/tag/'trace.json');results.append({'tag':tag,'trace':S.ref(out/tag/'trace.json'),'pages':evidence['pages'],'tables':len(evidence['surviving_final_source_ids'])})
    if source_audit(source_root)!=before:raise ValueError('Frozen recognition rules changed during mixed trace')
    index={'valid':True,'pages':sum(r['pages'] for r in results),'tables':sum(r['tables'] for r in results),'segments':results,
        'prediction':S.ref(prediction),'contract':S.ref(contract),'all_source_hashes_unchanged':True,'all_final_objects_equal_after_strip':True,'network_calls':0,'reference_read':False}
    S.write(out/'index.json',index);return index


def check_source_refs(value):
    if isinstance(value,dict):
        if 'path' in value and 'sha256' in value and S.sha(value['path'])!=value['sha256']:raise ValueError('Mixed source changed after validation')
        if 'phase_A_inputs' in value and any(S.sha(path)!=digest for path,digest in value['phase_A_inputs'].items()):raise ValueError('First-pass risk snapshots changed after validation')
        for child in value.values():check_source_refs(child)
    elif isinstance(value,list):
        for child in value:check_source_refs(child)


def export(prediction,manifest,contract,output,config,source_extraction=None):
    output=Path(output).resolve()
    if not output.is_relative_to(S.OUT.resolve()) or output.exists():raise ValueError('Use a fresh experimental mixed export directory')
    buildroot=Path(config.get('_export_work_root') or output.parent)
    config={**config,'_export_scratch':str(buildroot/(output.name+'_source_proofs'))}
    entries,policies,endpoints=validate_contract(contract,config);output.mkdir(parents=True)
    view=buildroot/(output.name+'_intermediate');intermediate_view(contract,config,view)
    traced=buildroot/(output.name+'_trace');build_trace(prediction,contract,view,traced,config['source_root'])
    from ocr_suite.export.integrated import export_handoff
    from ocr_suite.export.lineage import validate as validate_lineage
    with observations(entries,policies,endpoints):
        core=export_handoff(prediction,manifest,contract,output,view,source_root=config['source_root'],trace_root=traced,source_extraction_path=source_extraction)
        auxiliary=S.read(config['_auxiliary_reviews_file']) if config.get('_auxiliary_reviews_file') else None
        if auxiliary and any('original_A_raw' in value for value in auxiliary.values()):raise ValueError('Local review must name its real derived-P2 comparison source, not original_A_raw')
        extension=handoff.extend_handoff(output,view,auxiliary_by_page=auxiliary);validation=validate_lineage(output,prediction,trace_root=traced)
    check_source_refs(entries);counts=attach_manifest(output,entries)
    result={'status':'passed','scope':'mixed source/interface export; recognition and under20 cost admission separate',**counts,
        'core':core,'extension':extension,'enhanced_schema_validation':validation,'source_refs_unchanged':True,'new_API_calls':0}
    S.write(output/'mixed_export_validation.json',result);return result



from .validation import validate_contract

if __name__=='__main__':
    parser=argparse.ArgumentParser();sub=parser.add_subparsers(dest='action',required=True)
    worker=sub.add_parser('_trace');worker.add_argument('--config',required=True);worker.add_argument('--tag',required=True)
    run=sub.add_parser('export')
    for name in ('prediction','manifest','contract','output','config'):run.add_argument('--'+name,required=True)
    run.add_argument('--source-extraction');args=parser.parse_args()
    if args.action=='_trace':trace_worker(S.read(args.config),args.tag)
    else:
        result=export(args.prediction,args.manifest,args.contract,args.output,S.read(args.config),args.source_extraction)
        print(json.dumps({k:result[k] for k in ('status','pages','actual_original_pages','derived_only_pages','observations_by_variant')},ensure_ascii=False))
