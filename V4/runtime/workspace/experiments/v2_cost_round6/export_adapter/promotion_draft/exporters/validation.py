"""Source-honest verification of packed P2/R/V then two-stage true-original recovery."""
from __future__ import annotations
import copy
from pathlib import Path
from . import common as S,checks as C
from .materialized import ActualSources
from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules.retry import _canonical_response

ACTUAL='actual_original_API_after_risk_gate';DERIVED=S.POLICY


def main_request(requests,tag,q,view):
    values=[r for r in requests if r['kind']=='scheme_a_main' and r.get('file_id',r.get('segment'))==tag and int(r['page'])==int(q) and '_'+view+'_' in r['request_id']]
    if len(values)!=1:raise ValueError('Page lacks one exact prepared actual main observation')
    return values[0]


def snapshots(config,segment,document):
    first=Path(config['first_pass'])/'intermediate'/segment['tag'];frozen=S.read(Path(config['out'])/'input_code_freeze.json')
    expected={str((first/name).resolve()):S.sha(first/name) for name in ('round3_steps.json','prediction.json','execution_segment.json')}
    if document.get('phase_A_inputs')!=expected or any(p in frozen and frozen[p]!=v for p,v in expected.items()):raise ValueError('Recovery gate is not bound to immutable actual preceding states')
    if document['page_map']!=segment['page_map']:raise ValueError('Recovery gate source-page mapping changed')
    return first,expected


def source_missing(pg,raw):
    from baidu_ocr.blind20_local import load_bgr,text_segments
    import opt2_scheme_a_call as A
    image=load_bgr(pg['image_ref']);segments,mask=text_segments(image,seal_boxes=pg['route']['seal_boxes'])
    missing=[v for v in A.coverage([v for v in segments if not v['in_seal']],mask,raw.get('words_result') or [],image.shape) if not v['covered']]
    if len(missing)!=pg['coverage']['missing_first_pass']:raise ValueError('Actual original main source-CV gap count changed')
    return missing


def page_original(pg,folder,request,coverage,gate,sources,config,cache,p2entry):
    import opt2_scheme_a_call as A
    q=int(pg['page']);record=pg.get('actual_recovery') or {};decision=record.get('risk_decision') or {}
    expected={'path':gate['path']['path'],'sha256':gate['path']['sha256'],'local_page':str(q),'predicate':gate['decisions'][str(q)]}
    if pg.get('observation_policy')!=ACTUAL or record.get('policy')!=ACTUAL or decision!=expected:raise ValueError('Actual original lacks the exact pre-response risk decision')
    if S.checked_ref(record.get('source_image_ref'))!=Path(pg['image_ref']).resolve() or S.sha(pg['image_ref'])!=request['canonical_sha256']:raise ValueError('Actual original source image/frame SHA changed')
    canonical=C.verify_descriptor(record.get('main'),request,config['state_dir'],cache)
    rawpath=folder/'raw'/f'p{q:02d}_main_{request["endpoint"]}.json';raw=S.read(rawpath)
    if pg['route']['api']!=request['endpoint'] or raw.get('_observation_policy')!=ACTUAL or raw.get('_actual_original_recovery')!=record or raw.get('words_result')!=canonical.get('words_result'):
        raise ValueError('Recovered original text, char boxes, probabilities or real receipt lineage changed')
    source_missing(pg,canonical)
    retrypath=folder/'raw'/f'p{q:02d}_retry_mapped.json'
    if bool(record.get('coverage'))!=bool(coverage) or retrypath.exists()!=bool(coverage):raise ValueError('Actual original coverage missing or undeclared')
    if coverage:
        geometry=C.coverage_geometry(pg,canonical,coverage,sources)
        response=C.verify_descriptor(record['coverage'],coverage,config['state_dir'],cache)
        mapped=A.map_back(response.get('words_result') or [],geometry['metas'],geometry['scale'])
        if S.read(retrypath)!=mapped:raise ValueError('Real original coverage mapping differs from actual receipt')
    p2keys={p2entry['actual_main_request']['key']}
    if p2entry['actual_coverage_request']:p2keys.add(p2entry['actual_coverage_request']['key'])
    origkeys={G.identity(r)[0] for r in (request,coverage) if r}
    independent=C.verify_independence(record,p2keys,origkeys,[p2entry['actual_main_request']['key'],G.identity(request)[0]])
    return {'actual_original_recovery':copy.deepcopy(record),'actual_original_main':S.ref(rawpath),
        'actual_original_retry':S.ref(retrypath) if coverage else None,'original_view_role':'actual_original_OCR_input_after_recomputed_risk_gate',
        'risk_gate':{'decision_file':gate['path'],'predicate':gate['decisions'][str(q)],'phase_A_inputs':gate['inputs']},**independent}


