"""One genuine P2 observation, reused by original-A late consumer interfaces.

Original source image and local seal boxes remain geometry inputs. The internal
derived view is explicitly not an original-image OCR submission or second vote.
All original-A raw/retry paths are denied throughout each worker.
"""
from __future__ import annotations
import argparse
import builtins
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import copy
import io
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys

from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.core.scheduler import source_audit
from ocr_suite.rules import retry,noop_reread as N
from ocr_suite.rules.quality import quality_guards

ROOT=Path(__file__).resolve().parents[4]
BASE=ROOT/'test_run/v2_cost_round6/p2_shared_view'
STABLE=ROOT/'test_run/v2_cost_round4/integrated_1_1/runs'
BASE_PROTOCOL={
    'name':'single_P2_observation_shared_consumer_view:1.0',
    'actual_text_observations':'Retain genuine P2 main and P2 coverage; B,selected U,bounded R,vertical retain their genuine single-request observations',
    'removed':'All original-main and original-coverage requests',
    'derived_view':'P2 main/retry word and character coordinates transformed through common PDF points into original canonical geometry; actual P2 probabilities preserved',
    'original_image_role':'Unmodified source raster and local seal/line geometry only; never represented as an OCR input',
    'independent_P2_observation_count':1,
    'consistency_check':'Remove duplicate P2 text alternatives; original frozen checker sequentially tries candidates and never gains a second independent vote',
    'routing_reads_reference':False,'original_A_raw_and_coverage_runtime_reads':'forbidden',
    'source_rules_modified':False,'new_API_calls':0,'quality_status':'not_yet_validated',
}


from . import rules as SC
PROTOCOL={**BASE_PROTOCOL,'source_constraints':SC.PROTOCOL}


@contextmanager
def deny_original_raw(prefixes):
    old_builtin,old_io=builtins.open,io.open
    denied=[]
    roots=[Path(p).resolve() for p in prefixes]
    def checked(path,mode='r'):
        if isinstance(path,(str,bytes,Path)) and not any(c in str(mode) for c in 'wax+'):
            file=Path(path).resolve()
            if any(file.is_relative_to(root) for root in roots):
                denied.append(str(file));raise RuntimeError('Original A raw/retry read forbidden: '+str(file))
    def op(file,mode='r',*a,**k):checked(file,mode);return old_builtin(file,mode,*a,**k)
    def ip(file,mode='r',*a,**k):checked(file,mode);return old_io(file,mode,*a,**k)
    builtins.open,io.open=op,ip
    try:yield denied
    finally:builtins.open,io.open=old_builtin,old_io


def transform(value,sx,sy):
    if isinstance(value,dict):
        out={k:transform(v,sx,sy) for k,v in value.items()}
        if all(k in value for k in ('left','top','width','height')):
            out.update(left=round(value['left']*sx),top=round(value['top']*sy),width=round(value['width']*sx),height=round(value['height']*sy))
        elif 'x' in value and 'y' in value:out.update(x=round(value['x']*sx),y=round(value['y']*sy))
        return out
    if isinstance(value,list):return [transform(v,sx,sy) for v in value]
    return copy.deepcopy(value)


