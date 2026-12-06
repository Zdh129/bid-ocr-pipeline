"""Fresh paid-P2 coverage/vertical packing first pass with honest fallback costs."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import copy
import importlib
import json
from pathlib import Path
import subprocess
import sys

from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.core.scheduler import source_audit
from ocr_suite.rules import retry
from ocr_suite.rules.quality import quality_guards
from experiments.v2_cost_round6.reread_pack_guard.guard import RereadGuard as PaidAnchorGuard
from experiments.v2_cost_round6.p2_shared_view import run as S
from experiments.v2_cost_round5.cross_page_pack import causal as C
from experiments.v2_cost_round4.selective_a.p2_replan import choose_existing_U

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'test_run/v2_cost_round6/qr_reread_pipeline'
STABLE=ROOT/'test_run/v2_cost_round4/integrated_1_1/runs'
COV=ROOT/'test_run/v2_cost_round6/p2_coverage_pack'
VINDEX=ROOT/'test_run/v2_cost_round5/cross_page_pack/derived_moat_v2/response_index.json'
PROTOCOL={'name':'R6_QR_source_exclusion_paid_R_guarded_firstpass:1.0','actual_anchors':'Paid B and actual P2main only, every key billed; no original A raw or second derived-P2 vote',
 'coverage':'Fresh source missing/metas/scale/canonical pixels; source-image conflict can choose individual before a pack probe; numeric/unknown conflicts choose whole paid individual after a real pack probe',
 'derived_original':'Internal P2 coordinate view for legacy late consumers, never independent OCR',
 'causality':'Recompute U tasks and physical paid context, then bounded R consumer gate; actual R main selector units/metas/pixels must equal retained original single-request inputs',
 'vertical':'Separate mode keeps actual single requests or maps existing actual3pack observations, with same paid-anchor guard and explicit individual fallback',
 'decision_timing':'Whole fallback decision JSON and SHA sealed before single-request target receipt read; attempted packed identities remain in schedule',
 'R':'Actual R5 two R pack observations; current selectors/pixels verified; paid B/P2 literal/operator/model/geometry/image guard; fallback after frozen decision',
 'source_constraints':'Optional separately frozen contextmanager/post-hook; unhooked firstpass reports existing quality differences honestly',
 'vertical_winner_protocol':__import__('experiments.v2_cost_round6.guarded_pipeline.vertical_winner',fromlist=['PROTOCOL']).PROTOCOL,'reread_guard_protocol':__import__('experiments.v2_cost_round6.reread_pack_guard.guard',fromlist=['PROTOCOL']).PROTOCOL,'source_QR_exclusion_protocol':__import__('experiments.v2_cost_round6.qr_reread_pipeline.vertical',fromlist=['PROTOCOL']).PROTOCOL,'new_API_calls':0,'quality_admission':False,'selection_uses_old_predictions_or_references':False}


def static_image_decision(guard,request,source):
    page=int(request['page']);pg=guard.frames[page];sx,sy=pg['width_pdf']/pg['width_px'],pg['height_pdf']/pg['height_px']
    if request['kind'] in ('coverage_retry','reread'):rois=[[m['src'][0]*sx,m['src'][1]*sy,m['src'][2]*sx,m['src'][3]*sy] for m in source['metas']]
    elif request['kind']=='vertical':rois=[[v*72/200 for v in source['unit']['box_px']]]
    else:rois=[]
    from experiments.v2_cost_round6.paid_anchor_guard.guard import overlap_area
    hits=[]
    for image in guard.images.get(page,[]):
        bbox=image.get('bbox')
        if not bbox or image.get('bbox_unit','pt')!='pt':hits.append({'reason':'unknown_image_geometry','block_id':image.get('id')});continue
        for index,roi in enumerate(rois):
            area=overlap_area(roi,bbox)
            if area>0:hits.append({'block_id':image.get('id'),'ROI_index':index,'overlap_area_pt2':area,'image_page_area_fraction':(bbox[2]-bbox[0])*(bbox[3]-bbox[1])/(pg['width_pdf']*pg['height_pdf'])})
    return {'protocol':'R6_static_source_image_preprobe_guard:1.0','request_id':request['request_id'],'fallback_whole_same_input_request':bool(hits),
            'image_intersections':hits,'candidate_payload_opened':False,'old_single_target_opened':False,'new_API_calls':0}


def response_reader(config,segment,sources,cache,guard,work):
    cov=E.read_json(config['coverage_index'])['responses'];vertical=E.read_json(config['vertical_index'])['responses'] if config['vertical_mode']=='pack' else {}
    trace=[];used=[]
    physical={r['request_id']:r for path in (config['coverage_plan'],config['vertical_plan']) for r in G.load_request_plan(path)}
    def single(request,path,decision):
        E.write_json(path,decision);sha=E.sha(path)
        payload=cache.get_request(request,verify_input=True)
        if E.sha(path)!=sha:raise ValueError('Frozen guard decision changed during target fetch')
        used.append(request['request_id'])
        canonical=retry._canonical_response(payload,request)
        canonical['_guarded_response_provenance']={'actual_request_id':request['request_id'],'request_key_sha256':G.identity(request)[0],
            'source_role':'actual_single_same_input_API','decision_sha256':sha}
        return canonical,sha
    def get(request):
        rid=request['request_id'];kind=request['kind'];alias=config['cohort']+'/'+rid;src=sources[rid]
        mode=config['coverage_mode'] if kind=='coverage_retry' else config['vertical_mode'] if kind=='vertical' else 'pack' if kind=='reread' else 'single'
        if mode=='single':
            decision={'protocol':'declared_genuine_single_request','request_id':rid,'fallback_whole_same_input_request':True,'packed_probe':False,'kind':kind}
            result,sha=single(request,work/'decisions'/f'{rid}_single.json',decision)
            trace.append({'request_id':rid,'source':'genuine_single_request','attempted_request_ids':[rid],'decision_sha256':sha});return result
        entries=cov if kind=='coverage_retry' else vertical;entry=entries.get(alias)
        if config['guard_mode']=='numeric_image':
            initial=static_image_decision(guard,request,src)
            if initial['fallback_whole_same_input_request']:
                result,sha=single(request,work/'decisions'/f'{rid}_image_before_probe.json',initial)
                trace.append({'request_id':rid,'source':'source_image_whole_single_before_packed_probe','attempted_request_ids':[rid],'decision_sha256':sha});return result
        if not entry:
            # If the new geometry cannot be assigned, its whole pack is still
            # a paid failed probe before the original individual can be used.
            plan=E.read_json(config['coverage_mapping'] if kind=='coverage_retry' else config['vertical_mapping'])
            parent=[p['packed_request_id'] for p in plan['placements'] if any(a['cohort']==config['cohort'] and a['request']['request_id']==rid for a in p['source']['aliases'])]
            if not parent:raise ValueError('Source request has no packed mapping or actual derived observation')
            used.extend(parent)
            result,sha=single(request,work/'decisions'/f'{rid}_geometry_fallback.json',{'request_id':rid,'reason':'new_geometry_unassignable','attempted_packed_request_ids':parent,'fallback_whole_same_input_request':True})
            trace.append({'request_id':rid,'source':'packed_geometry_then_genuine_single','attempted_request_ids':parent+[rid],'decision_sha256':sha});return result
        path=Path(entry['canonical_response'])
        if E.sha(path)!=config['derived_hashes'][str(path)]:raise ValueError('New derived canonical changed')
        candidate=E.read_json(path);parent=entry['packed_request_id'];used.append(parent)
        if config['guard_mode']=='numeric_image':decision=guard.decide(request,src,candidate,work/'decisions'/f'{rid}_numeric_after_probe.json')
        else:
            decision={'request_id':rid,'protocol':'explicit_unguarded_pack_isolation','fallback_whole_same_input_request':False}
            E.write_json(work/'decisions'/f'{rid}_numeric_after_probe.json',decision)
        dpath=work/'decisions'/f'{rid}_numeric_after_probe.json';sha=E.sha(dpath)
        if decision['fallback_whole_same_input_request']:
            candidate,sha=single(request,dpath,decision);actual=parent+' then '+rid;attempted=[parent,rid]
        else:
            actual=parent;attempted=[parent]
            candidate['_guarded_response_provenance']={'actual_request_id':parent,'request_key_sha256':G.identity(physical[parent])[0],
                'source_role':'actual_packed_API_derived_P2_crop','logical_crop_request_id':rid,'decision_sha256':sha}
        trace.append({'request_id':rid,'source':'actual_packed_or_guarded_single','actual_source':actual,'attempted_request_ids':attempted,'decision_sha256':sha})
        return candidate
    return get,used,trace


def p2_view(segment,base,supp,sources,cache,get,work):
    import cv2
    import numpy as np
    import opt2_scheme_a_call as A
    from baidu_ocr.blind20_local import load_bgr,text_segments
    old=Path(segment['p2_scheme_a']);folder=work/'actual_p2';(folder/'raw').mkdir(parents=True,exist_ok=True)
    (folder/'renders').symlink_to((old/'renders').resolve(),target_is_directory=True)
    summary=E.read_json(old/'call_summary.json');observations={};main_ids=[];audits=[]
    for pg in summary['pages']:
        q=int(pg['page']);main=next(r for r in base if r.get('file_id',r.get('segment'))==segment['tag'] and r['kind']=='scheme_a_main' and '_p2_scheme_a_' in r['request_id'] and int(r['page'])==q)
        payload=retry._canonical_response(cache.get_request(main,verify_input=True),main);mainpath=folder/'raw'/f'p{q:02d}_main_accurate.json'
        payload['_actual_P2_source']={'request_id':main['request_id'],'request_key_sha256':G.identity(main)[0],'role':'single_actual_P2_main_observation'}
        E.write_json(mainpath,payload);main_ids.append(main['request_id']);pg['route']['api']='accurate'
        pg.update(main_ok=True,n_words_main=len(payload.get('words_result') or []))
        image=load_bgr(pg['image_ref']);segments,mask=text_segments(image,seal_boxes=pg['route']['seal_boxes']);need=[s for s in segments if not s['in_seal']]
        before=A.coverage(need,mask,payload.get('words_result') or [],image.shape);missing=[s for s in before if not s['covered']]
        matches=[r for r in supp if r.get('segment')==segment['tag'] and r['kind']=='coverage_retry' and int(r['page'])==q and sources[r['request_id']]['scheme_a']=='p2_scheme_a']
        if len(matches)>1 or bool(matches)!=bool(missing):raise ValueError('Actual P2 main selector no longer matches source crop presence')
        mapped=[];retry_path=None;identity=None
        if matches:
            request=matches[0];src=sources[request['request_id']];canvas,metas,scale=A.build_composite(image,[m['bbox'] for m in missing])
            if canvas.shape[0]>8000:
                factor=8000/canvas.shape[0];canvas=cv2.resize(canvas,None,fx=factor,fy=factor)
                for meta in metas:meta['dst']=[v*factor for v in meta['dst']]
                scale*=factor
            old_canvas=cv2.imread(request['canonical_image_path'])
            if old_canvas is None or not np.array_equal(canvas,old_canvas) or metas!=src['metas'] or scale!=src['scale'] or missing!=src['missing']:
                raise ValueError('P2 crop pixels/metas/scale differ; reprepare instead of borrowing')
            canonical=get(request);mapped=A.map_back(canonical.get('words_result') or [],metas,scale)
            retry_path=folder/'raw'/f'p{q:02d}_retry_mapped.json';E.write_json(retry_path,mapped)
            actual=canonical['_guarded_response_provenance']
            identity={'request_id':actual['actual_request_id'],'request_key_sha256':actual['request_key_sha256'],
                      'logical_P2_source_crop_id':request['request_id'],'role':actual['source_role'],
                      'decision_sha256':actual['decision_sha256'],'not_an_independent_original_view':True}
            audits.append({'request_id':request['request_id'],'source_selector_and_canonical_pixels_equal':True,'metas_scale_missing_equal':True})
        after=A.coverage(need,mask,(payload.get('words_result') or [])+mapped,image.shape)
        pg['coverage']={'expected_line_boxes':len(need),'covered_first_pass':sum(s['covered'] for s in before),'missing_first_pass':len(missing),
                        'retry':{'n_retry_words':len(mapped),'n_missing_after':sum(not s['covered'] for s in after)} if matches else None,
                        'still_missing':[s for s in after if not s['covered']],'seal_region_boxes_excluded':sum(s['in_seal'] for s in segments)}
        observations[q]={'main_request':main,'main_file':mainpath,'retry_file':retry_path,'coverage_identity':identity}
    E.write_json(folder/'call_summary.json',summary)
    return {**segment,'p2_scheme_a':str(folder)},observations,main_ids,audits


def worker(config,tag):
    E.install_offline_guard();selected=E.prepare_modules(config['source_root'])
    original=next(s for s in E.contract(config['contract'])['segments'] if s['tag']==tag)
    work=Path(config['out'])/'intermediate'/tag;work.mkdir(parents=True,exist_ok=True)
    base=G.load_request_plan(config['request_plan']);supp=G.load_request_plan(config['supplemental_plan']);prepared=G.load_request_plan(config['u_plan'])
    api=E.read_json(config['supplemental_plan']);srcpath=Path(api['source_plan'])
    if not srcpath.is_absolute():srcpath=(Path(config['supplemental_plan']).parent/srcpath).resolve()
    if E.sha(srcpath)!=api['source_plan_sha256']:raise ValueError('Source crop plan changed')
    sources={r['request_id']:r for r in E.read_json(srcpath)['requests']};cache=LedgerReceiptCache(config['state_dir'])
    mains=[r for r in base if r.get('file_id',r.get('segment'))==tag and r['kind']=='scheme_a_main' and '_p2_scheme_a_' in r['request_id']]
    B=[r for r in base if r.get('file_id',r.get('segment'))==tag and r['endpoint']=='docparser_standard']
    with S.deny_original_raw(config['all_original_raw_prefixes']) as denied:
        guard=PaidAnchorGuard(original,p2_main_requests=mains,B_requests=B,state_dir=config['state_dir'])
        get,used,trace=response_reader(config,original,sources,cache,guard,work)
        staged,observations,main_ids,coverage_audit=p2_view(original,base,supp,sources,cache,get,work)
        staged=S.shared_original_view(staged,observations,work)
        gate,_=G.plan_segment(staged,selected,base,work/'U_gate');u_path=work/'selected_U.json'
        tasks,u_report=choose_existing_U(staged,gate,base,prepared,config['state_dir'],u_path);staged={**staged,'p2_u_raw':str(u_path)}
        staged,reread_gate,reread_ids,reread_audit=C.materialize_reread(staged,selected,supp,sources,get,work)
        from experiments.v2_cost_round6.qr_reread_pipeline.vertical import materialize_vertical
        staged,vertical_ids=materialize_vertical(staged,supp,sources,get,cache,used,trace,work)
        if E.validate_segment(staged):raise ValueError(str(E.validate_segment(staged)))
        paid={pid for task in tasks for pid in task['page_map'].values()};local={int(q) for q,pid in original['page_map'].items() if pid in paid}
        with G.scheduled_fill(gate,local):c,log=E.make_scheme_e(staged,selected,work)
        from experiments.v2_cost_round5.cross_page_pack.joint import checked_lines
        checked_lines(Path(config['geometry_cache_root'])/tag/'lines',work/'lines',original['pdf'])
        hooks=importlib.import_module(config['hook_module']) if config.get('hook_module') else None
        context=hooks.header_guard(staged,work) if hooks and hasattr(hooks,'header_guard') else nullcontext()
        with quality_guards(work/'quality',certificate=True,table=True,page_map=original['page_map']),S.one_P2_alternative() as alternatives,context:
            pred,log=E.run_v2(c,staged,selected,work)
            if hooks and hasattr(hooks,'identifier_boundaries'):pred,hook_report=hooks.identifier_boundaries(pred,staged,work)
        pages={pid:{**pred[q],'text':'\n'.join(s.get('text') or '' for s in pred[q]['sections'])} for q,pid in original['page_map'].items()}
    ids=[r['request_id'] for r in B]+main_ids+[r['request_id'] for r in tasks]+used
    required_keys=set(guard.paid_keys);known={r['request_id']:r for r in base+supp+prepared+G.load_request_plan(config['coverage_plan'])+G.load_request_plan(config['vertical_plan'])}
    if not required_keys<={G.identity(known[rid])[0] for rid in ids}:raise ValueError('A paid anchor was read but omitted from cold schedule')
    report={'tag':tag,'request_ids':sorted(set(ids)),'actual_P2_main_ids':main_ids,'derived_observations':trace,
            'coverage_selector_recomputed':coverage_audit,'selected_U':u_report,'reread_gate':reread_gate,'reread_ids':reread_ids,'reread_input_reselection':reread_audit,
            'vertical_ids':vertical_ids,'paid_anchor_provenance':guard.provenance,'original_raw_payload_reads':0,'original_raw_denials':denied,
            'source_original_view':'derived_P2_consumer_not_independent_observation','consistency_alternative_audit':alternatives,'new_API_calls':0}
    E.write_json(work/'prediction.json',{'pages':pages});E.write_json(work/'execution_segment.json',staged);E.write_json(work/'report.json',report)


def run(cohort,variant,vertical_mode='pack',coverage_mode='pack',guard_mode='numeric_image',hook_module=None,workers=2):
    stable=STABLE/cohort;config=E.read_json(stable/'worker_config.json');out=OUT/variant/cohort
    if (out/'report.json').exists():raise ValueError('Use a fresh guarded variant label')
    out.mkdir(parents=True,exist_ok=True)
    forbidden=[]
    for co in ('original','external','holdout'):
        cfg=E.read_json(STABLE/co/'worker_config.json');forbidden += [str(Path(s['orig_scheme_a'])/'raw') for s in E.contract(cfg['contract'])['segments']]
    config.update(cohort=cohort,out=str(out),all_original_raw_prefixes=forbidden,geometry_cache_root=str(stable/'intermediate'),
                  coverage_mode=coverage_mode,vertical_mode=vertical_mode,guard_mode=guard_mode,hook_module=hook_module,
                  coverage_plan=str(COV/'request_plan.json'),coverage_mapping=str(COV/'mapping.json'),coverage_index=str(COV/'actual_derived/response_index.json'),
                  vertical_plan=str(ROOT/'test_run/v2_cost_round5/cross_page_pack/request_plan.json'),vertical_mapping=str(ROOT/'test_run/v2_cost_round5/cross_page_pack/mapping.json'),vertical_index=str(VINDEX))
    hashes={}
    for path in (config['coverage_index'],config['vertical_index']):
        for row in E.read_json(path)['responses'].values():hashes[row['canonical_response']]=E.sha(row['canonical_response'])
    config['derived_hashes']=hashes;E.write_json(out/'config.json',config)
    E.write_json(out/'protocol_before_predictions.json',{**PROTOCOL,'coverage_mode':coverage_mode,'vertical_mode':vertical_mode,
        'guard_mode':guard_mode,'hook_module':hook_module,'strict_guard_version':'actual_paid_B_P2_R_literal_and_V_winner_ink_v1' if guard_mode=='numeric_image' else 'explicit_geometry_ownership_only_isolation',
        'actual_coverage_identity':'chosen physical pack or same-input single key, not logical source crop key'})
    files=list(Path(__file__).parent.glob('*.py'))+list((ROOT/'experiments/v2_cost_round6/reread_pack_guard').glob('*.py'))+[ROOT/'experiments/v2_cost_round6/export_adapter/qr_source_gate/plan.py']+list((ROOT/'experiments/v2_cost_round6/guarded_pipeline').glob('*.py'))+list((ROOT/'experiments/v2_cost_round6/paid_anchor_guard').glob('*.py'))+[Path(S.__file__),Path(C.__file__)]+list((ROOT/'ocr_suite').rglob('*.py'))
    if hook_module:files.append(Path(importlib.import_module(hook_module).__file__))
    freeze={str(path):E.sha(path) for path in files};freeze.update({config[k]:E.sha(config[k]) for k in ('contract','request_plan','supplemental_plan','u_plan','coverage_plan','coverage_mapping','coverage_index','vertical_plan','vertical_mapping','vertical_index')});freeze.update(hashes)
    from experiments.v2_cost_round6.qr_reread_pipeline.vertical import PLAN,INVERSE
    qrplan=E.read_json(PLAN)
    freeze.update({str(x):E.sha(x) for x in [PLAN,INVERSE,Path(qrplan['source_manifest']['path']),Path(qrplan['protocol']['path'])]})
    freeze.update({r['decision_file']['path']:r['decision_file']['sha256'] for r in qrplan['decisions']})
    source=source_audit(config['source_root']);E.write_json(out/'input_code_freeze.json',freeze)
    tags=[s['tag'] for s in E.contract(config['contract'])['segments']]
    def one(tag):
        with (out/(tag+'.log')).open('w') as log:
            p=subprocess.run([sys.executable,'-B','-m','experiments.v2_cost_round6.qr_reread_pipeline.run','worker','--config',str(out/'config.json'),'--tag',tag],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        if p.returncode:raise RuntimeError(str(out/(tag+'.log')))
        return E.read_json(out/'intermediate'/tag/'report.json')
    with ThreadPoolExecutor(max_workers=workers) as pool:reports=list(pool.map(one,tags))
    if any(E.sha(path)!=sha for path,sha in freeze.items()) or source_audit(config['source_root'])!=source:raise ValueError('Code, source, request, or derived observation changed')
    pages={};segments=[]
    for tag in tags:
        pages.update(E.read_json(out/'intermediate'/tag/'prediction.json')['pages']);segments.append(E.read_json(out/'intermediate'/tag/'execution_segment.json'))
    E.write_json(out/'prediction.json',{'version':'R6_guarded_actual_paid_P2_packed_firstpass','pages':pages,'reference_read':False,'network_calls':0})
    contract=E.read_json(config['contract']);contract['segments']=segments;E.write_json(out/'execution_contract.json',contract)
    ids=sorted({rid for row in reports for rid in row['request_ids']});E.write_json(out/'request_schedule.json',{'request_ids':ids,'only_physical_paid_inputs_and_explicit_fallbacks':True})
    requests={}
    for name in ('request_plan','supplemental_plan','u_plan','coverage_plan','vertical_plan'):
        requests.update({r['request_id']:r for r in G.load_request_plan(config[name])})
    unique={G.identity(requests[rid])[0]:requests[rid] for rid in ids}
    # No answer is opened until the route, decisions and output have been sealed.
    before=E.read_json(stable/'prediction.json')['pages'];single=E.read_json(ROOT/f'test_run/v2_cost_round6/p2_shared_view/single_receipt_final/{cohort}/prediction.json')['pages']
    report={'status':'completed_development_firstpass','cohort':cohort,'pages':len(pages),'variant':variant,'coverage_mode':coverage_mode,'vertical_mode':vertical_mode,'guard_mode':guard_mode,
            'changed_page_ids_vs_1_1':[p for p in pages if pages[p]!=before[p]],'changed_page_ids_vs_shared_single':[p for p in pages if pages[p]!=single[p]],
            'seal_changed_page_ids':[p for p in pages if pages[p].get('seal')!=before[p].get('seal')],
            'cold_API_CNY_cohort_closure':sum(G.price_fen(r) for r in unique.values())/100,'request_key_sha256s':sorted(unique),
            'U_paid_pages':sum(row['selected_U']['billable_page_units'] for row in reports),'new_API_calls':0,'original_A_raw_read':False,
            'quality_admitted':False,'global_cost_requires_union_shared_cross_cohort_packs':True}
    E.write_json(out/'report.json',report);print(json.dumps({k:v for k,v in report.items() if k!='request_key_sha256s'},ensure_ascii=False))
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['run','worker']);p.add_argument('--cohort',choices=['original','external','holdout']);p.add_argument('--variant',default='packed_guarded_v1')
    p.add_argument('--vertical-mode',choices=['single','pack'],default='pack');p.add_argument('--coverage-mode',choices=['single','pack'],default='pack');p.add_argument('--guard-mode',choices=['geometry_only','numeric_image'],default='numeric_image')
    p.add_argument('--hook-module');p.add_argument('--workers',type=int,default=2);p.add_argument('--config');p.add_argument('--tag');a=p.parse_args()
    if a.action=='worker':worker(E.read_json(a.config),a.tag)
    else:run(a.cohort,a.variant,a.vertical_mode,a.coverage_mode,a.guard_mode,a.hook_module,a.workers)
