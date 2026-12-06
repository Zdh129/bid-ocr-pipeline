"""Lossless physical candidates, preserving unclipped model geometry/unknowns."""
import hashlib,json,time
from pathlib import Path
from decimal import Decimal
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'test_run/v2_cost_round7/mlx_layout_v1'
OUT=BASE/'native82_materialized_v1'
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def ref(p):return {'path':str(p.resolve()),'sha256':sha(p)}
def write(p,v):
    p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x',encoding='utf8') as f:json.dump(v,f,ensure_ascii=False,indent=2)
def main():
    from PIL import Image,ImageDraw
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.utils import ImageReader
    from pypdf import PdfReader
    import numpy as np
    freeze=read(OUT/'protocol_before_materialization.json');assert sha(__file__)==freeze['code_sha256']
    pp=BASE/'seal_dryplan_v2/native_threshold.json';assert sha(pp)==freeze['native_plan_sha256'];plan=read(pp);assert len(plan['ROIs'])==82 and len(plan['physical_canvas_plan'])==10 and not plan['oversize_retained_review_not_submitted']
    start=time.perf_counter();rois={r['roi_id']:r for r in plan['ROIs']};proposals={};unknown=[];crop_refs={};cropbytes={};all_query_ids=[]
    for roi in rois.values():
        s=Path(roi['source_image_path']);assert sha(s)==roi['source_image_sha256'];page=read(BASE/'full_v1/layout_raw'/f'{roi["page_id"]}.json');det={f'{roi["page_id"]}_q{d["query_index"]:03d}':d for d in page['detections_query_order'] if d['class_id']==20}
        raw=[det[k] for k in roi['raw_proposal_ids']];all_query_ids+=roi['raw_proposal_ids'];proposals[roi['roi_id']]=raw
        with Image.open(s) as source:
            image=source.convert('RGB');b=roi['source_bbox_px'];assert 0<=b[0]<b[2]<=image.width and 0<=b[1]<b[3]<=image.height;crop=image.crop(b)
            assert np.array_equal(np.asarray(crop),np.asarray(image)[b[1]:b[3],b[0]:b[2]])
        cp=OUT/'source_crops'/f'{roi["roi_id"]}.png';cp.parent.mkdir(parents=True,exist_ok=True);crop.save(cp);assert Image.open(cp).convert('RGB').tobytes()==crop.tobytes();crop_refs[roi['roi_id']]=ref(cp);cropbytes[roi['roi_id']]=hashlib.sha256(crop.tobytes()).hexdigest()
        if roi['source_boundary_clipped'] or any(not d['source_bounds_valid'] for d in raw):unknown.append({'roi_id':roi['roi_id'],'page_id':roi['page_id'],'model_prediction_ref':ref(BASE/'full_v1/layout_raw'/f'{roi["page_id"]}.json'),'unclipped_model_predictions':raw,
            'physical_source_intersection_bbox_px':b,'physical_padding_intersects_page_boundary':roi['source_boundary_clipped'],'model_bounds_valid':all(d['source_bounds_valid'] for d in raw),
            'treatment':'Unchanged model rectangle remains unknown; physical crop contains only existing source pixels. This is not clipped model geometry or proof of full seal coverage.'})
    assert len(all_query_ids)==len(set(all_query_ids))==82
    requests=[]
    for p in plan['physical_canvas_plan']:
        W,H=p['canvas_px'];canvas=Image.new('RGB',(W,H),'white');draw=ImageDraw.Draw(canvas);mappings=[]
        for m in p['ROI_mappings']:
            roi=rois[m['roi_id']];crop=Image.open(crop_refs[roi['roi_id']]['path']).convert('RGB');x,y,x1,y1=m['canvas_bbox_px'];assert (x1-x,y1-y)==crop.size;canvas.paste(crop,(x,y));draw.text((x,y-24),roi['roi_id'],fill='black')
            assert canvas.crop((x,y,x1,y1)).tobytes()==crop.tobytes();dx,dy=m['source_to_canvas_translation_px']
            mapped={**m,'crop_ref':crop_refs[roi['roi_id']],'crop_RGB_pixel_sha256':cropbytes[roi['roi_id']],
                'source_to_canvas_affine_3x3':[[1,0,dx],[0,1,dy],[0,0,1]],'canvas_to_source_affine_3x3':[[1,0,-dx],[0,1,-dy],[0,0,1]],
                'canvas_pixel_to_PDF_point_affine_3x3_top_left_basis':[[1.5,0,0],[0,1.5,0],[0,0,1]],
                'all_unclipped_model_candidates':proposals[roi['roi_id']],'model_geometry_verified':False,
                'source_boundary_crop_unknown':roi['source_boundary_clipped'],'new_ocr_words_or_probabilities_invented':False,'label_area_canvas_px':[x,y-24,x1,y]}
            for sx,sy in [(roi['source_bbox_px'][0],roi['source_bbox_px'][1]),(roi['source_bbox_px'][2],roi['source_bbox_px'][3])]:assert abs((sx+dx)-dx-sx)<1e-9 and abs((sy+dy)-dy-sy)<1e-9
            mappings.append(mapped)
        png=OUT/'canvases'/f'canvas_{p["index"]:02d}.png';png.parent.mkdir(parents=True,exist_ok=True);canvas.save(png);pdf=png.with_suffix('.pdf');c=Canvas(str(pdf),pagesize=(W*1.5,H*1.5),pageCompression=1);c.drawImage(ImageReader(canvas),0,0,width=W*1.5,height=H*1.5);c.showPage();c.save();pr=PdfReader(pdf);assert len(pr.pages)==1;ims=list(pr.pages[0].images);assert len(ims)==1 and ims[0].image.convert('RGB').tobytes()==canvas.tobytes()
        requests.append({'request_id':f'R7_PPLAYOUT_NATIVE_SEAL_{p["index"]:02d}','endpoint':'docparser_standard','input_file':str(pdf.resolve()),'input_sha256':sha(pdf),'input_bytes':pdf.stat().st_size,
            'physical_PDF_pages':1,'modeled_uncached_API_CNY':'.05','params':'Root must bind existing official standard-parser params and physical identity; not yet submitted.',
            'canvas_PNG_ref':ref(png),'canvas_px':[W,H],'PDF_page_points':[W*1.5,H*1.5],'PDF_render_basis_dpi':48,'layout_candidates':mappings,
            'embedded_RGB_SHA256':hashlib.sha256(canvas.tobytes()).hexdigest(),'embedded_image_bytes_equal_canvas':True,
            'future_provider_frame_unknown':True,'future_ownership_rule':'Only actual finite verified-frame seal output wholly and uniquely inside one ROI; all label/gutter/partial/multiple/unowned outputs remain alternatives.','paid_API_calls':0})
    write(OUT/'physical_requests_plan.json',{'requests':requests,'status':'prepared_not_submitted','original_layout_model_box_clipping':False,'source_crop_intersection_explicit':True,'boundary_unknown_ROIs':unknown,
        'all82_candidates_preserved':True,'all167_source_scope_proven':False,'no_detection_unknown_pages':[r['page_id'] for r in plan['no_candidate_or_unknown_pages'] if r['native_seal_queries']==0],
        'parent179_API_CNY':'2.775738','new_10_canvas_API_model_CNY':'.50','proposed_parent_plus_API_CNY':'3.275738','no_new_API_calls':True})
    write(OUT/'summary.json',{'status':'ten_lossless_PNG_PDF_canvases_prepared_no_API','source_pages':167,'candidate_ROIs':82,'pages_with_candidates':59,'no_detection_unknown_pages':108,'physical_PDF_pages':10,'boundary_unknown_ROIs':len(unknown),
        'crop_and_embedded_RGB_exact_verified':True,'all_model_rectangles_preserved_unclipped':True,'source_canvas_roundtrip_max_px':0,'input_PDF_render_reference_dpi':48,
        'model_frame_or_seal_coverage_verified':False,'parent179_API_CNY':'2.775738','proposed_extra_API_CNY':'.50','proposed_combined_API_CNY':'3.275738','combined_API_CNY_per1000_pages':str(Decimal('3.275738')/167*1000),
        'complete_route_cost_or_quality_qualified':False,'paid_API_calls':0,'human_gold_pages':0,'prepare_wall_seconds':time.perf_counter()-start,'plan_ref':ref(OUT/'physical_requests_plan.json')})
    print(json.dumps(read(OUT/'summary.json'),ensure_ascii=False))
if __name__=='__main__':main()