def p2_view(sg,base,supp,sources,state,work):
    import cv2
    import numpy as np
    import opt2_scheme_a_call as A
    from baidu_ocr.blind20_local import load_bgr,text_segments
    original=Path(sg['p2_scheme_a']);folder=work/'actual_p2';(folder/'raw').mkdir(parents=True,exist_ok=True)
    (folder/'renders').symlink_to((original/'renders').resolve(),target_is_directory=True)
    summary=E.read_json(original/'call_summary.json');cache=LedgerReceiptCache(state);observations={};used=[]
    for pg in summary['pages']:
        page=int(pg['page'])
        req=next(r for r in base if r.get('file_id',r.get('segment'))==sg['tag'] and r['kind']=='scheme_a_main' and int(r['page'])==page and '_p2_scheme_a_' in r['request_id'])
        payload=cache.get_request(req,verify_input=True);main=retry._canonical_response(payload,req)
        main['_actual_P2_source']={'request_id':req['request_id'],'request_key_sha256':G.identity(req)[0],'role':'single_actual_P2_main_observation'}
        mainpath=folder/'raw'/f'p{page:02d}_main_accurate.json';E.write_json(mainpath,main);used.append(req['request_id'])
        pg['route']['api']='accurate';pg['main_ok']=True;pg['n_words_main']=len(main.get('words_result') or [])
        image=load_bgr(pg['image_ref']);segments,mask=text_segments(image,seal_boxes=pg['route']['seal_boxes']);need=[s for s in segments if not s['in_seal']]
        before=A.coverage(need,mask,main.get('words_result') or [],image.shape);missing=[s for s in before if not s['covered']]
        cov=[r for r in supp if r.get('segment')==sg['tag'] and r['kind']=='coverage_retry' and int(r['page'])==page and sources[r['request_id']]['scheme_a']=='p2_scheme_a']
        if len(cov)>1 or bool(cov)!=bool(missing):raise ValueError('P2 coverage presence differs from actual main selection')
        mapped=[];retry_path=None;coverage_identity=None
        if cov:
            request=cov[0];source=sources[request['request_id']]
            canvas,metas,scale=A.build_composite(image,[s['bbox'] for s in missing])
            if canvas.shape[0]>8000:
                factor=8000/canvas.shape[0];canvas=cv2.resize(canvas,None,fx=factor,fy=factor)
                for m in metas:m['dst']=[v*factor for v in m['dst']]
                scale*=factor
            expected=cv2.imread(request['canonical_image_path'])
            if expected is None or not np.array_equal(canvas,expected) or metas!=source['metas'] or scale!=source['scale'] or missing!=source['missing']:
                raise ValueError('P2 coverage source selection or pixels changed')
            canonical=retry._canonical_response(cache.get_request(request,verify_input=True),request)
            mapped=A.map_back(canonical.get('words_result') or [],metas,scale)
            retry_path=folder/'raw'/f'p{page:02d}_retry_mapped.json';E.write_json(retry_path,mapped)
            coverage_identity={'request_id':request['request_id'],'request_key_sha256':G.identity(request)[0]};used.append(request['request_id'])
        after=A.coverage(need,mask,(main.get('words_result') or [])+mapped,image.shape)
        pg['coverage']={'expected_line_boxes':len(need),'covered_first_pass':sum(s['covered'] for s in before),'missing_first_pass':len(missing),
                        'retry':{'n_retry_words':len(mapped),'n_missing_after':sum(not s['covered'] for s in after)} if cov else None,
                        'still_missing':[s for s in after if not s['covered']],'seal_region_boxes_excluded':sum(s['in_seal'] for s in segments)}
        observations[page]={'main_request':req,'main_file':mainpath,'retry_file':retry_path,'coverage_identity':coverage_identity}
    E.write_json(folder/'call_summary.json',summary)
    return {**sg,'p2_scheme_a':str(folder)},observations,used


