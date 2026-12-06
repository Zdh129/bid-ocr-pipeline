"""Source/actual-main geometry gate, sealed before any original coverage target."""
from pathlib import Path
from ocr_suite.core import engine as E
from .adaptive import norm

PROTOCOL={'name':'true_original_main_then_source_gap_coverage:1.0',
 'development_after_seen_main_only_failures':True,
 'phase_A':'Actual retained P2 single main with paid packed/guarded coverage, vertical and reread sources, followed by dynamically selected genuine same-input original main only',
 'coverage_condition_A':'Actual original main declares quarter-turn direction1/3 and >50% recognized characters belong to height>2.5*width word boxes, with actual source-CV missing regions remaining',
 'coverage_condition_B':'Actual retained B/P2-main observations jointly contain at least two distinct frozen V3 recognition MARKS, while actual original main lacks at least one of these marker classes and source-CV missing remains',
 'not_a_general_quality_proof':True,'eligibility':'Only original-main pages already selected from own B/P2/S6-to-derived-final content loss or the frozen tax physical consumer',
 'reference_or_old_final_or_coverage_target_for_gate':False,'page_or_file_or_answer_whitelist':False,
 'action':'Request whole true same-input original coverage only after source missing/metas/scale/canonical bitmap reselect; retain every observed character and independent provenance',
 'original_main_to_coverage_order':'Read actual original main, rerun all late consumers, freeze source-gap decision, then fetch original coverage target',
 'new_API_calls':0}


def geometry(raw,missing_count):
    words=[w for w in raw.get('words_result') or [] if w.get('location') and norm(w.get('words'))]
    total=sum(len(norm(w['words'])) for w in words)
    vertical=sum(len(norm(w['words'])) for w in words if w['location']['height']>2.5*w['location']['width'])
    fraction=vertical/total if total else 0
    return {'actual_declared_direction':raw.get('direction'),'total_recognized_characters':total,
            'characters_in_vertical_word_boxes':vertical,'vertical_character_fraction':fraction,
            'source_CV_missing_regions':missing_count,
            'quarter_turn_dominant_vertical_source_gap':raw.get('direction') in (1,3) and fraction>.5 and missing_count>0}


def decisions(segment,staged,s6,pages):
    import v3_layers as V
    source=E.read_json(segment['orig_b_doc']);B={}
    for block in source['blocks']:
        if block.get('verification_status')=='rejected' or block['type'] in ['image','seal']:continue
        values=[c.get('text') or '' for c in (block.get('table') or {}).get('cells') or []] if block['type']=='table' else [block.get('text') or '']
        B.setdefault(str(block['page']),[]).extend(values)
    p2={str(p['page']):p for p in E.read_json(Path(staged['p2_scheme_a'])/'call_summary.json')['pages']}
    def marks(texts):return sorted({m.group() for t in texts for m in V.MARKS.finditer(V.PO.norm(t).upper())})
    out={}
    for pg in E.read_json(Path(staged['orig_scheme_a'])/'call_summary.json')['pages']:
        q=str(pg['page']);result={'selected':False,'protocol':PROTOCOL['name'],'old_original_coverage_target_read':False,'reference_used':False}
        if not pg.get('actual_recovery'):
            result['reason']='No genuine original main selected';out[q]=result;continue
        path=Path(staged['orig_scheme_a'])/'raw'/f"p{int(q):02d}_main_{pg['route']['api']}.json";raw=E.read_json(path)
        if (pg['actual_recovery'].get('main') or {}).get('derived_from_packed_parent'):raise ValueError('Sequential source-gap protocol requires a genuine original-single main')
        evidence=geometry(raw,int(pg['coverage']['missing_first_pass']))
        p2path=Path(staged['p2_scheme_a'])/'raw'/f"p{int(q):02d}_main_{p2[q]['route']['api']}.json"
        primary=marks(B.get(q,[])+[w.get('words') or '' for w in E.read_json(p2path).get('words_result') or []]);own=marks([w.get('words') or '' for w in raw.get('words_result') or []])
        unsupported=sorted(set(primary)-set(own));marker_gap=len(primary)>=2 and bool(unsupported) and evidence['source_CV_missing_regions']>0
        result.update(selected=bool(evidence['quarter_turn_dominant_vertical_source_gap'] or marker_gap),actual_main_geometry=evidence,
            actual_B_P2_marker_classes=primary,actual_original_main_marker_classes=own,missing_source_marker_classes=unsupported,
            missing_recognition_marker_support=marker_gap,
            actual_original_main_file={'path':str(path),'sha256':E.sha(path)},actual_P2_main_file={'path':str(p2path),'sha256':E.sha(p2path)},
            actual_original_summary_file={'path':str(Path(staged['orig_scheme_a'])/'call_summary.json'),'sha256':E.sha(Path(staged['orig_scheme_a'])/'call_summary.json')},
            source_image_file={'path':pg['image_ref'],'sha256':E.sha(pg['image_ref'])},
            source_geometry={'width_px':pg['width_px'],'height_px':pg['height_px'],'width_pdf':pg['width_pdf'],'height_pdf':pg['height_pdf'],'seal_boxes':pg['route']['seal_boxes']},
            source_B_file={'path':segment['orig_b_doc'],'sha256':E.sha(segment['orig_b_doc'])})
        out[q]=result
    return out


def merge_selected_coverage(original,staged,initial_firstpass_staged,decisions,base,supp,sources,mode,state,work,phase_a_files):
    """Merge only source-gap selected genuine coverage into actual main-only view.

    All stage arguments belong to this invocation. No historical config or
    prediction path is consulted to reconstruct the first-pass input.
    """
    from . import adaptive as A
    first_staged=initial_firstpass_staged
    old_protocol=A.PROTOCOL;A.PROTOCOL=PROTOCOL
    try:recovered,used,sha,independent=A.mixed_view(original,first_staged,decisions,base,supp,sources,mode,state,work,phase_a_files)
    finally:A.PROTOCOL=old_protocol
    new=E.read_json(Path(recovered['orig_scheme_a'])/'call_summary.json');old=E.read_json(Path(staged['orig_scheme_a'])/'call_summary.json')
    oldpg={str(p['page']):p for p in old['pages']};folder=Path(work)/'sequential_original_consumer';(folder/'raw').mkdir(parents=True,exist_ok=True)
    (folder/'renders').symlink_to((Path(staged['orig_scheme_a'])/'renders').resolve(),target_is_directory=True)
    pages=[];all_independent=set()
    for fresh in new['pages']:
        q=str(fresh['page']);page=int(q);selected=decisions[q]['selected'];pg=fresh if selected else oldpg[q];source=Path(recovered['orig_scheme_a'] if selected else staged['orig_scheme_a'])
        for name in [f"p{page:02d}_main_{pg['route']['api']}.json",f'p{page:02d}_retry_mapped.json']:
            path=source/'raw'/name
            if path.exists():(folder/'raw'/name).write_bytes(path.read_bytes())
        pages.append(pg)
        if (pg.get('actual_recovery') or {}).get('independent_from_actual_P2'):all_independent.add(q)
    E.write_json(folder/'call_summary.json',{'pages':pages,'observation_policy':'mixed_true_original_main_and_source_gap_selected_coverage','protocol':PROTOCOL})
    return {**staged,'orig_scheme_a':str(folder)},used,sha,all_independent