def firstpass_entries(config,requests,sources):
    """The physical first pass consists only of actual P2 main and actual supplemental parents."""
    import opt2_scheme_a_call as A
    from .postselection import build
    build(config,config['_materialized_export_root'])
    contract=E.contract(Path(config['out'])/'execution_contract.json');actual=ActualSources(config,requests,sources);entries={}
    for segment in contract['segments']:
        work=Path(config['out'])/'intermediate'/segment['tag'];canonical,proofs,meta_ref,omitted=actual.segment(segment,work)
        folder,p2=Path(segment['orig_scheme_a']),Path(segment['p2_scheme_a'])
        for pg in S.read(p2/'call_summary.json')['pages']:
            q=int(pg['page']);pid=segment['page_map'][str(q)];entry=S.validate_page(folder,p2,q)
            request=main_request(requests,segment['tag'],q,'p2_scheme_a');payload=actual.cache.get_request(request,verify_input=True)
            expected=_canonical_response(payload,request);raw=S.read(entry['shared_observation']['actual_P2_raw_file']['path'])
            key=G.identity(request)[0]
            if raw.get('words_result')!=expected.get('words_result') or raw.get('_actual_P2_source',{}).get('request_key_sha256')!=key:raise ValueError('P2 main actual receipt differs from materialized text/boxes/probabilities')
            entry['actual_main_request']={'request_id':request['request_id'],'key':key,'endpoint':request['endpoint'],'input':S.ref(request['image_path']),'receipt':S.ref(Path(config['state_dir'])/'responses'/(key+'.json'))}
            coverage=entry['shared_observation']['actual_coverage_identity'];entry['actual_coverage_request']=None
            if coverage:
                logical=coverage['logical_P2_source_crop_id'];source=sources[logical];proof=proofs[logical]
                if proof['actual_request_id']!=coverage['request_id'] or proof['actual_request_key_sha256']!=coverage['request_key_sha256']:raise ValueError('P2 coverage identity is not its actual paid parent')
                geometry=C.coverage_geometry(pg,expected,actual.logical[logical],sources)
                mapped=A.map_back(canonical[logical].get('words_result') or [],geometry['metas'],geometry['scale'])
                if S.read(entry['shared_observation']['actual_P2_retry_mapped_file']['path'])!=mapped:raise ValueError('P2 coverage words differ from parent tile→canonical→page proof')
                entry['actual_coverage_request']={'request_id':proof['actual_request_id'],'key':proof['actual_request_key_sha256'],'endpoint':proof['endpoint'],'materialized_observation':proof}
            entry.update(page_id=pid,file_id=segment['tag'],materialized_observation_manifest=meta_ref,
                materialized_supplemental_observations=[v for rid,v in proofs.items() if int(actual.logical[rid]['page'])==q],
                source_graphics_not_consumed=[v for v in omitted if int(actual.logical[v['request_id']]['page'])==q])
            entries[pid]=entry
    return entries