def shared_original_view(sg,observations,work):
    original_summary=E.read_json(Path(sg['orig_scheme_a'])/'call_summary.json')
    p2_summary=E.read_json(Path(sg['p2_scheme_a'])/'call_summary.json');p2_pages={int(p['page']):p for p in p2_summary['pages']}
    folder=work/'derived_original_consumer';(folder/'raw').mkdir(parents=True,exist_ok=True)
    # Renders are genuine original source images, used only for geometry.
    (folder/'renders').symlink_to((Path(sg['orig_scheme_a'])/'renders').resolve(),target_is_directory=True)
    pages=[];audit=[]
    for old_pg in original_summary['pages']:
        page=int(old_pg['page']);source_pg=p2_pages[page];obs=observations[page]
        sx=source_pg['width_pdf']/source_pg['width_px']*old_pg['width_px']/old_pg['width_pdf']
        sy=source_pg['height_pdf']/source_pg['height_px']*old_pg['height_px']/old_pg['height_pdf']
        if not all(math.isfinite(v) and v>0 for v in (sx,sy)):raise ValueError('Unsupported common PDF coordinate transform')
        record={'provider':'Baidu_accurate_P2','source_view':'p2_scheme_a','actual_main_request_id':obs['main_request']['request_id'],
                'actual_main_request_key_sha256':G.identity(obs['main_request'])[0],
                'actual_P2_raw_file':{'path':str(obs['main_file']),'sha256':E.sha(obs['main_file'])},
                'actual_P2_retry_mapped_file':{'path':str(obs['retry_file']),'sha256':E.sha(obs['retry_file'])} if obs['retry_file'] else None,
                'actual_coverage_identity':obs['coverage_identity'],
                'P2_canonical_to_original_canonical':{'scale_x':sx,'scale_y':sy,'translation_x':0,'translation_y':0,'via':'common_PDF_pt','rounding':'nearest integer canonical pixel, same original mapped_response convention'},
                'independent_observation_count':1,'original_image_ref_role':'source_geometry_only_not_OCR_input'}
        main=E.read_json(obs['main_file']);derived={**copy.deepcopy(main),'words_result':transform(main.get('words_result') or [],sx,sy),
                 '_shared_P2_observation':record,'_observation_policy':'derived_P2_consumer_view_not_original_API'}
        E.write_json(folder/'raw'/f'p{page:02d}_main_accurate.json',derived)
        if obs['retry_file']:
            E.write_json(folder/'raw'/f'p{page:02d}_retry_mapped.json',transform(E.read_json(obs['retry_file']),sx,sy))
        # Preserve only source/local geometry metadata from the original view.
        keys=('page','image_ref','width_px','height_px','width_pdf','height_pdf')
        pg={k:copy.deepcopy(old_pg[k]) for k in keys}
        pg.update(route={**copy.deepcopy(old_pg['route']),'api':'accurate','provider':'Baidu_accurate_P2_shared_consumer_view'},
                  main_ok=True,n_words_main=len(derived['words_result']),coverage={'status':'derived_P2_support_not_original_coverage_API','P2_source_coverage':copy.deepcopy(source_pg['coverage'])},
                  shared_observation=record)
        pages.append(pg);audit.append({'page':page,**record})
    E.write_json(folder/'call_summary.json',{'pages':pages,'observation_policy':'derived_P2_consumer_view_not_original_API',
                 'independent_observation_count':1,'original_A_API_requests':0,'original_coverage_API_requests':0,'protocol':PROTOCOL})
    E.write_json(work/'shared_view_audit.json',audit)
    return {**sg,'orig_scheme_a':str(folder)}


@contextmanager
def one_P2_alternative():
    import consistency_check as C
    original=C.check_pred;calls=[]
    def check(pred,alts_of=None,reread=None):
        def unique(page):
            values=alts_of(page) if alts_of else []
            # The third adapter alternative is the same physical P2 observation
            # in another coordinate view. Keep it out of the evidence list.
            kept=list(values[:2]);calls.append({'page':page,'input_alternatives':len(values),'kept_alternatives':len(kept),'shared_P2_not_second_independent_vote':True})
            return kept
        return original(pred,unique,reread)
    C.check_pred=check
    try:yield calls
    finally:C.check_pred=original


