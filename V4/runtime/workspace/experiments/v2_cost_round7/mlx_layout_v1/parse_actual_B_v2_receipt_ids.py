"""Offline source-bound observations from actual ten B receipts. Never writes APIs."""
import hashlib,json,math,time
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'test_run/v2_cost_round7/mlx_layout_v1'
OUT=BASE/'B_ownership_v2'
COLLECTION=ROOT/'test_run/v2_cost_round7/layout_stamp_B_v1'
STATE=ROOT/'test_run/collection'
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def jsha(v):return hashlib.sha256(json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def ref(p):return {'path':str(Path(p).resolve()),'sha256':sha(p)}
def write(p,v):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x',encoding='utf8') as f:json.dump(v,f,ensure_ascii=False,indent=2)
def finite(v):return type(v) in (float,int) and math.isfinite(v)
def point(m,p):return [sum(m[0][i]*[p[0],p[1],1][i] for i in range(3)),sum(m[1][i]*[p[0],p[1],1][i] for i in range(3))]
def corners(b):return [[b[0],b[1]],[b[2],b[1]],[b[2],b[3]],[b[0],b[3]]]
def bbox(poly):return [min(p[0] for p in poly),min(p[1] for p in poly),max(p[0] for p in poly),max(p[1] for p in poly)]
def contains(b,poly):return all(b[0]<=p[0]<=b[2] and b[1]<=p[1]<=b[3] for p in poly)
def intersects(a,b):return min(a[2],b[2])>max(a[0],b[0]) and min(a[3],b[3])>max(a[1],b[1])
def inverse(m):
    a,b,x=m[0];c,d,y=m[1];det=a*d-b*c
    return [[d/det,-b/det,(b*y-d*x)/det],[-c/det,a/det,(c*x-a*y)/det],[0,0,1]]
def affine(angle,rw,rh,W,H):
    if angle==0:return [[W/rw,0,0],[0,H/rh,0],[0,0,1]]
    if angle==90:return [[0,W/rh,0],[-H/rw,0,H],[0,0,1]]
    if angle==180:return [[-W/rw,0,W],[0,-H/rh,H],[0,0,1]]
    if angle==270:return [[0,-W/rh,W],[H/rw,0,0],[0,0,1]]
    raise ValueError('Uncalibrated non-quarter rotation')
def frame_proof(page,W,H,calibration):
    meta=page.get('meta') or {};rw=meta.get('page_width');rh=meta.get('page_height');angle=meta.get('page_angle',page.get('page_angle'))
    dims=finite(rw) and finite(rh) and rw>0 and rh>0
    ratio=(W/H)/((rh/rw) if angle in (90,270) else (rw/rh)) if dims else None
    supported=bool(dims and angle in (0,90,180,270) and abs(ratio-1)<=.005)
    proof={'source_frame':{'width':rw,'height':rh,'unit':'actual_B_meta_page_units','page_angle':angle,'origin':'top-left','position_format':'x,y,width,height'},
        'target_frame':{'width':W,'height':H,'unit':'original_submitted_canvas_pixels','origin':'top-left'},'corrected_aspect_ratio':ratio,'aspect_tolerance':.005,
        'rotation_calibration_ref':calibration,'transform_status':'probe_calibrated_quarter_frame' if supported else 'unknown_no_geometry_assignment',
        'applied_rotation':angle if supported else None,'rotation_direction':'counterclockwise' if supported else None,'clipping_applied':False,'nonquarter_padding_or_deskew_inferred':False,
        'affine_3x3':None,'not_source_content_or_seal_accuracy_verification':True}
    if supported:
        m=affine(angle,rw,rh,W,H);iv=inverse(m);cc=corners([0,0,rw,rh]);mapped=[point(m,p) for p in cc]
        proof.update(affine_3x3=m,inverse_affine_3x3=iv,raw_fullframe_corners=cc,canvas_fullframe_corners=mapped,
            four_corner_roundtrip_max_error=max(math.dist(p,point(iv,q)) for p,q in zip(cc,mapped)),
            area_scale=abs(m[0][0]*m[1][1]-m[0][1]*m[1][0]),expected_fullframe_area_ratio=W*H/(rw*rh))
    return proof
def identity(q):
    ident={'input_sha256':q['input_sha256'],'endpoint':q['endpoint'],'params':{str(k):str(v) for k,v in q.get('params',{}).items()}}
    return jsha(ident),ident
def main():
    start=time.perf_counter();protocol=read(OUT/'protocol_before_actual_receipts_apiidfix.json');assert sha(__file__)==protocol['parser_code_sha256']
    for path,digest in protocol['frozen_files_sha256'].items():assert sha(path)==digest,path
    # Root's completion signal is required; this script never infers it from time.
    complete=read(COLLECTION/'completion.json');assert complete.get('status') in {'complete','stopped_without_automatic_retry'}
    plan=read(COLLECTION/'plan.json');assert len(plan['requests'])==10
    source=read(ROOT/'test_run/v2_cost_round7/source_input_manifest.json')['pages'];assert len(source)==167
    bysource={s['page_id']:s for s in source};ledger=read(STATE/'ledger.json')['requests'];cal=protocol['quarter_rotation_calibration_ref']
    pages={s['page_id']:{'cohort':s['cohort'],'page_id':s['page_id'],'original_page_number':s['original_page_number'],'source':s,
        'route':'actual_B_seal_mosaic_source_observations_v2','owned_observations':[],'related_unknown_observation_ids':[],
        'native_ROI_states':[],'seal_scope_complete':False,'no_detection_means_no_seal':False,'canonical_seal_replacement_provided':False,
        'historical_B_or_Flash_used_to_fill_text':False,'api_request_ids':[],'planned_api_request_ids':[]} for s in source}
    all_seals=[];unknown=[];sheets=[];fees=[];physical_refs=[];roi_states={}
    for q in plan['requests']:
        key,ident=identity(q);entry=ledger.get(key);sheetref=q['layout_sheet_ref'];assert sha(q['pdf_path'])==q['input_sha256']==sheetref['pdf_sha256']
        assert sha(sheetref['canvas_path'])==sheetref['canvas_sha256'] and sha(sheetref['mapping_ref']['path'])==sheetref['mapping_ref']['sha256']
        sheet=read(sheetref['mapping_ref']['path']);W,H=sheetref['canvas_px'];rois=sheet['layout_candidates'];potential=sorted({r['page_id'] for r in rois})
        for r in rois:
            s=bysource[r['page_id']];assert r['source_image_sha256']==s['image_sha256']==sha(s['image_path'])
            assert sha(r['crop_ref']['path'])==r['crop_ref']['sha256']
            validmodel=all(d.get('source_bounds_valid') is True and not d.get('clipped') for d in r['all_unclipped_model_candidates'])
            eligible=bool(validmodel and not r['source_boundary_crop_unknown'])
            state={'roi_id':r['roi_id'],'source_page_id':r['page_id'],'original_model_source_bounds_valid':validmodel,'source_boundary_crop_unknown':r['source_boundary_crop_unknown'],
                   'eligible_for_wholly_unique_B_ownership':eligible,'actual_owned_observation_ids':[],'no_owned_detection_does_not_prove_no_seal':True}
            roi_states[r['roi_id']]=state;pages[r['page_id']]['native_ROI_states'].append(state);pages[r['page_id']]['planned_api_request_ids'].append(q['request_id'])
        status=entry['status'] if entry else 'not_submitted';fees.append({'request_id':q['request_id'],'physical_key':key,'status':status,'committed_fen':entry.get('committed_fen',0) if entry else 0,'reserved_fen':entry.get('reserved_fen',0) if entry else 0,'full_planned_fen':5})
        sr={'request_id':q['request_id'],'physical_key':key,'status':status,'sheet_mapping_ref':sheetref['mapping_ref'],'input_PDF_ref':{'path':q['pdf_path'],'sha256':q['input_sha256']},
            'canvas_ref':{'path':sheetref['canvas_path'],'sha256':sheetref['canvas_sha256']},'provider_pages':[],'actual_seal_observation_ids':[],'source_page_ids':potential}
        if status!='success':
            failure={'observation_id':q['request_id']+'/ACTUAL_REQUEST_STATE','status':'actual_request_not_success','physical_key':key,'actual_status':status,'potential_source_page_ids':potential,'text':None}
            unknown.append(failure)
            for pid in potential:pages[pid]['related_unknown_observation_ids'].append(failure['observation_id'])
            sheets.append(sr);continue
        receiptpath=STATE/'responses'/f'{key}.json';rec=read(receiptpath)
        assert rec['identity']==ident and rec['payload_sha256']==jsha(rec['payload'])==entry['response_sha256']
        rawpath=Path(q['output_raw_part']);raw=read(rawpath);assert jsha(raw)==rec['payload_sha256'];assert isinstance(raw.get('pages'),list)
        # Single physical PDF page never becomes a prorated source-page charge.
        assert len(raw['pages'])==1
        for pid in potential:pages[pid]['api_request_ids'].append(q['request_id'])
        receiptref=ref(receiptpath);rawref=ref(rawpath);physical_refs.append({'request_id':q['request_id'],'physical_key':key,'receipt_ref':receiptref,'actual_raw_ref':rawref,'input_ref':sr['input_PDF_ref']})
        sr.update(receipt_ref=receiptref,actual_raw_ref=rawref)
        for pi,page in enumerate(raw['pages']):
            proof=frame_proof(page,W,H,cal);sr['provider_pages'].append({'page_array_index':pi,'page_num':page.get('page_num'),'geometry_transform_proofs':proof})
            for si,seal in enumerate(page.get('seals') or []):
                oid=q['request_id']+f'/p{pi}/seal{si}';pos=seal.get('position');major=seal.get('major_str');minor=seal.get('minor_strs');parts=([major] if isinstance(major,str) else [])+([v for v in minor if isinstance(v,str)] if isinstance(minor,list) else [])
                obs={'observation_id':oid,'request_id':q['request_id'],'physical_key':key,'provider_page_array_index':pi,'provider_seal_array_index':si,'provider_seal_raw':seal,
                    'actual_major_str':major,'actual_minor_strs':minor,'actual_literal_components':parts,'text':'\n'.join(parts),'provider_raw_position_xywh':pos,
                    'provider_confidence_fields':{k:v for k,v in seal.items() if 'confidence' in k.lower() or 'score' in k.lower()},'confidence_calibrated':False,
                    'receipt_ref':receiptref,'actual_raw_ref':rawref,'geometry_transform_proofs':proof,'polygon_canvas_px':None,'polygon_original_source_px':None,'ownership_status':'unknown','unknown_reason':None,
                    'original_B_or_Flash_text_used':False,'source_review_required':True}
                meta=proof['source_frame'];rw=meta['width'];rh=meta['height'];validpos=bool(isinstance(pos,list) and len(pos)==4 and all(finite(v) for v in pos) and finite(rw) and finite(rh) and pos[0]>=0 and pos[1]>=0 and pos[2]>0 and pos[3]>0 and pos[0]+pos[2]<=rw and pos[1]+pos[3]<=rh)
                related=potential
                if not validpos:obs['unknown_reason']='invalid_actual_raw_rectangle_not_clipped'
                elif proof['affine_3x3'] is None:obs['unknown_reason']='unsupported_or_aspect_mismatched_actual_B_frame'
                else:
                    x,y,w,h=pos;poly=[point(proof['affine_3x3'],p) for p in corners([x,y,x+w,y+h])];obs['polygon_canvas_px']=poly;bb=bbox(poly)
                    owners=[r for r in rois if contains(r['canvas_bbox_px'],poly)];related=sorted({r['page_id'] for r in rois if intersects(r['canvas_bbox_px'],bb)}) or potential
                    obs['wholly_containing_ROI_ids']=[r['roi_id'] for r in owners]
                    if not contains([0,0,W,H],poly):obs['unknown_reason']='mapped_actual_B_geometry_outside_canvas_not_clipped'
                    elif len(owners)!=1:obs['unknown_reason']='no_unique_whole_ROI_owner_label_gutter_partial_or_multiple'
                    else:
                        roi=owners[0];obs['candidate_ROI_id']=roi['roi_id'];rs=roi_states[roi['roi_id']];pid=roi['page_id'];s=bysource[pid]
                        if not rs['eligible_for_wholly_unique_B_ownership']:obs['unknown_reason']='known_boundary_or_invalid_original_model_prediction_not_upgraded'
                        else:
                            sp=[point(roi['canvas_to_source_affine_3x3'],p) for p in poly];obs['polygon_original_source_px']=sp;obs['canvas_to_source_affine_3x3']=roi['canvas_to_source_affine_3x3']
                            sw=s['original_manifest_row']['width_px'];sh=s['original_manifest_row']['height_px']
                            if not contains([0,0,sw,sh],sp):obs['unknown_reason']='inverse_mapped_source_geometry_invalid_not_clipped'
                            else:
                                obs.update(ownership_status='eligible_owned_source_observation',roi_id=roi['roi_id'],source_page_id=pid,original_page_number=s['original_page_number'],source_image_sha256=s['image_sha256'],bbox_original_source_px=bbox(sp))
                                pages[pid]['owned_observations'].append(obs);rs['actual_owned_observation_ids'].append(oid)
                if obs['ownership_status']=='unknown':
                    obs['potential_source_page_ids']=related;unknown.append(obs)
                    for pid in related:pages[pid]['related_unknown_observation_ids'].append(oid)
                all_seals.append(obs);sr['actual_seal_observation_ids'].append(oid)
        sheets.append(sr)
    owned=[o for o in all_seals if o['ownership_status']!='unknown'];unowned=[o for o in unknown if 'provider_seal_raw' in o]
    assert len(all_seals)==len(owned)+len(unowned) and len({o['observation_id'] for o in all_seals})==len(all_seals)
    before=Counter(c for o in all_seals for t in o['actual_literal_components'] for c in t);after=Counter(c for o in owned+unowned for t in o['actual_literal_components'] for c in t);assert before==after
    ordered=[pages[s['page_id']] for s in source];assert len(ordered)==167 and len(roi_states)==82
    for p in ordered:
        p['api_request_ids']=sorted(set(p['api_request_ids']));p['planned_api_request_ids']=sorted(set(p['planned_api_request_ids']));p['observation_status']='actual_ROI_observations_unreviewed' if p['native_ROI_states'] else 'no_native_candidate_unknown_seal_scope'
    for filename,rows in [('source_page_observations.jsonl',ordered),('unknown_canvas_observations.jsonl',unknown),('all_actual_B_seal_observations.jsonl',all_seals)]:
        with (OUT/filename).open('x',encoding='utf8') as f:
            for row in rows:f.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
    write(OUT/'sheet_frame_and_receipt_audits.json',{'sheets':sheets,'physical_request_dependencies':physical_refs,'no_geometry_clipping':True})
    counts=Counter(o['unknown_reason'] for o in unowned)
    summary={'status':'actual_receipt_source_observations_only_not_canonical_replacement','pages':167,'native_ROIs':82,'pages_with_ROIs':59,'no_native_candidate_pages_unknown':108,
        'actual_request_statuses':dict(Counter(f['status'] for f in fees)),'actual_provider_seal_objects':len(all_seals),'eligible_owned_source_observations':len(owned),'unknown_provider_seal_objects':len(unowned),
        'unknown_reasons':dict(counts),'known_boundary_or_model_invalid_ROIs':sum(not r['eligible_for_wholly_unique_B_ownership'] for r in roi_states.values()),
        'provider_literal_components_characters_conserved':True,'raw_provider_seal_objects_conserved':True,'all_roi_seal_scope_complete':False,'all167_seal_recall_or_quality_established':False,
        'batch_actual_committed_CNY':sum(f['committed_fen'] for f in fees)/100,'batch_actual_reserved_CNY':sum(f['reserved_fen'] for f in fees)/100,'all10_attempt_dependencies_retained':fees,
        'original179_parent_modeled_CNY_retained':'2.775738','complete_route_cost_or_quality_qualified':False,'actual_provider_invoice_verified':False,'new_API_calls_by_parser':0,'new_human_gold':0,
        'no_B_or_Flash_historical_text_in_new_observations':True,'no_production_or_delivery_package_changed':True,'parse_wall_seconds':time.perf_counter()-start,
        'source_observations_ref':ref(OUT/'source_page_observations.jsonl'),'unknown_observations_ref':ref(OUT/'unknown_canvas_observations.jsonl'),'actual_seal_observations_ref':ref(OUT/'all_actual_B_seal_observations.jsonl')}
    write(OUT/'summary.json',summary);print(json.dumps({k:summary[k] for k in ['status','pages','actual_request_statuses','actual_provider_seal_objects','eligible_owned_source_observations','unknown_provider_seal_objects','batch_actual_committed_CNY']},ensure_ascii=False))
if __name__=='__main__':main()
