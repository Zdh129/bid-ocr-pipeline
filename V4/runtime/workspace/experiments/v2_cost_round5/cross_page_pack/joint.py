"""Causal replay of packed supplemental observations with honest whole fallback.

Both main-A views and source B stay fixed. Coverage is remapped from actual new
receipts, then U and the bounded reread gate are reselected. Original successful
ROI receipts can only fill a new need when their units and canvas still match.
"""
from __future__ import annotations
import argparse
import copy
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys

from ocr_suite.core import engine as E, u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.core.scheduler import source_audit
from ocr_suite.rules import noop_reread as N, retry
from ocr_suite.rules.quality import quality_guards
from experiments.v2_cost_round4.selective_a.p2_replan import choose_existing_U
from .plan import ROOT,DEFAULT_OUT,RUNS,read,write,digest


def copy_a(source,dest):
    source,dest=Path(source),Path(dest);(dest/'raw').mkdir(parents=True,exist_ok=True)
    # Do not carry old retry aggregates into a new observation view.
    shutil.copyfile(source/'call_summary.json',dest/'call_summary.json')
    for p in (source/'raw').glob('*_main_*.json'):shutil.copyfile(p,dest/'raw'/p.name)
    if not (dest/'renders').exists():(dest/'renders').symlink_to((source/'renders').resolve(),target_is_directory=True)
    return str(dest)


def reader_for(config,cohort,cache):
    index=read(config['response_index'])
    responses=index['responses'];packed=G.load_request_plan(config['packed_plan'])
    groups={p['source_key']:p for p in read(config['mapping'])['placements']}
    selected={r['request_id']:r for r in packed}
    opened_fallback=[];derived=[]
    def get(request):
        key=cohort+'/'+request['request_id']
        record=responses.get(key)
        if record:
            if digest(record['canonical_response'])!=config['derived_hashes'][key]:raise ValueError('Derived response changed')
            derived.append({'request_id':request['request_id'],'packed_request_id':record['packed_request_id'],'attempted_packed_request_ids':record.get('attempted_packed_request_ids',[record['packed_request_id']]),'source':'new_packed_API'})
            return read(record['canonical_response'])
        # Explicit, successful old request remains payable when a packed group
        # cannot safely be assigned. Never fabricate or silently omit that call.
        payload=cache.get_request(request,verify_input=True)
        opened_fallback.append(request['request_id'])
        parent=next((p['packed_request_id'] for p in groups.values() if any(a['cohort']==cohort and a['request']['request_id']==request['request_id'] for a in p['source']['aliases'])),None)
        if parent:derived.append({'request_id':request['request_id'],'packed_request_id':parent,'attempted_packed_request_ids':index.get('extra_attempts_for_fallback',{}).get(key,[parent]),'source':'unassignable_packed_probe_then_payable_single_fallback'})
        return retry._canonical_response(payload,request)
    return get,opened_fallback,derived


