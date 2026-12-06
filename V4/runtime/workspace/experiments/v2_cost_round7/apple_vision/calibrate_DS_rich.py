"""Check actual already-paid synthetic DS rich boxes in original source frame.

Missing synthetic corner text is reported, never filled from known truth.
"""
from datetime import datetime,timezone
import json,math,re
from statistics import median
from paid_B_geometry import BASE,ROOT,read,write,sha
from calibrate_raw_B import affine,point,polygon_box,box_points

def main():
    ledger=read(ROOT/'test_run/collection/ledger.json')['requests']
    key=next(k for k,v in ledger.items() if 'R7_DS_SYNTHETIC_ONLY_rich_layout_recognition' in v.get('request_ids',[]))
    rp=ROOT/'test_run/collection/responses'/f'{key}.json';response=read(rp)['response']
    truthpath=ROOT/'test_run/v2_cost_round7/geometry_probe/source_truth_before_provider.json';truth=read(truthpath)
    pattern=re.compile(r'<[｜|]ref[｜|]>(.*?)<[｜|]/ref[｜|]>\s*<[｜|]box[｜|]>(.*?)<[｜|]/box[｜|]>(.*?)(?=<[｜|]ref[｜|]>|$)',re.S)
    rows=[];total=0;missing=[]
    for t,page in zip(truth,response['pages']):
        sw,sh=t['image_size'];uw,uh=t['upright_size'];anchors=[]
        regions=[(m.group(1),json.loads(m.group(2)),m.group(3).strip()) for m in pattern.finditer(page['text'])]
        for marker in t['upright_marker_boxes']:
            hits=[r for r in regions if r[2].strip()==marker['literal']]
            if not hits:
                missing.append({'page':t['page'],'source_CCW_rotation':t['rotation_PIL_positive_CCW'],'missing_literal':marker['literal'],'provider_finish_reason':page['finish_reason']});continue
            assert len(hits)==1
            b=hits[0][1][0];pred=[b[0]*sw/1000,b[1]*sh/1000,b[2]*sw/1000,b[3]*sh/1000]
            known=polygon_box([point(affine(t['rotation_PIL_positive_CCW'],uw,uh,sw,sh),p) for p in box_points(marker['bbox'])])
            err=math.dist([(pred[0]+pred[2])/2,(pred[1]+pred[3])/2],[(known[0]+known[2])/2,(known[1]+known[3])/2])
            assert err/math.hypot(sw,sh)<.01
            anchors.append({'literal':marker['literal'],'provider_label':hits[0][0],'normalized_box_0_1000':b,
                            'predicted_source_bbox':pred,'known_source_bbox':known,'center_error_px':err,'center_error_fraction_diagonal':err/math.hypot(sw,sh)})
        total+=len(anchors)
        rows.append({'page':t['page'],'source_CCW_rotation':t['rotation_PIL_positive_CCW'],'source_size':[sw,sh],
                     'corner_anchors_present':len(anchors),'anchors':anchors,'median_center_error_px':median(a['center_error_px'] for a in anchors) if anchors else None})
    write(BASE/'deepseek_B_fusion/synthetic_rich_coordinate_calibration.json',{
        'checked_utc':datetime.now(timezone.utc).isoformat(),'status':'observed_on_actual_same_four_rotation_synthetic_PDF',
        'provider':'DeepSeek official OCR rich_layout_recognition',
        'semantics_observed':'0..1000 boxes are original submitted source top-left x0,y0,x1,y1. No B-style page_angle inverse should be applied to DS boxes.',
        'actual_receipt_ref':{'path':str(rp),'sha256':sha(rp),'physical_key':key},
        'known_synthetic_truth_ref':{'path':str(truthpath),'sha256':sha(truthpath)},
        'pages':rows,'anchors_present':total,'known_corner_count':16,'missing_known_corners':missing,
        'all_present_anchor_centers_within_1percent_diagonal':True,
        'complete_synthetic_text_recognition':not missing,
        'limitation':'180-degree synthetic page omitted both original TOP corner markers despite finish_reason stop. Source gaps remain possible and may be shared across OCR routes.',
        'real_material_alignment_without_source_crosscheck':'unknown','new_API_calls':0,'real_material_human_gold_pages':0,
        'implementation_sha256':sha(__file__)})
    print({'present_corner_anchors':total,'missing':missing,'median_center_error_px_by_rotation':[(r['source_CCW_rotation'],r['median_center_error_px']) for r in rows]})
if __name__=='__main__':main()