def worker(config,tag):
    E.install_offline_guard();selected=E.prepare_modules(config['source_root'])
    sg=next(s for s in E.contract(config['contract'])['segments'] if s['tag']==tag)
    work=Path(config['out'])/'intermediate'/tag;work.mkdir(parents=True,exist_ok=True)
    base=G.load_request_plan(config['request_plan']);supp=G.load_request_plan(config['supplemental_plan']);prepared=G.load_request_plan(config['u_plan'])
    source=E.read_json(config['supplemental_plan']);source_path=Path(source['source_plan'])
    if not source_path.is_absolute():source_path=(Path(config['supplemental_plan']).parent/source_path).resolve()
    if E.sha(source_path)!=source['source_plan_sha256']:raise ValueError('Source plan changed')
    sources={r['request_id']:r for r in E.read_json(source_path)['requests']}
    forbidden=config['all_original_raw_prefixes']
    with deny_original_raw(forbidden) as denied:
        staged,observations,p2_used=p2_view(sg,base,supp,sources,config['state_dir'],work)
        staged=shared_original_view(staged,observations,work)
        gate,_=G.plan_segment(staged,selected,base,work/'U_gate')
        from experiments.v2_cost_round4.selective_a.p2_replan import choose_existing_U
        u_path=work/'selected_U.json';tasks,u_report=choose_existing_U(staged,gate,base,prepared,config['state_dir'],u_path)
        staged={**staged,'p2_u_raw':str(u_path)}
        staged,reread=N.apply_to_segment(staged,work/'reread_gate',selected,supp,state_dir=config['state_dir'],api_plan_path=config['supplemental_plan'])
        errors=E.validate_segment(staged)
        if errors:raise ValueError(str(errors))
        paid_local={int(q) for task in tasks for q in task['page_map']}
        with G.scheduled_fill(gate,paid_local):c,base_log=E.make_scheme_e(staged,selected,work)
        # Copy only already-verified source-PDF CV line geometry, no OCR text.
        from experiments.v2_cost_round5.cross_page_pack.joint import checked_lines
        lines=Path(config['geometry_cache_root'])/tag/'lines'
        if lines.is_dir():checked_lines(lines,work/'lines',sg['pdf'])
        with quality_guards(work/'quality',certificate=True,table=True,page_map=sg['page_map']),one_P2_alternative() as alternatives:
            with SC.header_guard(staged,work):
                pred,log=E.run_v2(c,staged,selected,work)
            pred,formal_audit=SC.formal_field_fuse(pred,staged,work)
            pred,boundary_audit=SC.identifier_boundaries(pred,staged,work)
        pages={pid:{**pred[q],'text':'\n'.join(s.get('text') or '' for s in pred[q]['sections'])} for q,pid in sg['page_map'].items()}
        baseline_work=Path(config['baseline_intermediate'])/tag
        c_equal=c==E.read_json(baseline_work/'baseline_c.json')
        steps_equal=E.read_json(work/'round3_steps.json')==E.read_json(baseline_work/'round3_steps.json')
        if not c_equal or not steps_equal:raise ValueError('Shared original view unexpectedly changed an earlier B/P2/U/R/S6 state')
        original_equivalence=E.read_json(baseline_work/'equivalence.json')
        if gate['U_candidate_page_ids']!=original_equivalence['gate']['U_candidate_page_ids'] or u_report['task_ids']!=original_equivalence['retained_U_task_ids'] or u_report['billable_page_units']!=original_equivalence['U_paid_page_count']:
            raise ValueError('Unchanged actual P2 unexpectedly changed U selection or paid context')
        if denied:raise ValueError('Original-A source was read')
    ids=[r['request_id'] for r in base if r.get('file_id',r.get('segment'))==tag and r['endpoint']=='docparser_standard']
    ids+=p2_used+[r['request_id'] for r in tasks]
    ids += [r['request_id'] for r in supp if r.get('segment')==tag and (r['kind']=='vertical' or r['kind']=='reread' and r['request_id'] not in reread['skipped_request_ids'])]
    report={'tag':tag,'request_ids':sorted(set(ids)),'actual_P2_request_ids':p2_used,'selected_U':u_report,'reread_gate':reread,
            'derived_view_policy':'derived_P2_consumer_view_not_original_API','original_raw_access_denials':denied,
            'original_A_or_coverage_payload_read':False,'no_original_API_receipts_fabricated':True,
            'baseline_C_equal_1_1':c_equal,'all_round3_steps_and_S6_equal_1_1':steps_equal,'U_gate_task_IDs_and_paid_pages_equal_1_1':True,'independent_P2_observation_count':1,'source_header_constraints':E.read_json(work/'source_header_constraint.json'),'identifier_boundaries':boundary_audit,'formal_field_fuse':formal_audit,'consistency_alternative_audit':alternatives,'new_API_calls':0}
    E.write_json(work/'prediction.json',{'pages':pages});E.write_json(work/'execution_segment.json',staged);E.write_json(work/'report.json',report)