def coverage(sg,supplemental,sources,get,work):
    import cv2
    import hashlib
    import numpy as np
    import opt2_scheme_a_call as A
    from baidu_ocr.blind20_local import load_bgr,text_segments
    audits=[]
    for which in ('orig_scheme_a','p2_scheme_a'):
        original_folder=sg[which];sg[which]=copy_a(original_folder,work/which)
        folder=Path(sg[which]);summary=read(folder/'call_summary.json')
        for pg in summary['pages']:
            image=load_bgr(pg['image_ref']);segments,text=text_segments(image,seal_boxes=pg['route']['seal_boxes'])
            need=[s for s in segments if not s['in_seal']]
            main=read(folder/'raw'/f"p{pg['page']:02d}_main_{pg['route']['api']}.json").get('words_result') or []
            before=A.coverage(need,text,main,image.shape);missing=[s for s in before if not s['covered']]
            matches=[r for r in supplemental if r.get('segment')==sg['tag'] and r['kind']=='coverage_retry' and int(r['page'])==int(pg['page']) and sources[r['request_id']]['scheme_a']==which]
            if bool(missing)!=bool(matches) or len(matches)>1:raise ValueError('Main-fixed coverage reselect changed request presence')
            pg['coverage']={'expected_line_boxes':len(need),'covered_first_pass':sum(s['covered'] for s in before),'missing_first_pass':len(missing),'retry':None,'still_missing':missing,'seal_region_boxes_excluded':sum(s['in_seal'] for s in segments)}
            if not matches:continue
            req=matches[0];source=sources[req['request_id']]
            canvas,metas,scale=A.build_composite(image,[m['bbox'] for m in missing])
            if canvas.shape[0]>8000:
                factor=8000/canvas.shape[0];canvas=cv2.resize(canvas,None,fx=factor,fy=factor)
                for meta in metas:meta['dst']=[v*factor for v in meta['dst']]
                scale*=factor
            frozen=cv2.imread(req['canonical_image_path'])
            if missing!=source['missing'] or metas!=source['metas'] or scale!=source['scale'] or frozen is None or not np.array_equal(canvas,frozen):
                raise ValueError('Coverage selection/pixels changed; old packed crop cannot be borrowed')
            mapped=A.map_back(get(req).get('words_result') or [],metas,scale)
            write(folder/'raw'/f"p{pg['page']:02d}_retry_mapped.json",mapped)
            after=A.coverage(need,text,main+mapped,image.shape)
            pg['coverage'].update(retry={'retry_api':'accurate','n_missing_before':len(missing),'n_retry_words':len(mapped),'n_missing_after':sum(not s['covered'] for s in after),'composite':req['canonical_image_path']},still_missing=[s for s in after if not s['covered']])
            audits.append({'request_id':req['request_id'],'main_fixed_selector_equal':True,'whole_canonical_canvas_pixels_equal':True,'metas_and_scale_equal':True})
        write(folder/'call_summary.json',summary)
    return sg,audits


def materialize_reread(sg,selected,supplemental,sources,get,work):
    import cv2
    import numpy as np
    import opt2_scheme_a_call as A
    from baidu_ocr.postprocess import reread as R
    proof=N.plan_segment(sg,selected,work/'pre_reread')
    skip=set(proof['existing_nonconsumer_skipped_pages'])|set(proof['new_consensus_skipped_pages'])
    all_requests=[r for r in supplemental if r.get('segment')==sg['tag'] and r['kind']=='reread']
    expected={u['id']:u for u in proof['pre_response_units']}
    actual={u['id']:u for r in all_requests for u in sources[r['request_id']]['units']}
    if expected!=actual:raise ValueError('Actual reread selector differs; new montage needs preparation')
    units=[];selected_ids=[];audit=[]
    for req in all_requests:
        if int(req['page']) in skip:continue
        source=sources[req['request_id']]
        image=cv2.imread(str(Path(sg['p2_scheme_a'])/'renders'/f"page-{req['page']:04d}.png"))
        canvas,metas,scale=A.build_composite(image,[u['box_px'] for u in source['units']])
        if canvas.shape[0]>8000:
            factor=8000/canvas.shape[0];canvas=cv2.resize(canvas,None,fx=factor,fy=factor)
            for meta in metas:meta['dst']=[v*factor for v in meta['dst']]
            scale*=factor
        frozen=cv2.imread(req['canonical_image_path'])
        if frozen is None or not np.array_equal(canvas,frozen) or metas!=source['metas'] or scale!=source['scale']:
            raise ValueError('New selected reread canvas differs from frozen source input')
        mapped=A.map_back(get(req).get('words_result') or [],metas,scale)
        for u,meta in zip(source['units'],metas):
            x0,y0,x1,y1=meta['src']
            local=[w for w in mapped if x0-2<=w['location']['left']+w['location']['width']/2<=x1+2 and y0-2<=w['location']['top']+w['location']['height']/2<=y1+2]
            local.sort(key=lambda w:(w['location']['top'],w['location']['left']))
            probs=[(w.get('probability') or {}).get('average') for w in local if (w.get('probability') or {}).get('average') is not None]
            units.append({**u,'r_text':''.join(w['words'] for w in local),'pr':sum(probs)/len(probs) if probs else None,'n_words':len(local)})
        selected_ids.append(req['request_id']);audit.append({'request_id':req['request_id'],'reselected_units_and_pixels_equal':True})
    data={'thresholds':{'AVG_T':R.AVG_T,'MIN_T':R.MIN_T,'SIM_T':R.SIM_T},'units':units,'_pre_response_gate':str(work/'pre_reread/decision_before_reading_reread_responses.json')}
    raw=work/'reread_results.json';write(raw,data)
    fusion=[]
    for u in units:
        if not (u.get('r_text') or '').strip():continue
        if type(u.get('pr')) not in (int,float) or not math.isfinite(u['pr']):raise ValueError('Nonempty reread has unknown confidence')
        fusion.append(copy.deepcopy(u))
    fused=work/'reread_fusion.json';write(fused,{**data,'units':fusion,'_source_sha256':digest(raw)})
    return {**sg,'reread_results':str(raw),'fusion_reread_results':str(fused)},proof,selected_ids,audit


