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

from . import shared as S
from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules.retry import _canonical_response
from ocr_suite.export import base,handoff,trace

ACTUAL='actual_original_API_after_risk_gate'
DERIVED=S.POLICY
MIXED='mixed_page_specific_actual_or_derived'
ROOT=S.ROOT


def norm(text):return ''.join(c for c in unicodedata.normalize('NFKC',text or '') if not c.isspace())
def bag(page):return Counter(norm(''.join(s.get('text') or '' for s in page['sections'])))


def risk(s6,final,kind,is_tax):
    loss=bag(s6)-bag(final)
    if kind=='critical_or_tax':chosen={c:n for c,n in loss.items() if c.isdigit() or '\u3400'<=c<='\u9fff'}
    elif kind=='all_alnum_or_tax':chosen={c:n for c,n in loss.items() if c.isalnum()}
    else:raise ValueError('Unsupported frozen risk predicate')
    tax=bool(is_tax(s6))
    return {'selected':bool(chosen or tax),'deleted_character_counts':chosen,
        'actual_S6_tax_form_consumer':tax,'gate_kind':kind,
        'selection_reads_original_observation':False,'selection_reads_old_final_or_reference':False}


def verify_gate_data(document,segment,steps,pages,kind,mode,requests,sources,is_tax):
    """Pure pre-read predicate and planned-identity verification."""
    if document.get('page_map')!=segment['page_map'] or document.get('recovery_mode')!=mode:
        raise ValueError('Risk gate page map or recovery mode changed')
    if mode not in ('main_only','main_plus_coverage'):raise ValueError('Unknown original recovery mode')
    decisions={q:risk(steps['S6_竖排融合'][q],pages[pid],kind,is_tax) for q,pid in segment['page_map'].items()}
    if document.get('decisions')!=decisions:raise ValueError('Risk selection is not the independently recomputed pre-original predicate')
    allowed={}
    for q,value in decisions.items():
        if not value['selected']:continue
        main=[r for r in requests if r['kind']=='scheme_a_main' and r.get('file_id',r.get('segment'))==segment['tag'] and int(r['page'])==int(q) and '_orig_scheme_a_' in r['request_id']]
        if len(main)!=1:raise ValueError('Risk-selected page lacks exactly one prepared original main')
        coverage=[r for r in requests if r['kind']=='coverage_retry' and r.get('segment')==segment['tag'] and int(r['page'])==int(q) and sources[r['request_id']]['scheme_a']=='orig_scheme_a'] if mode=='main_plus_coverage' else []
        if len(coverage)>1:raise ValueError('Ambiguous original coverage identity')
        allowed[q]={'main':main[0],'coverage':coverage[0] if coverage else None}
    planned=[{'request_id':r['request_id'],'key':G.identity(r)[0]} for row in allowed.values() for r in (row['main'],row['coverage']) if r]
    key=lambda x:(x['request_id'],x['key'])
    if sorted(document.get('planned_original_requests',[]),key=key)!=sorted(planned,key=key):
        raise ValueError('Original request plan differs from the pre-response risk selection')
    return decisions,allowed


def load_registry(config):
    requests=G.load_request_plan(config['request_plan'])+G.load_request_plan(config['supplemental_plan'])
    source=S.read(config['supplemental_plan']);path=Path(source['source_plan'])
    if not path.is_absolute():path=Path(config['supplemental_plan']).parent/path
    if S.sha(path)!=source['source_plan_sha256']:raise ValueError('Frozen coverage source plan SHA changed')
    sources={r['request_id']:r for r in S.read(path)['requests']}
    return requests,sources,path.resolve()


