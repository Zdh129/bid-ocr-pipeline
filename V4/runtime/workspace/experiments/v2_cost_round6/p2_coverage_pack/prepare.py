"""P2-only coverage packing from freshly reselected source regions, no API."""
from __future__ import annotations
import copy
from collections import defaultdict
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from ocr_suite.core import engine as E,u_gate as G
from experiments.v2_cost_round5.cross_page_pack import plan as P
from experiments.v2_cost_round5.consumer_pruning.scanner import forbid_target_paths

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'test_run/v2_cost_round6/p2_coverage_pack'
BASE=ROOT/'test_run/v2_cost_round4/integrated_1_1/runs'
PROTOCOL={'name':'R6_P2_only_coverage_lossless_pack_orientation_off:1.0',
          'source_filter':'Only retained accurate coverage_retry aliases whose request ID has _p2_scheme_a_ and actual source scheme_a=p2_scheme_a',
          'selection':'Recompute all167 actual paid P2 main coverage, missing, crop metas/scale and canonical pixels; never original main or old target coverage payload',
          'derived_original_aliases':'Excluded, even if input identity is shared; never second independent observation',
          'encoding':'lossless PNG, retain submitted source pixel mode and values, no resize or rotation',
          'moat_each_side_px':32,'max_edge_px':8192,'max_form_bytes_conservative':10000000,
          'new_request_params':'Source full params with detect_direction=false, declared independent policy, no retry claim',
          'mapping':'New mosaic -> original submitted tile -> source canonical crop -> original frozen map_back -> actual P2 page',
          'word_ownership':'Whole word/char/vertex must stay in one unique tile+its own32px white moat; unknown/spanning fails closed',
          'new_API_calls':0,'quality_verified':False,'R_policy':'Original32 single requests retained separately','V_policy':'Separate existing3 packed observations, not merged into coverage'}