def materialize_vertical(sg,supplemental,sources,get,work):
    from baidu_ocr.postprocess import vertical_margin as V
    groups={};selected=[]
    for req in supplemental:
        if req.get('segment')!=sg['tag'] or req['kind']!='vertical':continue
        source=sources[req['request_id']];words=get(req).get('words_result') or []
        words.sort(key=lambda w:(w['location']['top']//30,w['location']['left']))
        probs=[(w.get('probability') or {}).get('average',0.) for w in words]
        item=groups.setdefault(source['strip_id'],{**source['unit'],'reads':{}})
        item['reads'][source['variant']]={'text':''.join(w['words'] for w in words),'prob':round(sum(probs)/len(probs),4) if probs else 0.}
        selected.append(req['request_id'])
    for value in groups.values():value['best']=max(({'variant':key,**v} for key,v in value['reads'].items() if v['text'].strip()),key=lambda v:v['prob'],default=None)
    path=work/'vertical_results.json';write(path,{'GAP':V.GAP,'PROB_T':V.PROB_T,'units':list(groups.values()),'_observation_role':'actual_new_packed_receipts_or_explicit_payable_single_request_fallback'})
    return {**sg,'vertical_results':str(path)},selected


def checked_lines(source,destination,source_pdf):
    rows=[]
    for path in (source/'lines_cache').glob('*.json'):
        value=read(path)
        if set(value)!={'W_pt','H_pt','h','v'}:raise ValueError('Geometry cache has extra fields')
        if any(type(value[k]) not in (int,float) for k in ['W_pt','H_pt']):raise ValueError('Non-geometric cache dimensions')
        if any(len(v)!=3 or any(type(x) not in (int,float) for x in v) for k in ['h','v'] for v in value[k]):raise ValueError('Geometry cache has nonnumeric line triples')
        target=destination/'lines_cache'/path.name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,target)
        rows.append({'path':str(path),'sha256':digest(path)})
    source_code=ROOT/'repo_fixed/V2/路线代码/rules/baseline_c/lines.py'
    write(destination/'CV_CACHE_AUDIT.json',{'only_source_PDF_OpenCV_line_geometry':True,'schema':['W_pt','H_pt','h','v'],'cached_line_files':rows,'source_PDF_sha256':digest(source_pdf),'CV_module_sha256':digest(source_code),'OCR_text_or_char_sequences_copied':False})


def worker(config,tag):
    E.install_offline_guard();selected=E.prepare_modules(config['source_root'])
    sg=next(s for s in E.contract(config.get('orig_contract') or config['contract'])['segments'] if s['tag']==tag)
    work=Path(config['out'])/'intermediate'/tag;work.mkdir(parents=True,exist_ok=True)
    base=G.load_request_plan(config['request_plan']);supplemental=G.load_request_plan(config['supplemental_plan']);prepared=G.load_request_plan(config['u_plan'])
    api=read(config['supplemental_plan']);source_path=Path(api['source_plan'])
    if not source_path.is_absolute():source_path=(Path(config['supplemental_plan']).parent/source_path).resolve()
    if digest(source_path)!=api['source_plan_sha256']:raise ValueError('Source crop plan changed')
    sources={r['request_id']:r for r in read(source_path)['requests']}
    actual=G.load_request_plan(config['actual_selected_requests'])
    coverage_actual=[r for r in actual if r['kind']=='coverage_retry']
    supplemental=[r for r in supplemental if r['kind']!='coverage_retry']+coverage_actual
    placements=read(config['mapping'])['placements']
    for placement in placements:
        if placement['source']['kind']!='coverage_retry':continue
        for alias in placement['source']['aliases']:
            if alias['cohort']==config['cohort']:sources[alias['request']['request_id']]=alias['source']
    cache=LedgerReceiptCache(config['state_dir']);get,fallback,derived=reader_for(config,config['cohort'],cache)
    sg,coverage_audit=coverage(sg,supplemental,sources,get,work)
    gate,_=G.plan_segment(sg,selected,base,work/'U_gate')
    u_path=work/'selected_U.json';tasks,u_report=choose_existing_U(sg,gate,base,prepared,config['state_dir'],u_path)
    sg={**sg,'p2_u_raw':str(u_path)}
    sg,proof,r_ids,r_audit=materialize_reread(sg,selected,supplemental,sources,get,work)
    sg,v_ids=materialize_vertical(sg,supplemental,sources,get,work)
    sg['supplemental_complete']=True
    errors=E.validate_segment(sg)
    if errors:raise ValueError(str(errors))
    paid={pid for task in tasks for pid in task['page_map'].values()}
    paid_local={int(q) for q,pid in sg['page_map'].items() if pid in paid}
    with G.scheduled_fill(gate,paid_local):c,log=E.make_scheme_e(sg,selected,work)
    lines=Path(config['geometry_cache_root'])/tag/'lines'
    if lines.is_dir():checked_lines(lines,work/'lines',sg['pdf'])
    with quality_guards(work/'quality',certificate=True,table=True,page_map=sg['page_map']):pred,log=E.run_v2(c,sg,selected,work)
    pages={pid:{**pred[q],'text':'\n'.join(s.get('text') or '' for s in pred[q]['sections'])} for q,pid in sg['page_map'].items()}
    # Base main and B are all still retained in this supplemental-only route.
    main_index=read(config['main_observation_index'])
    replaced=set(main_index['entries'])
    ids=[r['request_id'] for r in base if r.get('file_id',r.get('segment'))==tag and r['endpoint']!='docparser_unlimited' and r['request_id'] not in replaced]
    main_mapping=read(config['main_mapping'])
    main_probes=[group['request_id'] for group in main_mapping['groups'] if any(t['original_request']['cohort']==config['cohort'] and t['original_request']['file_id']==tag for t in group['tiles'])]
    ids+=main_probes
    ids += [r['request_id'] for r in tasks]+fallback
    # Packed calls are whole billable requests. A single needed alias pays the
    # entire packed image; global union later removes shared cohort aliases.
    ids += [rid for d in derived for rid in d.get('attempted_packed_request_ids',[d['packed_request_id']])]
    report={'tag':tag,'request_ids':sorted(set(ids)),'fallback_original_request_ids':sorted(set(fallback)),
            'derived_observations':derived,'coverage_reselection':coverage_audit,'new_U':u_report,
            'reread_request_ids':r_ids,'reread_reselection':r_audit,'reread_proof':proof,
            'vertical_request_ids':v_ids,'actual_main_probe_ids':main_probes,'replaced_original_main_ids':[rid for rid in replaced if rid.startswith(tag+'_')],'new_API_calls':0,'route_reads_reference':False}
    write(work/'prediction.json',{'pages':pages});write(work/'execution_segment.json',sg);write(work/'report.json',report)


def run(cohort,response_index,out,packed_plan=None,mapping=None,orig_contract=None,workers=2):
    stable=RUNS/cohort;config=read(stable/'worker_config.json')
    config.update(cohort=cohort,response_index=str(Path(response_index).resolve()),out=str(Path(out).resolve()),
                  packed_plan=str(Path(packed_plan or DEFAULT_OUT/'request_plan.json').resolve()),mapping=str(Path(mapping or DEFAULT_OUT/'mapping.json').resolve()),geometry_cache_root=str(stable/'intermediate'))
    main_root=ROOT/'test_run/v2_cost_round5/main_page_pack/grid9'
    config['orig_contract']=str(Path(orig_contract).resolve()) if orig_contract else str(main_root/'staged_v2'/cohort/'execution_contract.json')
    config['actual_selected_requests']=str(main_root/'staged_v2'/cohort/'selected_requests.json')
    config['main_observation_index']=str(main_root/'materialized_v2/response_index.json')
    config['main_mapping']=str(main_root/'tile_mapping.json')
    index=read(response_index);config['derived_hashes']={k:digest(v['canonical_response']) for k,v in index['responses'].items()}
    out=Path(config['out']);out.mkdir(parents=True,exist_ok=True)
    if (out/'report.json').exists():raise ValueError('Use a new replay output')
    pinned={str(p):digest(p) for p in Path(__file__).parent.glob('*.py')}
    pinned.update({config[k]:digest(config[k]) for k in ['contract','request_plan','supplemental_plan','u_plan','response_index','packed_plan','mapping','orig_contract','actual_selected_requests','main_observation_index','main_mapping']})
    source_before=source_audit(config['source_root']);write(out/'config.json',config);write(out/'input_code_freeze.json',pinned)
    tags=[s['tag'] for s in E.contract(config.get('orig_contract') or config['contract'])['segments']]
    def one(tag):
        with (out/(tag+'.log')).open('w') as stream:
            result=subprocess.run([sys.executable,'-B','-m',__name__ if __name__!='__main__' else 'experiments.v2_cost_round5.cross_page_pack.joint','worker','--config',str(out/'config.json'),'--tag',tag],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT)
        if result.returncode:raise RuntimeError(str(out/(tag+'.log')))
        return read(out/'intermediate'/tag/'report.json')
    with ThreadPoolExecutor(max_workers=workers) as pool:reports=list(pool.map(one,tags))
    if any(digest(p)!=sha for p,sha in pinned.items()) or source_audit(config['source_root'])!=source_before:raise ValueError('Frozen code/inputs changed during causal run')
    pages={};segments=[]
    for tag in tags:pages.update(read(out/'intermediate'/tag/'prediction.json')['pages']);segments.append(read(out/'intermediate'/tag/'execution_segment.json'))
    baseline=read(stable/'prediction.json')['pages']
    write(out/'prediction.json',{'version':'R5_main_and_actual_coverage_causal','pages':pages,'reference_read':False,'network_calls':0})
    contract=read(config['contract']);contract['segments']=segments;write(out/'execution_contract.json',contract)
    ids=sorted({rid for report in reports for rid in report['request_ids']})
    write(out/'request_schedule.json',{'request_ids':ids,'includes_whole_pack_and_explicit_fallback':True})
    summary={'status':'completed_candidate','cohort':cohort,'pages':len(pages),'full_objects_equal_1_1':pages==baseline,
             'changed_page_ids':sorted(pid for pid in pages if pages[pid]!=baseline[pid]),
             'seal_changed_page_ids':sorted(pid for pid in pages if pages[pid].get('seal','')!=baseline[pid].get('seal','')),
             'fallback_original_request_ids':sorted({r for item in reports for r in item['fallback_original_request_ids']}),
             'U_paid_pages':sum(r['new_U']['billable_page_units'] for r in reports),
             'coverage_selector_and_pixels_recomputed_equal':True,'reread_selector_and_pixels_recomputed_equal':True,
             'U_and_bounded_reread_gate_recomputed':True,'new_API_calls':0}
    write(out/'report.json',summary);print(json.dumps(summary,ensure_ascii=False))
    return summary


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['run','worker']);parser.add_argument('--cohort',choices=['original','external','holdout']);parser.add_argument('--index');parser.add_argument('--out');parser.add_argument('--packed-plan');parser.add_argument('--mapping');parser.add_argument('--orig-contract');parser.add_argument('--workers',type=int,default=2);parser.add_argument('--config');parser.add_argument('--tag')
    args=parser.parse_args()
    if args.action=='worker':worker(read(args.config),args.tag)
    else:run(args.cohort,args.index,args.out,args.packed_plan,args.mapping,args.orig_contract,args.workers)