def verify_gates(contract,config,requests,sources):
    E.prepare_modules(config['source_root']);import v3_layers as V
    result={};frozen=S.read(Path(config['out'])/'input_code_freeze.json')
    for segment in contract['segments']:
        work=Path(segment['orig_scheme_a']).parent
        decision_path=work/'risk_decisions_before_original.json';document=S.read(decision_path)
        first=Path(config['first_pass'])/'intermediate'/segment['tag']
        expected={str((first/name).resolve()):S.sha(first/name) for name in ('round3_steps.json','prediction.json','execution_segment.json')}
        if document.get('phase_A_inputs')!=expected or any(frozen.get(p)!=digest for p,digest in expected.items()):
            raise ValueError('Risk gate lacks hash-bound genuine first-pass snapshots')
        source=S.read(first/'execution_segment.json')
        if source['page_map']!=segment['page_map'] or source['p2_scheme_a']!=segment['p2_scheme_a']:
            raise ValueError('Risk gate P2 source or source-page identities changed')
        decisions,allowed=verify_gate_data(document,segment,S.read(first/'round3_steps.json'),S.read(first/'prediction.json')['pages'],
            config['gate_kind'],config['recovery_mode'],requests,sources,V.is_tax_form)
        summary=S.read(Path(segment['orig_scheme_a'])/'call_summary.json')
        if summary.get('observation_policy')!=MIXED:raise ValueError('Mixed consumer summary must declare per-page policies')
        if {str(p['page']) for p in summary['pages']}!=set(segment['page_map']):raise ValueError('Mixed summary page coverage changed')
        for pg in summary['pages']:
            q=str(pg['page']);expected_policy=ACTUAL if decisions[q]['selected'] else DERIVED
            if pg.get('observation_policy')!=expected_policy:raise ValueError('Page policy pretends to recover an unselected original source')
            if expected_policy==ACTUAL:
                record=pg.get('actual_recovery') or {};declared=record.get('risk_decision') or {}
                if record.get('policy')!=ACTUAL or declared!={'path':str(decision_path),'sha256':S.sha(decision_path),'local_page':q,'predicate':decisions[q]}:
                    raise ValueError('Actual original source lacks matching sealed risk provenance')
                if record.get('recovery_mode')!=config['recovery_mode']:raise ValueError('Recovered source mode changed')
        result[segment['tag']]={'path':S.ref(decision_path),'decisions':decisions,'allowed':allowed,'first_work':first,
            'phase_A_inputs':expected,'predicate_source':S.ref(V.__file__)}
    return result


def verify_descriptor(value,request,state,cache):
    """Called only after the complete page gate has passed."""
    key=G.identity(request)[0];receipt=Path(state).resolve()/'responses'/(key+'.json')
    if not isinstance(value,dict) or not isinstance(value.get('receipt_file'),dict) or set(value['receipt_file'])!={'path','sha256'}:
        raise ValueError('Actual original descriptor missing before any original receipt read')
    digest=value['receipt_file']['sha256']
    if not isinstance(digest,str) or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):
        raise ValueError('Actual original receipt SHA declaration is invalid')
    expected={'request_id':request['request_id'],'request_key_sha256':key,'endpoint':request['endpoint'],
        'receipt_file':{'path':str(receipt),'sha256':digest},'input_file':{'path':request['image_path'],'sha256':request['input_sha256']},
        'canonical_input_file':{'path':request['canonical_image_path'],'sha256':request['canonical_sha256']},
        'scale_to_canonical':request['scale_to_canonical'],'params':request['params']}
    if value!=expected:raise ValueError('Recovered original source descriptor differs from the actual prepared receipt identity')
    S.checked_ref(value['receipt_file'])
    S.checked_ref(value['input_file']);S.checked_ref(value['canonical_input_file'])
    return _canonical_response(cache.get_request(request,verify_input=True),request)


def verify_independence(record,p2_keys,original_keys,main_keys):
    independent=bool(set(original_keys)-set(p2_keys))
    expected={'actual_P2_request_keys':sorted(p2_keys),'actual_original_request_keys':sorted(original_keys),
        'distinct_text_observation_request_keys':sorted(set(p2_keys)|set(original_keys)),'independent_from_actual_P2':independent}
    if any(record.get(k)!=v for k,v in expected.items()):raise ValueError('Physical source alias is falsely declared independent or request keys changed')
    return {'independent_original_alternative':independent,'distinct_whole_page_main_request_count':len(set(main_keys)),
        'distinct_text_observation_request_count':len(set(p2_keys)|set(original_keys)),**expected}


