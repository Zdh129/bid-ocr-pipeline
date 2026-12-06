"""Actual existing original-main/causal-coverage parents, selected after risk.

Every parent remains a full payable request. Original coverage is matched only
after recomputing actual source missing/bitmap/metas from the new packed main.
"""
import copy
from pathlib import Path
from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules.retry import _canonical_response
from experiments.v2_cost_round5.main_page_pack.materialize import split as split_main
from experiments.v2_cost_round5.cross_page_pack.moat_v2 import split_payload,verify_white_moats
from .run import ROOT,describe_request as original_describe

def describe_request(request,state):
    value={**request}
    value.setdefault("canonical_image_path",value["image_path"]);value.setdefault("canonical_sha256",value["input_sha256"]);value.setdefault("scale_to_canonical",{"x":1,"y":1})
    return original_describe(value,state)

MAIN=ROOT/'test_run/v2_cost_round5/main_page_pack/grid9'
COVERAGE=MAIN/'causal_coverage_pack'
PACK_PROTOCOL={
 'name':'risk_gated_existing_original_main_causal_coverage_parents:2.0',
 'main':'Every selected source first attempts its existing full R5 main parent. PNG preserves source pixels; declared JPEG95 parents explicitly change pixels, verified source-RGB mapping and real submitted JPEG parent identity, never claimed a single original request. Global-direction/whole-word rejection pays probe then real single fallback',
 'coverage':'Fresh source CV missing/metas/scale/canonical pixel equality under actual newly selected main; exact matching R5 causal coverage alias only, actual complete parent payable',
 'quality_guard':'Geometry ownership only in this independent provider-isolation experiment; no quality admission before full replay/strict score/source review',
 'old_original_single_coverage_receipts':'Never used; unmatched new source crop must be prepared and quoted, not borrowed',
 'new_API_calls':0,'original_API_identity_fabricated':False,
}