def collect_and_reselect(out):
    import opt2_scheme_a_call as A
    from baidu_ocr.blind20_local import load_bgr,text_segments
    sources={};pinned={};scans=[];targets=[];cases=[]
    for cohort in ('original','external','holdout'):
        cfg_path=BASE/cohort/'worker_config.json';cfg=E.read_json(cfg_path)
        api_path=Path(cfg['supplemental_plan']);api=E.read_json(api_path);source_path=Path(api['source_plan'])
        if not source_path.is_absolute():source_path=(api_path.parent/source_path).resolve()
        if E.sha(source_path)!=api['source_plan_sha256']:raise ValueError('Frozen source crop plan changed')
        original={r['request_id']:r for r in E.read_json(source_path)['requests']}
        selected=set(E.read_json(BASE/cohort/'request_schedule.json')['request_ids'])
        reqs={r['request_id']:r for r in G.load_request_plan(api_path) if r['request_id'] in selected and r['kind']=='coverage_retry' and '_p2_scheme_a_' in r['request_id']}
        for path in (cfg_path,api_path,source_path,BASE/cohort/'request_schedule.json',Path(cfg['contract'])):
            pinned[str(path.resolve())]=E.sha(path)
        for sg in E.contract(cfg['contract'])['segments']:
            targets.extend((Path(sg['orig_scheme_a'])/'raw').glob('*.json'))
            for r in reqs.values():
                for field in ('canonical_raw_output','api_raw_output'):
                    if r.get(field):targets.append(Path(r[field]))
            cases.append((cohort,sg,reqs,original,api_path,source_path))
    with forbid_target_paths(targets) as read_audit:
        for cohort,sg,requests,original,api_path,source_path in cases:
            folder=Path(sg['p2_scheme_a']);summary_path=folder/'call_summary.json'
            summary=E.read_json(summary_path);pinned[str(summary_path)]=E.sha(summary_path)
            for pg in summary['pages']:
                q=int(pg['page']);main_path=folder/'raw'/f'p{q:02d}_main_accurate.json'
                pinned[str(main_path)]=E.sha(main_path);image_path=Path(pg['image_ref']);pinned[str(image_path)]=E.sha(image_path)
                image=load_bgr(image_path);segments,text_mask=text_segments(image,seal_boxes=pg['route']['seal_boxes'])
                words=E.read_json(main_path).get('words_result') or []
                coverage=A.coverage([s for s in segments if not s['in_seal']],text_mask,words,image.shape)
                missing=[s for s in coverage if not s['covered']]
                matches=[r for r in requests.values() if r.get('segment',r.get('file_id'))==sg['tag'] and int(r['page'])==q]
                if bool(missing)!=bool(matches) or len(matches)>1:raise ValueError('Actual paid P2 selector differs from prepared coverage presence')
                row={'cohort':cohort,'file_id':sg['tag'],'page':q,'page_id':sg['page_map'][str(q)],'missing_count':len(missing),'prepared_request_ids':[r['request_id'] for r in matches]}
                if missing:
                    req=matches[0];src=original[req['request_id']]
                    if src['scheme_a']!='p2_scheme_a':raise ValueError('Original logical view alias was not excluded')
                    canvas,metas,scale=A.build_composite(image,[s['bbox'] for s in missing])
                    if canvas.shape[0]>8000:
                        factor=8000/canvas.shape[0];canvas=cv2.resize(canvas,None,fx=factor,fy=factor)
                        for meta in metas:meta['dst']=[v*factor for v in meta['dst']]
                        scale*=factor
                    actual=cv2.imread(req['canonical_image_path'])
                    if actual is None or actual.shape!=canvas.shape or not np.array_equal(actual,canvas):
                        raise ValueError('Fresh P2 coverage pixels differ from frozen canonical crop')
                    if G.json_hash(metas)!=G.json_hash(src['metas']) or scale!=src['scale'] or missing!=src['missing']:
                        raise ValueError('Fresh P2 missing/metas/scale changed')
                    if E.sha(req['image_path'])!=req['input_sha256'] or E.sha(req['canonical_image_path'])!=req['canonical_sha256']:
                        raise ValueError('Old API compatibility raster changed')
                    oldkey,oldidentity=G.identity(req)
                    params={**req['params'],'detect_direction':'false'}
                    proposed={**req,'params':params};key,identity=G.identity(proposed)
                    alias={'cohort':cohort,'request':req,'source':src,'api_plan_path':str(api_path),'source_plan_path':str(source_path),
                           'role':'actual_paid_P2_coverage_selector_only','old_same_input_request_key':oldkey}
                    with Image.open(req['image_path']) as bitmap:size,mode=bitmap.size,bitmap.mode
                    if mode not in {'RGB','L'}:raise ValueError('No silent pixel-mode conversion')
                    value=sources.setdefault(key,{'source_key':key,'identity':identity,'old_single_request_identity':oldidentity,
                        'source_key_role':'tile pixel identity under proposed packing params, not a submitted single-request receipt',
                        'image_path':req['image_path'],'input_sha256':req['input_sha256'],'width':size[0],'height':size[1],'mode':mode,
                        'form_encoded_bytes':P.form_bytes(Path(req['image_path']).read_bytes(),params),'aliases':[],
                        'kind':'coverage_retry','variants':['none'],'packing_group':json.dumps({'endpoint':'accurate','params':params,'kind':'coverage_retry','mode':mode},sort_keys=True)})
                    value['aliases'].append(alias)
                    row.update(canonical_pixels_recomputed_equal=True,missing_and_metas_scale_recomputed_equal=True,
                               canonical_sha256=req['canonical_sha256'],submitted_input_sha256=req['input_sha256'])
                scans.append(row)
    E.write_json(out/'source_selector_verification.json',{'configured_pages':len(scans),'actual_selected_logical_P2_coverage':sum(bool(r['prepared_request_ids']) for r in scans),
                    'source_unique_tiles':len(sources),'original_raw_or_old_coverage_read_attempts':read_audit['target_read_attempts'],'scans':scans,'new_API_calls':0})
    return list(sources.values()),pinned