def coverage_geometry(pg,main,request,sources):
    """Reselect actual original coverage before opening its response."""
    import cv2
    import numpy as np
    import opt2_scheme_a_call as A
    from baidu_ocr.blind20_local import load_bgr,text_segments
    image=load_bgr(pg['image_ref']);segments,mask=text_segments(image,seal_boxes=pg['route']['seal_boxes'])
    need=[s for s in segments if not s['in_seal']]
    missing=[s for s in A.coverage(need,mask,main.get('words_result') or [],image.shape) if not s['covered']]
    if bool(request)!=bool(missing):raise ValueError('Retained original coverage no longer matches the actual-main selector')
    if not request:return None
    source=sources[request['request_id']];canvas,metas,scale=A.build_composite(image,[s['bbox'] for s in missing])
    if canvas.shape[0]>8000:
        factor=8000/canvas.shape[0];canvas=cv2.resize(canvas,None,fx=factor,fy=factor)
        for item in metas:item['dst']=[v*factor for v in item['dst']]
        scale*=factor
    expected=cv2.imread(request['canonical_image_path'])
    if expected is None or not np.array_equal(canvas,expected) or metas!=source['metas'] or scale!=source['scale'] or missing!=source['missing']:
        raise ValueError('Original coverage source pixels, selected regions or crop mapping changed')
    return {'metas':metas,'scale':scale,'missing':missing}


def validate_contract(contract_path,config):
    contract=E.contract(contract_path);requests,sources,source_plan=load_registry(config)
    # No recovered original raw/receipt is opened until every page gate passes.
    gates=verify_gates(contract,config,requests,sources)
    first=Path(config['first_pass']);first_entries,_,_=S.validate_contract(first/'execution_contract.json',S.read(first/'config.json'))
    cache=LedgerReceiptCache(config['state_dir']);entries={};policies={};coverage_endpoints={}
    import opt2_scheme_a_call as A
    for segment in contract['segments']:
        folder=Path(segment['orig_scheme_a']).resolve();p2=Path(segment['p2_scheme_a']).resolve();gate=gates[segment['tag']]
        summary=S.read(folder/'call_summary.json')
        for pg in summary['pages']:
            q=int(pg['page']);pid=segment['page_map'][str(q)];policy=pg['observation_policy'];baseline=first_entries[pid]
            if Path(baseline['actual_P2_summary']['path']).resolve().parent!=p2:raise ValueError('Actual P2 source differs from verified first pass')
            entry={'page_id':pid,'file_id':segment['tag'],'execution_page':q,'observation_policy':policy,
                'mixed_original_summary':S.ref(folder/'call_summary.json'),'P2_source_provenance':copy.deepcopy(baseline),
                'risk_gate':{'decision_file':gate['path'],'predicate':gate['decisions'][str(q)],'phase_A_inputs':gate['phase_A_inputs'],'predicate_source':gate['predicate_source']}}
            policies[folder,q]=policy;policies[p2,q]='actual_P2'
            if baseline['actual_coverage_request']:coverage_endpoints[p2,q]=baseline['actual_coverage_request']['endpoint']
            if policy==DERIVED:
                if pg.get('actual_recovery') is not None:raise ValueError('Derived page has a pretend actual original recovery')
                main=folder/'raw'/f'p{q:02d}_main_accurate.json';retry=folder/'raw'/f'p{q:02d}_retry_mapped.json'
                if S.sha(main)!=baseline['derived_original_main']['sha256'] or pg.get('shared_observation')!=baseline['shared_observation']:
                    raise ValueError('Mixed derived page changed verified P2 text, geometry or probabilities')
                old_retry=baseline['derived_original_retry']
                if retry.exists()!=bool(old_retry) or (old_retry and S.sha(retry)!=old_retry['sha256']):raise ValueError('Mixed derived coverage changed')
                entry.update(original_view_role='derived_P2_coordinates_not_an_original_OCR_input',derived_main=S.ref(main),
                    derived_retry=S.ref(retry) if old_retry else None,independent_original_alternative=False,
                    distinct_whole_page_main_request_count=1,
                    distinct_text_observation_request_count=len({baseline['actual_main_request']['key']}|({baseline['actual_coverage_request']['key']} if baseline['actual_coverage_request'] else set())))
            else:
                record=pg['actual_recovery'];allowed=gate['allowed'][str(q)];request,cov=allowed['main'],allowed['coverage']
                p2keys={baseline['actual_main_request']['key']}
                if baseline['actual_coverage_request']:p2keys.add(baseline['actual_coverage_request']['key'])
                originalkeys={G.identity(r)[0] for r in (request,cov) if r}
                independence=verify_independence(record,p2keys,originalkeys,[baseline['actual_main_request']['key'],G.identity(request)[0]])
                if S.checked_ref(record.get('source_image_ref'))!=Path(pg['image_ref']).resolve() or S.sha(pg['image_ref'])!=request['canonical_sha256']:
                    raise ValueError('Actual original image SHA or canonical source frame changed')
                canonical=verify_descriptor(record.get('main'),request,config['state_dir'],cache)
                path=folder/'raw'/f'p{q:02d}_main_{request["endpoint"]}.json';actual=S.read(path)
                if pg['route']['api']!=request['endpoint'] or actual.get('_observation_policy')!=ACTUAL or actual.get('_actual_original_recovery')!=record or actual.get('words_result')!=canonical.get('words_result'):
                    raise ValueError('Actual original payload text, characters, coordinates, probabilities or receipt lineage changed')
                geometry=coverage_geometry(pg,canonical,cov,sources) if config['recovery_mode']=='main_plus_coverage' else None
                retry_path=folder/'raw'/f'p{q:02d}_retry_mapped.json'
                if bool(record.get('coverage'))!=bool(cov) or retry_path.exists()!=bool(cov):raise ValueError('Original coverage is missing or undeclared')
                if cov:
                    response=verify_descriptor(record['coverage'],cov,config['state_dir'],cache)
                    expected=A.map_back(response.get('words_result') or [],geometry['metas'],geometry['scale'])
                    if S.read(retry_path)!=expected:raise ValueError('Actual original coverage differs from verified real receipt mapping')
                    coverage_endpoints[folder,q]=cov['endpoint']
                entry.update(original_view_role='actual_original_OCR_input_after_recomputed_risk_gate',actual_original_recovery=copy.deepcopy(record),
                    actual_original_main=S.ref(path),actual_original_retry=S.ref(retry_path) if cov else None,
                    actual_original_coverage_source_plan=S.ref(source_plan) if cov else None,**independence)
            entries[pid]=entry
    return entries,policies,coverage_endpoints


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
            if not (out/name).exists():(out/name).symlink_to((first/name).resolve())
    S.write(view/'export_view_provenance.json',{'first_pass':config['first_pass'],'actual_recovery_run':config['out'],'upstream_states_exact':True,'source_files_modified':False,'new_API_calls':0})


