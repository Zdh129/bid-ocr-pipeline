"""Bounded post-run diagnosis only; never changes frozen v2 or delivery text."""
import hashlib,importlib.util,json,math,sys,time,unicodedata
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'test_run/v2_cost_round7/mlx_layout_v1'
OUT=BASE/'B_ownership_v2'
def read(p):return json.loads(Path(p).read_text())
def rows(p):return [json.loads(x) for x in Path(p).read_text().splitlines() if x]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def ref(p):return {'path':str(Path(p).resolve()),'sha256':sha(p)}
def norm(s):return ''.join(c for c in unicodedata.normalize('NFKC',s) if not c.isspace())
def area(b):return max(0,b[2]-b[0])*max(0,b[3]-b[1])
def intersection(a,b):return [max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])]
def box(poly):return [min(p[0] for p in poly),min(p[1] for p in poly),max(p[0] for p in poly),max(p[1] for p in poly)]
def main():
    import numpy as np
    from PIL import Image
    protocol=read(OUT/'diagnostic_protocol_before_execution.json');assert sha(__file__)==protocol['code_sha256']
    for p,s in protocol['frozen_inputs_sha256'].items():assert sha(p)==s,p
    actual=rows(OUT/'all_actual_B_seal_observations.jsonl');owned=[x for x in actual if x['ownership_status']!='unknown'];unknown=[x for x in actual if x['ownership_status']=='unknown'];assert (len(actual),len(owned),len(unknown))==(54,17,37)
    batch=read(ROOT/'test_run/v2_cost_round7/layout_stamp_B_v1/plan.json');sheet={q['request_id']:read(q['layout_sheet_ref']['mapping_ref']['path']) for q in batch['requests']}
    geometry=[];classification=Counter();keys=Counter();minor_types=Counter();all_scores=[]
    for o in actual:
        seal=o['provider_seal_raw'];keys.update(seal.keys());minor_types.update(type(v).__name__ for v in seal.get('minor_strs') or []);all_scores.append(seal.get('score'))
        if o['ownership_status']!='unknown':continue
        sh=sheet[o['request_id']];rois=sh['layout_candidates'];bb=box(o['polygon_canvas_px']);a=area(bb);hits=[]
        for r in rois:
            inter=area(intersection(bb,r['canvas_bbox_px']))
            if inter>0:hits.append({'roi_id':r['roi_id'],'page_id':r['page_id'],'B_bbox_fraction_inside_ROI':inter/a,'canvas_bbox_px':r['canvas_bbox_px']})
        d={'observation_id':o['observation_id'],'canvas_bbox_px':bb,'intersecting_ROIs':hits,'whole_unique_owner':False,'v2_decision_unchanged':True,'literal_components':o['actual_literal_components']}
        if len(hits)>1:kind='aggregate_bbox_intersects_multiple_source_ROIs_no_text_split'
        elif not hits:kind='bbox_has_no_source_ROI_intersection'
        else:
            canvaspath=sh['canvas_PNG_ref']['path'];im=Image.open(canvaspath).convert('RGB');W,H=im.size;x0=max(0,math.floor(bb[0]));y0=max(0,math.floor(bb[1]));x1=min(W,math.ceil(bb[2]));y1=min(H,math.ceil(bb[3]));arr=np.asarray(im.crop((x0,y0,x1,y1)));xx=np.arange(x0,x1)[None,:]+.5;yy=np.arange(y0,y1)[:,None]+.5;roi=hits[0]['canvas_bbox_px'];insideB=(xx>=bb[0])&(xx<=bb[2])&(yy>=bb[1])&(yy<=bb[3]);insideROI=(xx>=roi[0])&(xx<=roi[2])&(yy>=roi[1])&(yy<=roi[3]);mask=insideB&~insideROI;pixels=arr[mask];nonwhite=int(np.any(pixels!=255,axis=1).sum()) if len(pixels) else 0
            kind='single_ROI_bbox_spills_into_label_ink_or_other_nonwhite_gutter' if nonwhite else 'single_ROI_bbox_spills_only_into_exact_white_gutter'
            d.update(outside_ROI_pixel_centers=len(pixels),outside_ROI_nonwhite_pixel_centers=nonwhite,
                geometric_spill_px={'left':max(0,roi[0]-bb[0]),'top':max(0,roi[1]-bb[1]),'right':max(0,bb[2]-roi[2]),'bottom':max(0,bb[3]-roi[3])},
                no_other_source_ROI_pixels_intersected=True,white_pixel_test_is_not_permission_to_clip_or_accept=True)
        d['diagnostic_classification']=kind;geometry.append(d);classification[kind]+=1
    # Historical paid B is consulted only for these 15 already-owned source pages.
    sys.path.insert(0,str(ROOT/'experiments/v2_cost_round7/apple_vision'))
    from paid_B_geometry import inputs
    from raw_B_geometry_stats import raw_page
    active=ROOT/'experiments/v2_cost_round7/mlx_layout_v1/parse_actual_B_v2_receipt_ids.py';sp=importlib.util.spec_from_file_location('frozen_actual_geometry',active);g=importlib.util.module_from_spec(sp);sp.loader.exec_module(g)
    source={s['page_id']:s for s in read(ROOT/'test_run/v2_cost_round7/source_input_manifest.json')['pages']};flashpath=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_AB_materialized_v2/full179_v1/candidate.jsonl';flash={s['page_id']:s for s in rows(flashpath)};oldinput={i['source']['page_id']:i for i in inputs()};cache={};old={};oldrefs={}
    for pid in sorted({o['source_page_id'] for o in owned}):
        item=oldinput[pid];page,q,index=raw_page(item,cache);s=source[pid];assert item['source']['raster_sha256_actual']==s['image_sha256'];proof=g.frame_proof(page,s['original_manifest_row']['width_px'],s['original_manifest_row']['height_px'],protocol['quarter_rotation_calibration_ref']);values=[]
        oldrefs[q['output_raw_part']]=ref(q['output_raw_part'])
        for j,seal in enumerate(page.get('seals') or []):
            major=seal.get('major_str');minor=seal.get('minor_strs') or [];parts=([major] if isinstance(major,str) else [])+[v for v in minor if isinstance(v,str)];pos=seal.get('position');bb=None
            if proof['affine_3x3'] and isinstance(pos,list) and len(pos)==4 and all(g.finite(v) for v in pos):
                rw=proof['source_frame']['width'];rh=proof['source_frame']['height'];x,y,w,h=pos
                if x>=0 and y>=0 and w>0 and h>0 and x+w<=rw and y+h<=rh:bb=box([g.point(proof['affine_3x3'],p) for p in g.corners([x,y,x+w,y+h])])
            values.append({'historical_B_seal_index':j,'actual_literal_components':parts,'actual_text':'\n'.join(parts),'bbox_original_source_px':bb,'raw_ref':ref(q['output_raw_part']),'raw_page_array_index':index,'frame_proof':proof})
        old[pid]=values
    comparison=[]
    for n,o in enumerate(owned,1):
        pid=o['source_page_id'];new=norm(o['text']);oldvals=old[pid];fp=flash[pid].get('seal');fcanon=norm(fp) if isinstance(fp,str) else None;similar=[]
        for z in oldvals:
            b=z['bbox_original_source_px'];v=area(intersection(b,o['bbox_original_source_px']))/(area(b)+area(o['bbox_original_source_px'])-area(intersection(b,o['bbox_original_source_px']))) if b else None
            similar.append({'historical_seal_index':z['historical_B_seal_index'],'source_bbox_IoU':v,'exact_normalized_literal':bool(new and new==norm(z['actual_text']))})
        comparison.append({'source_review_index':n,'observation_id':o['observation_id'],'source_page_id':pid,'new_actual_B_text':o['text'],'new_actual_components':o['actual_literal_components'],
            'new_B_source_bbox':o['bbox_original_source_px'],'historical_paid_B_observations':oldvals,'historical_B_geometry_text_comparison':similar,
            'exact_literal_seen_any_historical_B_seal_on_same_page':any(x['exact_normalized_literal'] for x in similar),
            'Flash179_parent_page_seal':fp,'Flash_source_seal_position_known':False,'new_literal_contained_in_Flash_page_seal':bool(new and fcanon is not None and new in fcanon),
            'new_nonempty_components_in_Flash_page_seal':[{'component':t,'contained':bool(fcanon is not None and norm(t) in fcanon)} for t in o['actual_literal_components'] if norm(t)],
            'empty_new_literal':not bool(new),'comparison_does_not_supply_new_route_text_or_selector':True})
    report={'status':'bounded_actual_source_diagnosis_not_qualification','created_at':time.time(),'v2_summary':read(OUT/'summary.json'),
        'no_new_B_or_network_requests':True,'current_observation_generation_unchanged':True,'production_gold_and_167_delivery_packages_unchanged':True,
        'all37_geometry_failure_diagnostics':geometry,'geometry_failure_classes':dict(classification),
        'actual_B_nested_geometry_census':{'seal_object_keys_counts':dict(keys),'minor_component_value_types':dict(minor_types),'major_and_minor_child_boxes_available':False,
            'actual_seal_score_values':sorted(set(all_scores)),'image_field':'54 remote signed image references exist in original raw; URLs are not copied in this report or fetched. They do not provide component text boxes.'},
        'v3_status':'not_created_no_real_major_or_minor_child_geometry; no synthetic sub-boxes, clipping, or threshold relaxation',
        'owned17_source_text_comparisons':comparison,'historical_B_diagnostic_scope':{'source_pages':len(old),'source_page_ids':sorted(old),'full167_historical_rescan_performed':False,
            'already_paid_B_full167_modeled_CNY':'8.35','raw_file_refs':list(oldrefs.values()),'used_only_as_paid_diagnostic_not_new_route_or_free_anchor':True},
        'Flash_comparison_ref':ref(flashpath),'Flash179_full_parent_cost_CNY':'2.775738','Flash_position_unknown_blocks_replacing_or_deleting_old_seal_values':True,
        'text_comparison_counts':{'owned_objects':17,'owned_objects_empty_text':sum(x['empty_new_literal'] for x in comparison),'new_exact_literal_seen_in_old_B':sum(x['exact_literal_seen_any_historical_B_seal_on_same_page'] for x in comparison),
            'new_literal_contained_in_Flash_parent_page_seal':sum(x['new_literal_contained_in_Flash_page_seal'] for x in comparison)},
        'source_contactsheet_ref':ref(OUT/'source_review_assets/owned17_source_and_actualB_text.png'),
        'source_visual_review_kind':'Model visual inspection of actual original-source projection crops and actual B text; not human gold, new reference, accuracy or whole-seal certification.',
        'source_visual_findings':protocol['source_visual_findings'],
        'F22_P015':'No native threshold seal ROI; not included in these ten canvases; existing known source risk remains unknown, no page-specific selection amendment.',
        'strict_shadow_obstacles':['17 source-owned objects are not17 complete seals;3 are empty and multiple crops show only a physical partial/chopped seal.','37 actual objects remain unowned; no real component boxes permit a v3 split.','Five boundary/model-invalid ROIs stay unknown and108 pages have no local proposal.','Flash parent has no reliable per-seal source geometry, so added strings cannot authorize removal/replacement of old values.','Body/table/critical-field failures of the parent are unchanged by a seal-only observation overlay.','All189 physical requests and3.275738 CNY API model stay charged; successful input/receipt count is not stamp recall or full167 qualification.'],
        'human_gold_pages':0,'full167_true_seal_accuracy':None,'strict_complete_admission':False}
    with (OUT/'source_review_and_diagnostic_v1.json').open('x',encoding='utf8') as f:json.dump(report,f,ensure_ascii=False,indent=2)
    print(json.dumps({'geometry_failure_classes':dict(classification),'text_comparison_counts':report['text_comparison_counts'],'v3':report['v3_status'],'strict_complete_admission':False},ensure_ascii=False))
if __name__=='__main__':main()