def build():
    if (OUT/'request_plan.json').exists():raise ValueError('P2-only plan already frozen')
    OUT.mkdir(parents=True,exist_ok=True);E.write_json(OUT/'protocol_before_receipts.json',PROTOCOL)
    E.install_offline_guard();E.prepare_modules(ROOT/'repo_fixed')
    sources,pinned=collect_and_reselect(OUT);groups=defaultdict(list)
    for source in sources:groups[source['packing_group']].append(source)
    requests=[];placements=[];stats=[]
    for group_number,(group,values) in enumerate(sorted(groups.items()),1):
        initial=P.pack(values);actual=[]
        for bin_ in initial:actual.extend(P.encode_split(bin_))
        for number,(bin_,image,raw,form_size) in enumerate(actual,1):
            rid=f'R6_P2C_g{group_number:02d}_{number:03d}';path=OUT/'images'/(rid+'.png');path.parent.mkdir(exist_ok=True);path.write_bytes(raw)
            with Image.open(path) as encoded:
                encoded.load()
                for p in bin_.placed:
                    source=p['source'];bbox=[p['x'],p['y'],p['x']+source['width'],p['y']+source['height']]
                    with Image.open(source['image_path']) as tile:
                        tile.load()
                        if encoded.crop(bbox).tobytes()!=tile.tobytes():raise ValueError('Lossless P2 pixels changed')
                    placements.append({'packed_request_id':rid,'source_key':source['source_key'],'mosaic_box':bbox,
                        'source_box':[0,0,source['width'],source['height']],
                        'source_to_mosaic':{'scale_x':1,'scale_y':1,'translate_x':p['x'],'translate_y':p['y'],'rotation':0},'source':source})
            params=bin_.placed[0]['source']['identity']['params']
            request={'request_id':rid,'kind':'P2_coverage_cross_page_pack','endpoint':'accurate','params':params,'segment':'R6_P2C','page':0,
                'image_path':str(path),'input_sha256':E.sha(path),'request_width':image.width,'request_height':image.height,
                'form_encoded_bytes':form_size,'form_byte_limit':P.MAX_FORM,'longest_edge_limit':P.MAX_EDGE,'source_kind':'coverage_retry',
                'packing_group':json.loads(group),'source_unique_requests':len(bin_.placed),'cost_fen':4,'fee_units':1,
                'canonical_image_path':str(path),'canonical_sha256':E.sha(path),'canonical_width':image.width,'canonical_height':image.height,
                'scale_to_canonical':{'x':1,'y':1},'api_raw_output':str(OUT/'api_raw'/(rid+'.json')),'canonical_raw_output':str(OUT/'canonical'/(rid+'.json'))}
            if max(image.size)>8192 or min(image.size)<15 or form_size>10000000:raise ValueError('Official image/form bound exceeded')
            requests.append(request);image.close()
        stats.append({'group':json.loads(group),'old_P2_unique_tiles':len(values),'new_packs':len(actual)})
    plan={'schema':1,'network_calls':0,'protocol_path':str(OUT/'protocol_before_receipts.json'),'protocol_sha256':E.sha(OUT/'protocol_before_receipts.json'),
          'source_files_pinned':pinned,'requests':requests}
    mapping={'schema':1,'protocol_sha256':plan['protocol_sha256'],'placements':placements}
    E.write_json(OUT/'request_plan.json',plan);E.write_json(OUT/'mapping.json',mapping)
    report={'status':'planned_only_no_API','old_P2_coverage_unique':len(sources),'old_P2_logical_aliases':sum(len(s['aliases']) for s in sources),
            'new_packs':len(requests),'all_collection_upper_CNY':len(requests)*.04,'old_P2_coverage_CNY':len(sources)*.04,
            'source_pixels_no_resize_verified':True,'all_P2_missing_metas_scale_and_canonical_pixels_reselected':True,
            'no_original_A_aliases_or_raw_payloads':True,'new_params_detect_direction':'false','max_form_bytes':max(r['form_encoded_bytes'] for r in requests),
            'groups':stats,'request_plan_sha256':E.sha(OUT/'request_plan.json'),'mapping_sha256':E.sha(OUT/'mapping.json'),
            'new_API_calls':0,'quality_verified':False,'causal_U_R_selection_and_guard_repricing_complete':False}
    E.write_json(OUT/'planning_report.json',report)
    print({key:value for key,value in report.items() if key!='groups'})


if __name__=='__main__':build()