def trace_worker(config,tag):
    E.prepare_modules(config['source_root'])
    from experiments.v2_cost_round6.p2_shared_view.adaptive_original_recovery.run import independent_alternatives
    from experiments.v2_cost_round6.p2_shared_view.adaptive_original_recovery import source_rules as SC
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
        with (out/(tag+'.log')).open('w') as log:result=subprocess.run([sys.executable,'-B','-m','experiments.v2_cost_round6.export_adapter.mixed','_trace','--config',str(out/'config.json'),'--tag',tag],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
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
    entries,policies,endpoints=validate_contract(contract,config);output.mkdir(parents=True)
    view=output.parent/(output.name+'_intermediate');intermediate_view(contract,config,view)
    traced=output.parent/(output.name+'_trace');build_trace(prediction,contract,view,traced,config['source_root'])
    from ocr_suite.export.integrated import export_handoff
    from ocr_suite.export.lineage import validate as validate_lineage
    with observations(entries,policies,endpoints):
        core=export_handoff(prediction,manifest,contract,output,view,source_root=config['source_root'],trace_root=traced,source_extraction_path=source_extraction)
        extension=handoff.extend_handoff(output,view);validation=validate_lineage(output,prediction,trace_root=traced)
    check_source_refs(entries);counts=attach_manifest(output,entries)
    result={'status':'passed','scope':'mixed source/interface export; recognition and under20 cost admission separate',**counts,
        'core':core,'extension':extension,'enhanced_schema_validation':validation,'source_refs_unchanged':True,'new_API_calls':0}
    S.write(output/'mixed_export_validation.json',result);return result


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
