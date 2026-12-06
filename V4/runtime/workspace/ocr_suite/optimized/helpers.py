from __future__ import annotations
import copy,math,shutil
from pathlib import Path
from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.core.u_tasks import validate_subset_tasks
from ocr_suite.rules import noop_reread as N
read=E.read_json
write=E.write_json
digest=E.sha

def choose_existing_U(sg, gate, originals, prepared, state_dir, output):
    """Choose one existing task per original partition; never borrow new bytes."""
    original = [r for r in originals if r["endpoint"] == "docparser_unlimited" and r.get("file_id", r.get("segment")) == sg["tag"]]
    prepared = [r for r in prepared if r["endpoint"] == "docparser_unlimited" and r.get("file_id", r.get("segment")) == sg["tag"]]
    need = set(gate["U_candidate_page_ids"])
    chosen = []
    for task in original:
        local_need = need & set(task["page_map"].values())
        if not local_need: continue
        options = [r for r in prepared if r.get("original_task_id", r["request_id"]) == task["request_id"] and local_need <= set(r["page_map"].values())]
        options.append(task)
        options.sort(key=lambda r: (G.price_fen(r), r["input_sha256"]))
        chosen.append(options[0])
    paid_ids = {pid for task in chosen for pid in task["page_map"].values()}
    if not need <= paid_ids:
        raise ValueError("Existing original U tasks do not cover new cheap-A gate")
    # Existing validator checks selected bytes, encoded image streams, physical
    # geometry, page mappings and a render. Context pages are explicitly paid,
    # not claimed to be gate candidates.
    validation_view = {**gate, "U_candidate_page_ids": sorted(paid_ids), "purpose": "physical_equivalence_for_whole_selected_tasks_including_paid_context"}
    _, physical = validate_subset_tasks(sg, validation_view, originals, chosen)
    cache = LedgerReceiptCache(state_dir)
    for request in chosen:
        cache.get_request(request, verify_input=True)
    G.assemble_selected_u(sg, chosen, state_dir, output)
    return chosen, {"candidate_pages": sorted(need), "paid_pages": sorted(paid_ids), "paid_non_candidate_context_pages": sorted(paid_ids-need),
                    "task_ids": [r["request_id"] for r in chosen], "billable_page_units": sum(r["page_count"] for r in chosen),
                    "cold_U_fen": sum(G.price_fen(r) for r in chosen), "physical_input_equivalence": physical,
                    "missing_new_U_API_calls": 0, "all_selected_existing_receipts_verified": True}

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

def checked_lines(source,destination,source_pdf):
    rows=[]
    for path in (source/'lines_cache').glob('*.json'):
        value=read(path)
        if set(value)!={'W_pt','H_pt','h','v'}:raise ValueError('Geometry cache has extra fields')
        if any(type(value[k]) not in (int,float) for k in ['W_pt','H_pt']):raise ValueError('Non-geometric cache dimensions')
        if any(len(v)!=3 or any(type(x) not in (int,float) for x in v) for k in ['h','v'] for v in value[k]):raise ValueError('Geometry cache has nonnumeric line triples')
        target=destination/'lines_cache'/path.name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,target)
        rows.append({'path':str(path),'sha256':digest(path)})
    source_code=E.SOURCE_ROOT/'V2/路线代码/rules/baseline_c/lines.py'
    write(destination/'CV_CACHE_AUDIT.json',{'only_source_PDF_OpenCV_line_geometry':True,'schema':['W_pt','H_pt','h','v'],'cached_line_files':rows,'source_PDF_sha256':digest(source_pdf),'CV_module_sha256':digest(source_code),'OCR_text_or_char_sequences_copied':False})

