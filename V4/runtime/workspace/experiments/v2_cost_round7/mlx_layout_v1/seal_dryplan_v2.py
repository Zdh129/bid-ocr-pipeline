"""Source-only plans, unchanged packing, all uncertainty retained; no APIs."""
import hashlib,importlib.util,json,math,time
from collections import Counter
from decimal import Decimal
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'test_run/v2_cost_round7/mlx_layout_v1'
OUT=BASE/'seal_dryplan_v2'
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    import numpy as np
    proto=read(OUT/'protocol_before_selection.json');assert sha(__file__)==proto['code_sha256']
    summary=read(BASE/'full_v1/layout_summary.json');assert summary['pages']==167
    helper=ROOT/'experiments/v2_cost_round7/rapid_hybrid/stamp_roi_mosaic.py';assert sha(helper)==proto['packing_helper_sha256']
    spec=importlib.util.spec_from_file_location('frozen_stamp_packing',helper);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    pages=read(ROOT/'test_run/v2_cost_round7/source_input_manifest.json')['pages'];oldpath=ROOT/'test_run/v2_cost_round7/rapid_hybrid/stamp_roi_mosaic_v1/source_only_selection_before_packing.json';assert sha(oldpath)==proto['existing_color_selection_sha256'];old=read(oldpath);oldby={p['page_id']:[] for p in pages}
    for o in old['ROIs']:oldby[o['page_id']].append(o)
    plans={k:[] for k in ['native_threshold','all_argmax_or_threshold','retain_previous_source_ROIs_union']};pagechecks=[];raw_count=Counter()
    for s in pages:
        pid=s['page_id'];p=BASE/'full_v1/layout_raw'/f'{pid}.json';r=read(p);assert r['source']==s and sha(r['raw_tensor_ref']['path'])==r['raw_tensor_ref']['sha256'];W=r['source_frame']['width'];H=r['source_frame']['height']
        with np.load(r['raw_tensor_ref']['path']) as z:logits=z['logits'][0];boxes=z['pred_boxes'][0]
        score=1/(1+np.exp(-logits));top=score.argmax(axis=-1);mx=score.max(axis=-1)
        ids={'native_threshold':[int(q) for q in np.nonzero((top==20)&(mx>.5))[0]],'all_argmax_or_threshold':[int(q) for q in np.nonzero((top==20)|(score[:,20]>.5))[0]]}
        for variant,qi in ids.items():
            proposals=[]
            for q in qi:
                cx,cy,w,h=map(float,boxes[q]);fb=[(cx-w/2)*W,(cy-h/2)*H,(cx+w/2)*W,(cy+h/2)*H]
                proposals.append({'proposal_id':pid+f'_q{q:03d}','kind':'PP_class20_argmax_or_probability','bbox':[math.floor(fb[0]),math.floor(fb[1]),math.ceil(fb[2]),math.ceil(fb[3])],
                                   'actual_float_bbox_original_px':fb,'actual_class20_sigmoid':float(score[q,20]),'actual_argmax_class':int(top[q]),'raw_tensor_ref':r['raw_tensor_ref'],'model_geometry_clipped':False})
            rois=m.dedupe(proposals,round(.08*(s['raster_dpi'] or 200)),W,H)
            for i,o in enumerate(rois):o.update({'roi_id':pid+f'_{variant}_{i:03d}','page_id':pid,'source_image_path':s['image_path'],'source_image_sha256':s['image_sha256'],
                'original_page_number':s['original_page_number'],'crop_contract':'Integer floor/ceil raw prediction union plus fixed16px at200dpi; physical source intersection only, original model geometry unchanged/unverified',
                'source_geometry_verified':False})
            plans[variant]+=rois;raw_count[variant]+=len(qi)
            if variant=='all_argmax_or_threshold':
                unionprops=[{'proposal_id':pid+'_prior_'+o['roi_id'],'kind':'previous_source_color_Hough_ROI','bbox':o['source_bbox_px']} for o in oldby[pid]]+[
                    {'proposal_id':pid+'_pp_'+o['roi_id'],'kind':'new_PP_source_ROI','bbox':o['source_bbox_px']} for o in rois]
                unions=m.dedupe(unionprops,0,W,H)
                for i,o in enumerate(unions):o.update({'roi_id':pid+f'_safe_union_{i:03d}','page_id':pid,'source_image_path':s['image_path'],'source_image_sha256':s['image_sha256'],'original_page_number':s['original_page_number'],'crop_contract':'Geometric union preserves every previous color/Hough and PP source crop pixel; no evidence of stamp recall','source_geometry_verified':False})
                assert sum(len(o['raw_proposal_ids']) for o in unions)==len(unionprops)
                plans['retain_previous_source_ROIs_union']+=unions
        pagechecks.append({'page_id':pid,'native_seal_queries':len(ids['native_threshold']),'all_argmax_or_threshold_seal_queries':len(ids['all_argmax_or_threshold']),
                           'prior_color_ROIs':len(oldby[pid]),'no_detection_does_not_prove_no_seal':True,'all_stamp_scope_verified':False})
    reports=[]
    for name,rois in plans.items():
        batches=[];cur=[];oversize=[]
        for o in rois:
            _,_,w,h=m.layout([o])
            if w>4096 or h>4096:oversize.append(o);continue
            _,_,w,h=m.layout(cur+[o]) if len(cur)<9 else (None,None,4097,4097)
            if cur and (w>4096 or h>4096):batches.append(cur);cur=[]
            cur.append(o)
        if cur:batches.append(cur)
        physical=[]
        for i,batch in enumerate(batches):
            cw,rh,w,h=m.layout(batch);mapping=[]
            for j,o in enumerate(batch):
                x=sum(cw[:j%3])+16;y=sum(rh[:j//3])+40;b=o['source_bbox_px'];mapping.append({'roi_id':o['roi_id'],'page_id':o['page_id'],'source_image_sha256':o['source_image_sha256'],'source_bbox_px':b,'canvas_bbox_px':[x,y,x+b[2]-b[0],y+b[3]-b[1]],'source_to_canvas_translation_px':[x-b[0],y-b[1]]})
            physical.append({'index':i+1,'canvas_px':[w,h],'PDF_page_points':[w*72/48,h*72/48],'ROI_mappings':mapping,'modeled_parser_fee_CNY':'.05','materialized':False,'paid_request_made':False})
        extra=Decimal('.05')*len(physical);total=Decimal('2.775738')+extra
        rep={'variant':name,'ROIs':rois,'all_ROIs_retained_count':len(rois),'raw_PP_query_candidates':raw_count.get(name),'physical_canvas_plan':physical,'oversize_retained_review_not_submitted':oversize,
             'physical_pages_scheduled':len(physical),'oversize_unknown_count':len(oversize),'proposed_scheduled_extra_API_CNY':str(extra),'parent179_API_CNY':'2.775738','proposed_scheduled_parent_plus_API_CNY':str(total),
             'scheduled_component_within_target3_34':total<=Decimal('3.34'),'complete_cost_known':not bool(oversize),'all167_seal_scope_verified':False,'complete_route_within_target_established':False,
             'no_candidate_or_unknown_pages':pagechecks,'no_ROI_budget_topK_drop':True,'new_API_calls':0,'plan_only_no_pixels_or_PDF_render_claimed':True}
        with (OUT/(name+'.json')).open('x',encoding='utf8') as f:json.dump(rep,f,ensure_ascii=False,indent=2)
        reports.append({k:v for k,v in rep.items() if k not in {'ROIs','physical_canvas_plan','oversize_retained_review_not_submitted','no_candidate_or_unknown_pages'}})
    with (OUT/'summary.json').open('x',encoding='utf8') as f:json.dump({'status':'three_frozen_source_only_dryplans_no_API','pages':167,'reports':reports,'source_seal_recall_unknown':True,'model_seal_text_recognition':False},f,ensure_ascii=False,indent=2)
    print(json.dumps(reports,ensure_ascii=False))
if __name__=='__main__':main()