def mixed_view(original,staged,decisions,base,supp,sources,mode,state,work,phase_a_files):
    import cv2
    import numpy as np
    import opt2_scheme_a_call as A
    from baidu_ocr.blind20_local import load_bgr,text_segments
    if mode!='main_plus_coverage':raise ValueError('This isolation protocol includes actual causal coverage')
    originals=E.read_json(Path(original['orig_scheme_a'])/'call_summary.json');old_pages={int(p['page']):p for p in originals['pages']}
    derived=E.read_json(Path(staged['orig_scheme_a'])/'call_summary.json');out=work/'mixed_original_consumer';(out/'raw').mkdir(parents=True,exist_ok=True)
    (out/'renders').symlink_to((Path(original['orig_scheme_a'])/'renders').resolve(),target_is_directory=True)
    main_requests={r['request_id']:r for r in G.load_request_plan(MAIN/'request_plan.json')};groups=E.read_json(MAIN/'tile_mapping.json')['groups']
    main_groups={t['original_request_id']:g for g in groups for t in g['tiles']}
    cov_requests={r['request_id']:r for r in G.load_request_plan(COVERAGE/'request_plan.json')};placements=E.read_json(COVERAGE/'mapping.json')['placements']
    # Tags are globally unique across the three configured cohorts.
    cov_aliases=[(p,a) for p in placements for a in p['source']['aliases'] if a['request'].get('segment',a['request'].get('file_id'))==original['tag'] and a['source'].get('scheme_a')=='orig_scheme_a']
    chosen={q:next(r for r in base if r.get('file_id',r.get('segment'))==original['tag'] and r['kind']=='scheme_a_main' and '_orig_scheme_a_' in r['request_id'] and int(r['page'])==int(q)) for q,d in decisions.items() if d['selected']}
    decision_file=work/'risk_decisions_before_original.json';E.write_json(decision_file,{'protocol':PACK_PROTOCOL,'decisions':decisions,'recovery_mode':mode,
        'planned_original_logical_sources':[{'request_id':r['request_id'],'source_key':G.identity(r)[0],'attempt_parent':main_groups.get(r['request_id'],{}).get('request_id')} for r in chosen.values()],
        'phase_A_inputs':{str(p):E.sha(p) for p in phase_a_files},'page_map':original['page_map']})
    decision_sha=E.sha(decision_file);cache=LedgerReceiptCache(state);used=[];reads=[];main_cache={};cov_cache={};pages=[];independent=set();selector_audits=[]
    def fetch(request,decision=decision_file):
        sha=E.sha(decision)
        if E.sha(decision_file)!=decision_sha:raise ValueError('Risk decision changed')
        payload=cache.get_request(request,verify_input=True)
        if E.sha(decision)!=sha:raise ValueError('Causal selector changed during receipt access')
        used.append(request['request_id']);reads.append({'request_id':request['request_id'],'request_key_sha256':G.identity(request)[0],'decision_path':str(decision),'decision_sha256':sha,'risk_decision_sha256':decision_sha})
        return payload
    for derived_pg in derived['pages']:
        page=int(derived_pg['page']);q=str(page)
        if q not in chosen:
            pg=copy.deepcopy(derived_pg);pg['observation_policy']='derived_P2_consumer_view_not_original_API'
            for name in [f'p{page:02d}_main_accurate.json',f'p{page:02d}_retry_mapped.json']:
                path=Path(staged['orig_scheme_a'])/'raw'/name
                if path.exists():(out/'raw'/name).write_bytes(path.read_bytes())
            pages.append(pg);continue
        logical=chosen[q];group=main_groups.get(logical['request_id']);pg=copy.deepcopy(old_pages[page]);main=None;actual=logical;problem=None;tile=None
        if group:
            parent=main_requests[group['request_id']];actual=parent
            if parent['request_id'] not in main_cache:
                payload=fetch(parent);values,problem=split_main(payload,group);main_cache[parent['request_id']]=(payload,values,problem)
            payload,values,problem=main_cache[parent['request_id']]
            if values is not None:
                tile=next(t for t in group['tiles'] if t['original_request_id']==logical['request_id'])
                if G.identity(tile['original_request'])[0]!=G.identity(logical)[0]:raise ValueError('R5 tile is not the selected original source identity')
                from PIL import Image
                with Image.open(parent['image_path']) as canvas_image,Image.open(logical['image_path']) as source_image:
                    import hashlib
                    source_rgb=source_image.convert('RGB').tobytes()
                    if hashlib.sha256(source_rgb).hexdigest()!=tile['source_decoded_RGB_sha256']:raise ValueError('R5 declared source RGB changed')
                    if parent.get('encoding')=='PNG_lossless':
                        if canvas_image.crop(tile['box_px']).convert('RGB').tobytes()!=source_rgb:raise ValueError('Lossless packed main tile changed')
                    elif parent.get('encoding')!='JPEG95_reencoding_changes_pixels':raise ValueError('Unsupported declared encoding')
                main=_canonical_response({**copy.deepcopy(payload),'words_result':values[logical['request_id']],'words_result_num':len(values[logical['request_id']])},logical)
        if main is None:
            fallback=work/'decisions'/f'p{page:02d}_main_fallback.json';E.write_json(fallback,{'selected_source':logical['request_id'],'packed_parent':group['request_id'] if group else None,'geometry_problem':problem,'source_only_single_retained':not bool(group),'risk_decision_sha256':decision_sha})
            main=_canonical_response(fetch(logical,fallback),logical);actual=logical
        main_record=describe_request(actual,state);main_record.update(logical_source_request_id=logical['request_id'],logical_source_input={'path':logical['image_path'],'sha256':logical['input_sha256']},
            derived_from_packed_parent=actual['request_id']!=logical['request_id'],declared_parent_encoding=actual.get('encoding','original_single_input'),source_pixels_equal_API_tile=actual.get('encoding')=='PNG_lossless' if actual['request_id']!=logical['request_id'] else True,source_to_parent_box_px=tile['box_px'] if tile and actual['request_id']!=logical['request_id'] else None)
        record={'policy':'actual_packed_or_single_original_API_after_risk_gate','main':main_record,'coverage':None,
            'risk_decision':{'path':str(decision_file),'sha256':decision_sha,'local_page':q,'predicate':decisions[q]},
            'source_image_ref':{'path':pg['image_ref'],'sha256':E.sha(pg['image_ref'])},'canonical_frame':'actual original source canonical pixels after parent tile translation and logical scale_to_canonical'}
        image=load_bgr(pg['image_ref']);segments,mask=text_segments(image,seal_boxes=pg['route']['seal_boxes']);need=[s for s in segments if not s['in_seal']]
        before=A.coverage(need,mask,main.get('words_result') or [],image.shape);missing=[s for s in before if not s['covered']];mapped=[]
        if missing:
            canvas,metas,scale=A.build_composite(image,[s['bbox'] for s in missing])
            if canvas.shape[0]>8000:
                factor=8000/canvas.shape[0];canvas=cv2.resize(canvas,None,fx=factor,fy=factor)
                for m in metas:m['dst']=[v*factor for v in m['dst']]
                scale*=factor
            matches=[]
            for placement,alias in cov_aliases:
                r=alias['request'];src=alias['source']
                if int(r['page'])!=page or metas!=src['metas'] or scale!=src['scale'] or missing!=src['missing']:continue
                bitmap=cv2.imread(r['canonical_image_path'])
                if bitmap is not None and np.array_equal(canvas,bitmap):matches.append((placement,alias))
            if len(matches)!=1:
                path=work/'pending_new_crops'/f'{original["tag"]}_p{page:02d}.png';path.parent.mkdir(parents=True,exist_ok=True);cv2.imwrite(str(path),canvas)
                E.write_json(path.with_suffix('.json'),{'status':'new_causal_crop_missing_receipt','page':page,'source_image':pg['image_ref'],'canonical_path':str(path),'canonical_sha256':E.sha(path),'metas':metas,'scale':scale,'missing':missing,'matching_alias_count':len(matches),'new_API_calls':0})
                raise ValueError('New causal original coverage requires actual prepared request, do not borrow old ROI: '+str(path))
            placement,alias=matches[0];logical_cov=alias['request'];parent=cov_requests[placement['packed_request_id']]
            selector=work/'decisions'/f'p{page:02d}_actual_coverage_selector.json';E.write_json(selector,{'risk_decision_sha256':decision_sha,'actual_main':main_record,
                'missing':missing,'metas':metas,'scale':scale,'whole_canonical_pixels_equal':True,'logical_matched_request_id':logical_cov['request_id'],'actual_parent_request_id':parent['request_id']})
            if parent['request_id'] not in cov_cache:
                ps=[p for p in placements if p['packed_request_id']==parent['request_id']];verify_white_moats(parent,ps)
                cov_cache[parent['request_id']]=split_payload(fetch(parent,selector),ps,detect_direction=parent['params'].get('detect_direction','false'))
            canonical=_canonical_response(cov_cache[parent['request_id']][placement['source_key']],logical_cov)
            mapped=A.map_back(canonical.get('words_result') or [],metas,scale);E.write_json(out/'raw'/f'p{page:02d}_retry_mapped.json',mapped)
            record['coverage']={**describe_request(parent,state),'logical_source_request_id':logical_cov['request_id'],
                'logical_source_input':{'path':logical_cov['image_path'],'sha256':logical_cov['input_sha256']},'source_to_parent_box_px':placement['mosaic_box'],
                'source_selector':{'path':str(selector),'sha256':E.sha(selector)},'derived_from_packed_parent':True}
            selector_audits.append({'page':page,'selected_actual_logical_coverage':logical_cov['request_id'],'actual_parent':parent['request_id'],'fresh_missing_metas_scale_and_canvas_equal':True})
        after=A.coverage(need,mask,(main.get('words_result') or [])+mapped,image.shape)
        pg.update(main_ok=True,n_words_main=len(main.get('words_result') or []),observation_policy='actual_packed_or_single_original_API_after_risk_gate',actual_recovery=record)
        pg['route']['api']=logical['endpoint'];pg['coverage']={'expected_line_boxes':len(need),'covered_first_pass':sum(x['covered'] for x in before),'missing_first_pass':len(missing),
            'retry':{'retry_api':'accurate','n_retry_words':len(mapped),'n_missing_after':sum(not x['covered'] for x in after)} if missing else None,
            'still_missing':[x for x in after if not x['covered']],'seal_region_boxes_excluded':sum(x['in_seal'] for x in segments)}
        keys={G.identity(actual)[0]}
        if record['coverage']:keys.add(record['coverage']['request_key_sha256'])
        shared=derived_pg['shared_observation'];p2keys={shared['actual_main_request_key_sha256']}
        if shared.get('actual_coverage_identity'):p2keys.add(shared['actual_coverage_identity']['request_key_sha256'])
        record.update(actual_P2_request_keys=sorted(p2keys),actual_original_request_keys=sorted(keys),independent_from_actual_P2=bool(keys-p2keys))
        if keys-p2keys:independent.add(q)
        main['_actual_original_recovery']=record;main['_observation_policy']=pg['observation_policy'];E.write_json(out/'raw'/f"p{page:02d}_main_{logical['endpoint']}.json",main);pages.append(pg)
    E.write_json(out/'call_summary.json',{'pages':pages,'observation_policy':'mixed_page_specific_actual_or_derived','protocol':PACK_PROTOCOL})
    E.write_json(work/'original_receipt_access_audit.json',reads);E.write_json(work/'actual_original_coverage_reselection.json',selector_audits)
    return {**staged,'orig_scheme_a':str(out)},sorted(set(used)),decision_sha,independent
