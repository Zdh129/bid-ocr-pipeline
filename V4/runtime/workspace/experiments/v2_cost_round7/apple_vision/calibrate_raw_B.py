"""Empirical raw-frame convention from new nonsensitive four-rotation probe."""
from pathlib import Path
from statistics import median
import math
from paid_B_geometry import ROOT,BASE,read,write,sha,norm
OUT=BASE/'raw_B_geometry_v2'
PROBE=ROOT/'test_run/v2_cost_round7/geometry_probe'

def affine(angle,rw,rh,sw,sh):
    if angle==0:return [[sw/rw,0,0],[0,sh/rh,0],[0,0,1]]
    if angle==90:return [[0,sw/rh,0],[-sh/rw,0,sh],[0,0,1]]
    if angle==180:return [[-sw/rw,0,sw],[0,-sh/rh,sh],[0,0,1]]
    if angle==270:return [[0,-sw/rh,sw],[sh/rw,0,0],[0,0,1]]
    raise ValueError('unproven non-quarter angle')
def point(m,p):return [m[0][0]*p[0]+m[0][1]*p[1]+m[0][2],m[1][0]*p[0]+m[1][1]*p[1]+m[1][2]]
def polygon_box(poly):return [min(p[0] for p in poly),min(p[1] for p in poly),max(p[0] for p in poly),max(p[1] for p in poly)]
def box_points(b):return [[b[0],b[1]],[b[2],b[1]],[b[2],b[3]],[b[0],b[3]]]
def main():
    truth=read(PROBE/'source_truth_before_provider.json');actual=read(PROBE/'actual_raw.json');rows=[]
    for t,p in zip(truth,actual['pages']):
        rw,rh=p['meta']['page_width'],p['meta']['page_height'];sw,sh=t['image_size'];angle=p['meta']['page_angle']
        matches=[]
        for marker in t['upright_marker_boxes']:
            hits=[b for b in p['layouts'] if norm(b.get('text',''))==norm(marker['literal'])]
            assert len(hits)==1
            x,y,w,h=hits[0]['position'];rawbox=[x,y,x+w,y+h]
            predicted=polygon_box([point(affine(angle,rw,rh,sw,sh),v) for v in box_points(rawbox)])
            uw,uh=t['upright_size'];target=polygon_box([point(affine(t['rotation_PIL_positive_CCW'],uw,uh,sw,sh),v) for v in box_points(marker['bbox'])])
            pc=[(predicted[0]+predicted[2])/2,(predicted[1]+predicted[3])/2];tc=[(target[0]+target[2])/2,(target[1]+target[3])/2]
            error=math.dist(pc,tc)
            matches.append({'literal':marker['literal'],'raw_position':hits[0]['position'],'predicted_source_bbox':predicted,
                            'known_source_bbox':target,'center_error_px':error,'center_error_fraction_diagonal':error/math.hypot(sw,sh)})
        assert len(matches)==4 and max(m['center_error_fraction_diagonal'] for m in matches)<.01
        rows.append({'page':t['page'],'source_PIL_CCW_rotation':t['rotation_PIL_positive_CCW'],'returned_page_angle':angle,
                     'raw_frame':[rw,rh],'source_frame':[sw,sh],'affine_3x3':affine(angle,rw,rh,sw,sh),
                     'nonrepeated_literal_anchor_count':4,'anchors':matches,
                     'median_center_error_px':median(m['center_error_px'] for m in matches)})
    write(OUT/'synthetic_rotation_calibration.json',{
        'status':'empirically_validated_on_new_known_0_90_180_270_four_corner_probe',
        'provider_page_angle_semantics_observed':'Raw positions/meta are auto-uprighted frame; mapping to original submitted image applies positive CCW page_angle in top-left image coordinates, followed by dimension scale.',
        'validated_angles':[0,90,180,270],'unvalidated_angles':'all other values; no deskew/padding inference',
        'position_semantics':'actual [x,y,width,height] in raw meta page frame',
        'public_docs_position_and_angle_but_direction_not_stated':['https://ai.baidu.com/ai-doc/OCR/7mh8u7ruk','https://cloud.baidu.com/doc/qianfan-api/s/Nmwbqlpx5'],
        'source_truth':{'path':str(PROBE/'source_truth_before_provider.json'),'sha256':sha(PROBE/'source_truth_before_provider.json')},
        'actual_B_receipt':{'path':str(PROBE/'actual_raw.json'),'sha256':sha(PROBE/'actual_raw.json')},
        'probe_API_cost_CNY':.20,'probe_is_nonsensitive_generated_geometry_only':True,'study_human_gold_pages':0,
        'evidence':rows,'implementation_sha256':sha(__file__)})
    print([(r['returned_page_angle'],r['median_center_error_px']) for r in rows])
if __name__=='__main__':main()