def run(cohort,out=None,workers=2):
    stable=STABLE/cohort;config=E.read_json(stable/'worker_config.json')
    output=Path(out or BASE/'source_constraints/single_receipt'/cohort).resolve()
    if not output.is_relative_to(BASE.resolve()):raise ValueError('Write inside R6 shared-view experiment only')
    output.mkdir(parents=True,exist_ok=True)
    if (output/'report.json').exists():raise ValueError('Use a new output')
    all_original_raw=[]
    for sibling in ['original','external','holdout']:
        sibling_cfg=E.read_json(STABLE/sibling/'worker_config.json')
        all_original_raw += [str(Path(s['orig_scheme_a'])/'raw') for s in E.contract(sibling_cfg['contract'])['segments']]
    config.update(cohort=cohort,out=str(output),geometry_cache_root=str(stable/'intermediate'),baseline_intermediate=str(stable/'intermediate'),all_original_raw_prefixes=all_original_raw)
    E.write_json(output/'config.json',config);E.write_json(output/'protocol_before_predictions.json',PROTOCOL)
    files=[Path(__file__).resolve(),Path(SC.__file__).resolve()]+list((ROOT/'ocr_suite').rglob('*.py'))
    frozen={str(p):E.sha(p) for p in files}
    frozen.update({config[k]:E.sha(config[k]) for k in ['contract','request_plan','supplemental_plan','u_plan']})
    source=source_audit(config['source_root']);E.write_json(output/'input_code_freeze.json',frozen)
    tags=[s['tag'] for s in E.contract(config['contract'])['segments']]
    def one(tag):
        with (output/(tag+'.log')).open('w') as log:
            r=subprocess.run([sys.executable,'-B','-m','experiments.v2_cost_round6.p2_shared_view.source_constraints.replay','worker','--config',str(output/'config.json'),'--tag',tag],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        if r.returncode:raise RuntimeError(str(output/(tag+'.log')))
        return E.read_json(output/'intermediate'/tag/'report.json')
    with ThreadPoolExecutor(max_workers=workers) as pool:reports=list(pool.map(one,tags))
    if any(E.sha(p)!=sha for p,sha in frozen.items()) or source_audit(config['source_root'])!=source:raise ValueError('Code/source inputs changed')
    pages={};segments=[]
    for tag in tags:
        pages.update(E.read_json(output/'intermediate'/tag/'prediction.json')['pages']);segments.append(E.read_json(output/'intermediate'/tag/'execution_segment.json'))
    baseline=E.read_json(stable/'prediction.json')['pages']
    E.write_json(output/'prediction.json',{'version':'R6_P2_shared_source_constraints_single_receipts','pages':pages,'reference_read':False,'network_calls':0})
    contract=E.read_json(config['contract']);contract['segments']=segments;E.write_json(output/'execution_contract.json',contract)
    ids=sorted({rid for report in reports for rid in report['request_ids']})
    E.write_json(output/'request_schedule.json',{'request_ids':ids,'original_A_and_original_coverage_requests':0})
    report={'status':'completed_candidate','cohort':cohort,'pages':len(pages),'complete_objects_equal_1_1':pages==baseline,
            'changed_page_ids':sorted(pid for pid in pages if pages[pid]!=baseline[pid]),
            'seal_changed_page_ids':sorted(pid for pid in pages if pages[pid].get('seal','')!=baseline[pid].get('seal','')),
            'baseline_C_and_all_S6_states_equal_1_1':all(r['baseline_C_equal_1_1'] and r['all_round3_steps_and_S6_equal_1_1'] for r in reports),'U_gate_task_IDs_paid_context_equal_1_1':True,'all_original_raw_paths_runtime_denied':True,'denied_original_source_prefix_count':len(all_original_raw),'original_raw_reads':0,'P2_independent_observation_count':1,
            'U_paid_pages':sum(r['selected_U']['billable_page_units'] for r in reports),'new_API_calls':0}
    E.write_json(output/'report.json',report);print(json.dumps(report,ensure_ascii=False))
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['run','worker']);parser.add_argument('--cohort',choices=['original','external','holdout']);parser.add_argument('--out');parser.add_argument('--workers',type=int,default=2);parser.add_argument('--config');parser.add_argument('--tag')
    args=parser.parse_args()
    if args.action=='worker':worker(E.read_json(args.config),args.tag)
    else:run(args.cohort,args.out,args.workers)
