"""Source-only QR exclusion plan for actual pre-call vertical-strip geometry.

No OCR raw response, old prediction, old vertical winner or reference is read.
All foreground pixels in the real +/-6px source crop must lie inside one real
OpenCV-detected QR polygon. Any uncertainty preserves the vertical consumer.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image,ImageDraw

ROOT=Path(__file__).resolve().parents[4]
OUT=ROOT/'test_run/v2_cost_round6/export_adapter/qr_source_gate'
MANIFEST=ROOT/'test_run/v2_cost_round6/guarded_pipeline/source_only_vertical_units.json'
EXPECTED_SOURCE_MANIFEST_SHA='6336db2572ef4c097e93f70763bbf4f04cb9282c3b2ffd81fb4ace6a32b9751e'
PROTOCOL={
 'name':'source_PNG_QR_contains_all_V_crop_ink:1.0',
 'development_after_source_QR_noise_observation':True,'new_blind_test':False,
 'detector':'cv2.QRCodeDetector','opencv_version_required':'5.1.0','cv_threads':1,'RNG_seed':0,
 'detector_parameters':{'setEpsX':0.2,'setEpsY':0.1},
 'detector_calls':'detectMulti on unscaled original BGR PNG; detect on same PNG only if detectMulti finds no valid quadrangle',
 'source_frame':'actual contract render_dir PNG at200DPI, no resize or P2; manifest binds original source SHA and geometry',
 'actual_V_source_crop_padding_px':6,'foreground':'cv2.cvtColor(BGR,COLOR_BGR2GRAY) < 160, no component deletion/filtering',
 'exclusion':'nonempty V source crop foreground; closed pixel-centre ink bbox contained in one detected QR axis bbox AND EVERY foreground pixel centre inside/on that same convex QR polygon',
 'polygon_boundary_tolerance_px':1e-6,'detected_QR_expansion_px':0,'no_ink_or_missing_QR':'retain, never infer empty/QR',
 'metadata_policy':'Only cohort/tag/page/page_id/strip_id/variant/unit geometry/source PNG and prepared physical request identity are used',
 'forbidden_selection_inputs':['old V single-target payload','old prediction','gold/reference','original A raw','decoded QR content'],
 'request_cost_policy':'logical unit exclusions are candidates; actual parent-pack/remaining-single key union must be recomputed by consumer, no per-tile fee subtraction',
 'new_API_calls':0,'production_modified':False,'old_references_modified':False,
}


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def ref(path):return {'path':str(Path(path).resolve()),'sha256':sha(path)}
def request_key(request):
    identity={'input_sha256':request['input_sha256'],'endpoint':request['endpoint'],'params':{k:str(v) for k,v in request['params'].items()}}
    return hashlib.sha256(json.dumps(identity,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def polygons(image):
    detector=cv2.QRCodeDetector();detector.setEpsX(.2);detector.setEpsY(.1)
    found,points=detector.detectMulti(image);method='detectMulti'
    if not found or points is None:
        found,points=detector.detect(image);method='detect_fallback'
        if found and points is not None:points=np.asarray(points).reshape(-1,4,2)
    result=[]
    if found and points is not None:
        for value in points:
            quad=np.asarray(value,dtype=np.float32).reshape(4,2)
            if not np.isfinite(quad).all() or not cv2.isContourConvex(quad) or abs(cv2.contourArea(quad))<=25:continue
            result.append({'polygon_xy':quad.tolist(),'bbox_xyxy_pixel_centres':[float(quad[:,0].min()),float(quad[:,1].min()),float(quad[:,0].max()),float(quad[:,1].max())],'detector_method':method})
    return result


def decision(gray,box,detected):
    height,width=gray.shape;x0,y0,x1,y1=box
    if any(type(v) is not int for v in box) or not(0<=x0<x1<=width and 0<=y0<y1<=height):raise ValueError('Unsupported source-pixel V geometry')
    crop=[max(0,x0-6),max(0,y0-6),min(width,x1+6),min(height,y1+6)]
    yy,xx=np.where(gray[crop[1]:crop[3],crop[0]:crop[2]]<160)
    points=np.column_stack((xx+crop[0],yy+crop[1]));ink=None;accepted=[]
    if len(points):
        ink=[int(points[:,0].min()),int(points[:,1].min()),int(points[:,0].max()),int(points[:,1].max())]
        for index,qr in enumerate(detected):
            a,b,c,d=qr['bbox_xyxy_pixel_centres'];epsilon=1e-6
            if not(a-epsilon<=ink[0]<=ink[2]<=c+epsilon and b-epsilon<=ink[1]<=ink[3]<=d+epsilon):continue
            quad=np.asarray(qr['polygon_xy'],dtype=np.float32)
            distances=[cv2.pointPolygonTest(quad,(float(x),float(y)),True) for x,y in points]
            if min(distances)>=-epsilon:accepted.append({'QR_index':index,'minimum_foreground_signed_distance_px':min(distances)})
    return {'source_crop_xyxy':crop,'foreground_pixel_count':len(points),'foreground_closed_bbox_xyxy':ink,
        'all_foreground_inside_detected_QR':bool(accepted),'accepted_QR':accepted,
        'no_body_consumer_candidate':bool(accepted),'decision':'exclude_QR_graphics_only' if accepted else 'retain_V_consumer',
        'reason':'all actual-crop ink is contained by a real detected QR polygon' if accepted else 'no strict proof that all actual-crop ink belongs to a detected QR'}


def evidence(image,row,observed,detected,folder):
    source=observed['source_crop_xyxy'];width,height=image.size
    if observed['accepted_QR']:
        qr=detected[observed['accepted_QR'][0]['QR_index']]['bbox_xyxy_pixel_centres']
        region=[max(0,int(min(source[0],qr[0]))-14),max(0,int(min(source[1],qr[1]))-14),min(width,int(max(source[2],qr[2]))+15),min(height,int(max(source[3],qr[3]))+15)]
    else:region=[max(0,source[0]-45),max(0,source[1]-30),min(width,source[2]+45),min(height,source[3]+30)]
    crop=image.crop(region);folder.mkdir(parents=True,exist_ok=True);crop.save(folder/'source_context.png')
    annotated=crop.copy();draw=ImageDraw.Draw(annotated)
    draw.rectangle([source[0]-region[0],source[1]-region[1],source[2]-region[0],source[3]-region[1]],outline='red',width=1)
    for qr in detected:
        polygon=[(x-region[0],y-region[1]) for x,y in qr['polygon_xy']]
        if any(0<=x<crop.width and 0<=y<crop.height for x,y in polygon):draw.line(polygon+[polygon[0]],fill='green',width=1)
    annotated.save(folder/'annotated_context.png')
    return {'source_context_xyxy':region,'unaltered_source_context':ref(folder/'source_context.png'),'annotated_context':ref(folder/'annotated_context.png')}


def plan(output=OUT):
    output=Path(output).resolve()
    if not output.is_relative_to(OUT.resolve()) or output.exists():raise ValueError('Use fresh QR source-only output')
    if cv2.__version__!=PROTOCOL['opencv_version_required']:raise ValueError('Frozen OpenCV version changed')
    if sha(MANIFEST)!=EXPECTED_SOURCE_MANIFEST_SHA:raise ValueError('Source-only V manifest SHA changed')
    source=read(MANIFEST)
    if source['old_V_single_or_original_A_payload_reads'] or source['predictions_or_scores_read']:raise ValueError('Input manifest did not preserve source-only scope')
    rows=source['rows']
    if len(rows)!=119:raise ValueError('Full frozen logical unit coverage changed')
    output.mkdir(parents=True);write(output/'protocol_before_decisions.json',{**PROTOCOL,'source_manifest':ref(MANIFEST),'planner_source':ref(__file__),
        'cv2_module':ref(cv2.__file__),'cv2_build_information_sha256':hashlib.sha256(cv2.getBuildInformation().encode()).hexdigest()})
    freeze=sha(__file__);protocol_sha=sha(output/'protocol_before_decisions.json');cv2.setNumThreads(1);cv2.setRNGSeed(0)
    cache={};results=[];logical_keys=set();evidence_cache={}
    for row in rows:
        source_path=Path(row['source_page_png']);digest=row['source_page_png_sha256']
        if sha(source_path)!=digest:raise ValueError('Original source PNG SHA changed')
        if digest not in cache:
            image=cv2.imread(str(source_path),cv2.IMREAD_COLOR)
            if image is None or [image.shape[1],image.shape[0]]!=row['source_page_dimensions_px']:raise ValueError('Original source raster geometry changed')
            cache[digest]=(cv2.cvtColor(image,cv2.COLOR_BGR2GRAY),polygons(image))
        gray,detected=cache[digest];observed=decision(gray,row['unit']['box_px'],detected)
        key=row['cohort']+'/'+row['same_input_V_request']['request_id']
        if key in logical_keys:raise ValueError('Duplicated logical V identity')
        logical_keys.add(key);r={'logical_key':key,'cohort':row['cohort'],'tag':row['tag'],'page':row['page'],'page_id':row['page_id'],
            'strip_id':row['strip_id'],'variant':row['variant'],'V_unit_source_box_xyxy':row['unit']['box_px'],
            'source_png':{'path':str(source_path),'sha256':digest},'source_dimensions_px':row['source_page_dimensions_px'],
            'actual_prepared_physical_key':request_key(row['same_input_V_request']),'detected_QR':detected,**observed,
            'protocol_sha256':protocol_sha,'old_V_target_opened':False,'prediction_or_reference_opened':False,'new_API_calls':0}
        ek=(digest,tuple(row['unit']['box_px']))
        if ek not in evidence_cache:
            folder=output/'source_evidence'/hashlib.sha256((digest+str(ek[1])).encode()).hexdigest()[:18]
            evidence_cache[ek]=evidence(Image.open(source_path).convert('RGB'),row,observed,detected,folder)
        r['source_visual_evidence']=evidence_cache[ek]
        path=output/'decisions'/(key.replace('/','__')+'.json');write(path,r)
        results.append({'logical_key':key,'no_body_consumer_candidate':observed['no_body_consumer_candidate'],'physical_key':r['actual_prepared_physical_key'],'page_id':row['page_id'],'strip_id':row['strip_id'],'decision_file':ref(path)})
    if freeze!=sha(__file__) or sha(MANIFEST)!=EXPECTED_SOURCE_MANIFEST_SHA:raise ValueError('Source protocol changed while planning')
    excluded=[r for r in results if r['no_body_consumer_candidate']]
    report={'status':'source_only_plan_complete_not_integrated_quality_or_cost_admission','protocol':ref(output/'protocol_before_decisions.json'),
        'source_manifest':ref(MANIFEST),'planner_source_sha256':freeze,'logical_V_units':len(results),'unique_source_PNG_SHA':len(cache),
        'candidate_excluded_logical_units':len(excluded),'candidate_excluded_unique_strips':len({(r['page_id'],r['strip_id']) for r in excluded}),
        'candidate_excluded_prepared_physical_keys':len({r['physical_key'] for r in excluded}),'decisions':results,
        'old_V_single_targets_or_predictions_or_references_read':False,'original_A_raw_read':False,'new_API_calls':0,
        'cold_cost_saving_CNY':None,'cost_scope':'consumer must reprice actual parent pack and remaining real-single key union; no tile-wise fee claim'}
    write(output/'plan.json',report);print(json.dumps({k:report[k] for k in ('status','logical_V_units','candidate_excluded_logical_units','candidate_excluded_unique_strips','candidate_excluded_prepared_physical_keys')},ensure_ascii=False));return report


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',default=str(OUT/'v1'));args=parser.parse_args();plan(args.output)