def validate_contract(contract_path,config):
    """Verify stage1 main gates, then stage2 source-gap gates before coverage reads."""
    E.prepare_modules(config['source_root']);import v3_layers as V
    final_contract=E.contract(contract_path);main_root=Path(config['first_pass']);main_config=S.read(main_root/'config.json')
    main_contract=E.contract(main_root/'execution_contract.json');first_root=Path(config.get('initial_firstpass') or main_config['first_pass']);first_config=S.read(first_root/'config.json')
    first_config['_materialized_export_root']=str(Path(config['_export_scratch'])/'firstpass_materialized')
    requests,sources,source_plan=C.load_registry(config);p2entries=firstpass_entries(first_config,requests,sources)
    cache=LedgerReceiptCache(config['state_dir']);main_entries={};main_gates={}
    # Validate every complete stage-one predicate before opening an original main.
    for segment in main_contract['segments']:
        path=Path(segment['orig_scheme_a']).parent/'risk_decisions_before_original.json';document=S.read(path)
        first,inputs=snapshots(main_config,segment,document)
        kinds={v.get('gate_kind') for v in document['decisions'].values()}
        if len(kinds)!=1:raise ValueError('Main risk predicate mode is not uniform and declared')
        kind=main_config.get('gate_kind',next(iter(kinds)))
        decisions,allowed=C.verify_gate_data(document,segment,S.read(first/'round3_steps.json'),S.read(first/'prediction.json')['pages'],kind,'main_only',requests,sources,V.is_tax_form)
        main_gates[segment['tag']]={'path':S.ref(path),'decisions':decisions,'allowed':allowed,'inputs':inputs}
    for segment in main_contract['segments']:
        folder=Path(segment['orig_scheme_a']);gate=main_gates[segment['tag']]
        for pg in S.read(folder/'call_summary.json')['pages']:
            q=str(pg['page']);pid=segment['page_map'][q];entry={'P2_source_provenance':p2entries[pid]}
            if gate['decisions'][q]['selected']:
                entry.update(page_original(pg,folder,gate['allowed'][q]['main'],None,gate,sources,main_config,cache,p2entries[pid]))
            else:
                if pg.get('observation_policy')!=DERIVED or pg.get('actual_recovery') is not None:raise ValueError('Unselected page pretends to contain an original main')
                path=folder/'raw'/f'p{int(q):02d}_main_accurate.json'
                if S.sha(path)!=p2entries[pid]['derived_original_main']['sha256']:raise ValueError('Derived consumer words/probabilities changed after packed P2 mapping')
            main_entries[pid]=entry
    # All actual original-main source CV gaps were independently recomputed above.
    from . import source_gap
    final_gates={}
    originals={s['tag']:s for s in E.contract(config['contract'])['segments']}
    for segment in final_contract['segments']:
        path=Path(segment['orig_scheme_a']).parent/'risk_decisions_before_original.json';document=S.read(path)
        first,inputs=snapshots(config,segment,document);staged=S.read(first/'execution_segment.json')
        decisions=source_gap.decisions(originals[segment['tag']],staged,S.read(first/'round3_steps.json')['S6_竖排融合'],S.read(first/'prediction.json')['pages'])
        if document['decisions']!=decisions:raise ValueError('Source-gap coverage predicate differs from independently recomputed actual-main/source geometry')
        allowed={};planned=[]
        for q,value in decisions.items():
            if not value['selected']:continue
            main=main_request(requests,segment['tag'],q,'orig_scheme_a')
            cov=[r for r in requests if r['kind']=='coverage_retry' and r.get('segment')==segment['tag'] and int(r['page'])==int(q) and sources[r['request_id']]['scheme_a']=='orig_scheme_a']
            if len(cov)!=1:raise ValueError('Selected source gap lacks one exact true original coverage request')
            allowed[q]={'main':main,'coverage':cov[0]};planned.extend({'request_id':r['request_id'],'key':G.identity(r)[0]} for r in (main,cov[0]))
        order=lambda r:(r['request_id'],r['key'])
        if sorted(planned,key=order)!=sorted(document['planned_original_requests'],key=order):raise ValueError('Final original coverage plan differs from source-only pre-response gate')
        final_gates[segment['tag']]={'path':S.ref(path),'decisions':decisions,'allowed':allowed,'inputs':inputs}
    entries={};policies={};endpoints={}
    for segment in final_contract['segments']:
        folder=Path(segment['orig_scheme_a']).resolve();p2=Path(segment['p2_scheme_a']).resolve();gate=final_gates[segment['tag']]
        for pg in S.read(folder/'call_summary.json')['pages']:
            q=int(pg['page']);pid=segment['page_map'][str(q)];entry=copy.deepcopy(main_entries[pid]);prior=entry['P2_source_provenance'];policy=pg['observation_policy']
            entry.update(page_id=pid,file_id=segment['tag'],execution_page=q,observation_policy=policy,mixed_original_summary=S.ref(folder/'call_summary.json'))
            policies[folder,q]=policy;policies[p2,q]='actual_P2'
            if prior['actual_coverage_request']:endpoints[p2,q]=prior['actual_coverage_request']['endpoint']
            if gate['decisions'][str(q)]['selected']:
                allowed=gate['allowed'][str(q)]
                entry.update(page_original(pg,folder,allowed['main'],allowed['coverage'],gate,sources,config,cache,prior));endpoints[folder,q]=allowed['coverage']['endpoint']
            elif policy==ACTUAL:
                if 'actual_original_main' not in entry:raise ValueError('Final page pretends to inherit a nonexistent true original main')
                path=folder/'raw'/f'p{q:02d}_main_{pg["route"]["api"]}.json'
                if S.sha(path)!=entry['actual_original_main']['sha256'] or pg.get('actual_recovery')!=entry['actual_original_recovery']:raise ValueError('Copied main-only observation or its stage-one gate lineage changed')
                entry['actual_original_main']=S.ref(path)
            else:
                if policy!=DERIVED or pg.get('actual_recovery') is not None:raise ValueError('Unknown or fake inherited source policy')
                path=folder/'raw'/f'p{q:02d}_main_accurate.json';retry=folder/'raw'/f'p{q:02d}_retry_mapped.json'
                if S.sha(path)!=prior['derived_original_main']['sha256'] or pg.get('shared_observation')!=prior['shared_observation']:raise ValueError('Derived final consumer view changed actual P2 words/coordinates/probabilities')
                expected=prior['derived_original_retry']
                if retry.exists()!=bool(expected) or (expected and S.sha(retry)!=expected['sha256']):raise ValueError('Derived final coverage changed')
                entry.update(original_view_role='derived_P2_coordinates_not_an_original_OCR_input',derived_main=S.ref(path),derived_retry=S.ref(retry) if expected else None,
                    independent_original_alternative=False,distinct_whole_page_main_request_count=1,
                    distinct_text_observation_request_count=len({prior['actual_main_request']['key']}|({prior['actual_coverage_request']['key']} if prior['actual_coverage_request'] else set())))
            entry['final_source_gap_gate']={'decision_file':gate['path'],'predicate':gate['decisions'][str(q)],'phase_A_inputs':gate['inputs']}
            entries[pid]=entry
    return entries,policies,endpoints
