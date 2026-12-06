"""Source-PNG-only stamp proposal and lossless mosaic preparation; never APIs.

Proposals are unverified shapes, not stamp findings or verified transcriptions.
No B/Flash response, prediction, reference or quality list selects any source.
"""
from __future__ import annotations
import argparse,hashlib,json,math,os,socket,sys,time
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
os.environ['OMP_NUM_THREADS']='1';os.environ['OPENBLAS_NUM_THREADS']='1'
ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/stamp_roi_mosaic_v1'
SOURCE=ROOT/'test_run/v2_cost_round7/source_input_manifest.json'
RULES={'version':'source_PNG_colored_components_and_black_circles_v1','selection':'All same167 source PNGs, in frozen source-manifest order. No OCR text, old B/Flash seals, final predictions, quality/gold lists or page whitelist. Source pixels only.',
 'compute':'Single CPU process, cv2 threads1/OpenCL disabled, no OCR/model/GPU/network calls.',
 'color':'HSV red H0..13 or165..179 S>=45 V>=45; blue H90..135 S>=50 V>=35. Per-color binary closing at 0.02inch then dilation0.07inch, odd kernels. Keep connected components with >=32*(dpi/200)^2 original selected pixels and actual selected-pixel extent >=8*(dpi/200) each side.',
 'black_circles':'Detection-only gray preview maximum longedge1280; Hough dp1.2, minDist0.6*dpi*scale, param1=120,param2=34,minRadius0.15*dpi*scale,maxRadius1.2*dpi*scale. Accept candidate if >=18percent sampled ring dark(<110), >=8/16 sectors ring-covered and interior dark fraction>=.02. No text classifier.',
 'dedupe':'Deterministic connected union within same source: bbox IoU>=.15 or intersection/smaller_area>=.75; keep all raw proposal IDs and reasons. Expand union by0.08inch native pixels; record source-boundary clipping. No score ranking or topK/budget truncation.',
 'classification':'All proposals unverified; uncertain/colored-photo/oversize/blank/no-candidate sources and uncovered parts stay explicit review. Detector cannot prove stamp recall, black/gray non-circular or faint seals may be missed.',
 'crops':'Original RGB pixels only, integer source rectangle, no resize, enhancement or rotation. PNG save is lossless; verify exact decoded crop pixel bytes against original source subarray.',
 'packing':'Natural source/ROI order, maximum9 ROI per single physical PDF, variable-width3x3 grid, canvas<=4096x4096px, native pixels unchanged. Label24px and gutter16px are outside every ROI. Oversize retained unsubmitted with exact reason; never silently dropped for budget.',
 'PDF':'One RGB canvas image per physical PDF page, Flate lossless, page dimensions canvaspx*72/48pt. Embedded pixel SHA verified; PDF48dpi rendering basis explicit, actual provider response frame remains unknown until verified.',
 'ownership_after_actual_call':'Only actual paid B seal objects with finite verified-frame boxes wholly and uniquely inside one submitted ROI may support replacement. Multiple/partial/invalid/label/gutter/unowned output stays alternative/unknown. Original Flash seals and all179 receipts preserved. Never invent text or probabilities; unknown source frame stays unknown.',
 'fees':'Parent full179 cold2.775738 retained; every actual single-page mosaic PDF is whole.05CNY. No per-tile discount/cache/prorating. At most11 new mosaic pages stay under3.34CNY/167; report every ROI/page before root chooses paid execution.',
 'budget':'This script issues0 APIs. Research budget and target-cost approval remain root-managed.','human_gold_pages':0}
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text())
def ref(p):return {'path':str(Path(p).resolve()),'sha256':sha(p)}
def write(p,v):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x',encoding='utf8')as f:json.dump(v,f,ensure_ascii=False,indent=2)
def freeze():
 inputs=read(SOURCE)['pages'];assert len(inputs)==167
 write(OUT/'protocol_before_source_selection.json',{'created_utc':datetime.now(timezone.utc).isoformat(),'rules':RULES,'code_ref':ref(__file__),'source_manifest_ref':ref(SOURCE),'inputs':inputs,'paid_API_calls':0,'source_selection_reads_model_answers_or_gold':False})
def area(b):return max(0,b[2]-b[0])*max(0,b[3]-b[1])
def intersection(a,b):return area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])])
def dedupe(proposals,pad,w,h):
 parents=list(range(len(proposals)))
 def find(i):
  while parents[i]!=i:parents[i]=parents[parents[i]];i=parents[i]
  return i
 for i,a in enumerate(proposals):
  for j in range(i):
   b=proposals[j];x=intersection(a['bbox'],b['bbox']);small=min(area(a['bbox']),area(b['bbox']))
   if x and(x/(area(a['bbox'])+area(b['bbox'])-x)>=.15 or x/max(1,small)>=.75):parents[find(i)]=find(j)
 groups={}
 for i,p in enumerate(proposals):groups.setdefault(find(i),[]).append(p)
 output=[]
 for group in groups.values():
  b=[min(p['bbox'][0]for p in group)-pad,min(p['bbox'][1]for p in group)-pad,max(p['bbox'][2]for p in group)+pad,max(p['bbox'][3]for p in group)+pad];clipped=b[0]<0 or b[1]<0 or b[2]>w or b[3]>h;b=[max(0,b[0]),max(0,b[1]),min(w,b[2]),min(h,b[3])]
  output.append({'source_bbox_px':list(map(int,b)),'raw_proposal_ids':[p['proposal_id']for p in group],'proposal_kinds':sorted({p['kind']for p in group}),'source_boundary_clipped':clipped,'classification':'unverified_shape_candidate','requires_review':True})
 return sorted(output,key=lambda p:(p['source_bbox_px'][1],p['source_bbox_px'][0]))
def detect(rgb,dpi):
 import cv2,numpy as np
 h,w=rgb.shape[:2];hsv=cv2.cvtColor(rgb,cv2.COLOR_RGB2HSV);hue,sat,val=cv2.split(hsv);proposals=[];tiny=0
 def odd(x):return max(3,int(round(x))|1)
 close=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(odd(.02*dpi),)*2);dilate=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(odd(.07*dpi),)*2)
 masks={'red':(((hue<=13)|(hue>=165))&(sat>=45)&(val>=45)),'blue':((hue>=90)&(hue<=135)&(sat>=50)&(val>=35))}
 for color,mask in masks.items():
  binary=mask.astype('uint8')*255;joined=cv2.dilate(cv2.morphologyEx(binary,cv2.MORPH_CLOSE,close),dilate);n,labels,stats,centroids=cv2.connectedComponentsWithStats(joined,8)
  for ci in range(1,n):
   x,y,bw,bh,joinedarea=map(int,stats[ci]);ys,xs=np.nonzero(mask[y:y+bh,x:x+bw]&(labels[y:y+bh,x:x+bw]==ci))
   if len(xs)<32*(dpi/200)**2 or not len(xs):tiny+=1;continue
   box=[x+int(xs.min()),y+int(ys.min()),x+int(xs.max())+1,y+int(ys.max())+1]
   if min(box[2]-box[0],box[3]-box[1])<8*dpi/200:tiny+=1;continue
   proposals.append({'proposal_id':f'{color}_{ci:05d}','kind':color+'_connected_component','bbox':box,'selected_color_pixels':int(len(xs)),'colored_fraction_of_bbox':float(len(xs)/area(box))})
 # Resizing is detection-only. Every submitted crop below comes from native RGB.
 gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY);scale=min(1,1280/max(w,h));small=cv2.resize(gray,(int(round(w*scale)),int(round(h*scale))),interpolation=cv2.INTER_AREA)if scale<1 else gray
 circles=cv2.HoughCircles(cv2.medianBlur(small,5),cv2.HOUGH_GRADIENT,dp=1.2,minDist=max(12,.6*dpi*scale),param1=120,param2=34,minRadius=max(6,int(.15*dpi*scale)),maxRadius=max(7,int(1.2*dpi*scale)))
 if circles is not None:
  for i,(cx,cy,radius)in enumerate(circles[0]):
   hits=[];sectors=[]
   for sector in range(16):
    sectorhits=[]
    for a in np.linspace(sector*2*math.pi/16,(sector+1)*2*math.pi/16,12,endpoint=False):
     values=[]
     for dr in[-2,-1,0,1,2]:
      xx=int(round(cx+(radius+dr)*math.cos(a)));yy=int(round(cy+(radius+dr)*math.sin(a)))
      if 0<=xx<small.shape[1]and 0<=yy<small.shape[0]:values.append(small[yy,xx]<110)
     sectorhits.append(any(values))
    sectors.append(sum(sectorhits)/len(sectorhits));hits+=sectorhits
   x0=max(0,int(cx-radius*.65));x1=min(small.shape[1],int(cx+radius*.65));y0=max(0,int(cy-radius*.65));y1=min(small.shape[0],int(cy+radius*.65));inner=small[y0:y1,x0:x1];ink=float((inner<110).mean())if inner.size else 0
   if sum(hits)/len(hits)<.18 or sum(x>=.18 for x in sectors)<8 or ink<.02:continue
   box=[max(0,int(math.floor((cx-radius)/scale))),max(0,int(math.floor((cy-radius)/scale))),min(w,int(math.ceil((cx+radius)/scale))),min(h,int(math.ceil((cy+radius)/scale)))]
   proposals.append({'proposal_id':f'black_circle_{i:05d}','kind':'black_circle','bbox':box,'ring_dark_fraction':sum(hits)/len(hits),'covered_ring_sectors':sum(x>=.18 for x in sectors),'interior_dark_fraction':ink,'detection_preview_scale':scale})
 return proposals,{'tiny_color_components_below_frozen_noise_floor':tiny,'analysis_preview_scale':scale,'black_circle_Hough_proposals_before_ring_validation':int(circles.shape[1])if circles is not None else 0}
def layout(rois):
 widths=[0]*3;heights=[0]*3
 for i,r in enumerate(rois):
  b=r['source_bbox_px'];widths[i%3]=max(widths[i%3],b[2]-b[0]+32);heights[i//3]=max(heights[i//3],b[3]-b[1]+56)
 return widths,heights,sum(widths),sum(heights)
def run():
 import cv2,numpy as np
 from PIL import Image,ImageDraw
 from reportlab.pdfgen.canvas import Canvas
 from reportlab.lib.utils import ImageReader
 from pypdf import PdfReader
 cv2.setNumThreads(1);cv2.ocl.setUseOpenCL(False)
 socket.create_connection=lambda*a,**k:(_ for _ in()).throw(RuntimeError('Offline preparation; no network'))
 frozen=read(OUT/'protocol_before_source_selection.json');assert frozen['rules']==RULES
 for key in ['code_ref','source_manifest_ref']:
  x=frozen[key];assert sha(x['path'])==x['sha256']
 start=time.perf_counter();access=[]
 def audit(event,args):
  if event=='open'and args and isinstance(args[0],str):access.append({'path':str(Path(args[0]).absolute()),'mode':args[1]})
 sys.addaudithook(audit);allroi=[];pages=[]
 for source in frozen['inputs']:
  assert sha(source['image_path'])==source['image_sha256'];image=Image.open(source['image_path']).convert('RGB');rgb=np.asarray(image);h,w=rgb.shape[:2];dpi=source.get('raster_dpi')or 200;raw,details=detect(rgb,dpi);rois=dedupe(raw,int(round(.08*dpi)),w,h)
  for i,r in enumerate(rois):
   r.update({'roi_id':source['page_id']+f'_ROI{i+1:03d}','page_id':source['page_id'],'cohort':source['cohort'],'source_path':source['source_path'],'source_sha256':source['source_sha256'],'original_page_number':source['original_page_number'],'source_image_path':source['image_path'],'source_image_sha256':source['image_sha256']});b=r['source_bbox_px'];crop=image.crop(b);cp=OUT/'native_crops'/f'{r["roi_id"]}.png';cp.parent.mkdir(parents=True,exist_ok=True);crop.save(cp,format='PNG');assert np.array_equal(np.asarray(Image.open(cp)),rgb[b[1]:b[3],b[0]:b[2]]);r.update({'crop_ref':ref(cp),'crop_rgb_pixel_sha256':hashlib.sha256(crop.tobytes()).hexdigest(),'crop_px':[crop.width,crop.height],'packing_status':'pending'});allroi.append(r)
  pages.append({'page_id':source['page_id'],'cohort':source['cohort'],'source_image_sha256':source['image_sha256'],'raw_proposals':raw,'dedup_ROI_ids':[r['roi_id']for r in rois],'details':details,'review_status':'unreviewed_candidates'if rois else'no_candidate_does_not_prove_no_stamp','source_stamp_scope_complete':False});print(json.dumps({'pages':len(pages),'page_id':source['page_id'],'raw_proposals':len(raw),'dedup_ROIs':len(rois)},ensure_ascii=False),flush=True)
 # Lock all source-only selection before any packing decision, independent of fees.
 write(OUT/'source_only_selection_before_packing.json',{'pages':pages,'ROIs':allroi,'rules_ref':ref(OUT/'protocol_before_source_selection.json'),'selection_complete':True,'paid_API_calls':0})
 batches=[];current=[];oversize=[]
 for roi in allroi:
  _,_,w,h=layout([roi])
  if w>4096 or h>4096:roi['packing_status']='oversize_retained_review_not_submitted';oversize.append(roi['roi_id']);continue
  _,_,w,h=layout(current+[roi])if len(current)<9 else([],[],4097,4097)
  if current and(w>4096 or h>4096):batches.append(current);current=[]
  current.append(roi)
 if current:batches.append(current)
 physical=[]
 for bi,batch in enumerate(batches):
  cw,rh,w,h=layout(batch);canvas=Image.new('RGB',(w,h),'white');draw=ImageDraw.Draw(canvas);mapping=[]
  for i,roi in enumerate(batch):
   x=sum(cw[:i%3])+16;y=sum(rh[:i//3])+40;crop=Image.open(roi['crop_ref']['path']).convert('RGB');canvas.paste(crop,(x,y));draw.text((x,y-24),roi['roi_id'],fill='black');b=roi['source_bbox_px'];box=[x,y,x+crop.width,y+crop.height];assert np.array_equal(np.asarray(canvas)[y:y+crop.height,x:x+crop.width],np.asarray(crop));roi['packing_status']='scheduled_native_pixels_in_single_page_mosaic';mapping.append({'roi_id':roi['roi_id'],'source_page_id':roi['page_id'],'source_image_sha256':roi['source_image_sha256'],'source_original_page':roi['original_page_number'],'source_bbox_px':b,'canvas_bbox_px':box,'label_bbox_px':[x,y-24,x+crop.width,y],'source_to_canvas_translation_px':[x-b[0],y-b[1]],'canvas_to_source_translation_px':[b[0]-x,b[1]-y],'crop_rgb_pixel_sha256':roi['crop_rgb_pixel_sha256']})
  png=OUT/'mosaics'/f'mosaic_{bi+1:03d}.png';png.parent.mkdir(parents=True,exist_ok=True);canvas.save(png,format='PNG');pdf=png.with_suffix('.pdf');points=[w*72/48,h*72/48];c=Canvas(str(pdf),pagesize=points,pageCompression=1);c.drawImage(ImageReader(canvas),0,0,width=points[0],height=points[1]);c.showPage();c.save();reader=PdfReader(pdf);assert len(reader.pages)==1;embedded=list(reader.pages[0].images);assert len(embedded)==1;assert embedded[0].image.convert('RGB').tobytes()==canvas.tobytes();assert tuple(map(float,reader.pages[0].mediabox[2:]))==tuple(points)
  for a in mapping:
   for z in mapping:
    if a is not z:assert intersection(a['canvas_bbox_px'],z['canvas_bbox_px'])==0
  physical.append({'request_id':f'R7_SOURCE_STAMP_MOSAIC_{bi+1:03d}','endpoint':'docparser_standard','pdf_path':str(pdf),'input_sha256':sha(pdf),'input_bytes':pdf.stat().st_size,'png_ref':ref(png),'png_bytes':png.stat().st_size,'canvas_px':[w,h],'PDF_page_points':points,'PDF_render_reference_dpi':48,'physical_submitted_PDF_pages':1,'modeled_fee_CNY':'.05','native_ROI_count':len(mapping),'mappings':mapping,'actual_provider_response_frame':'unknown_until_actual_response_metadata_verified','new_API_calls':0})
 write(OUT/'physical_mosaic_plan.json',{'requests':physical,'ROIs':allroi,'oversize_review_ROI_ids':oversize,'paid_execution_authorized_by_this_preparation':False,'required_actual_request_params':'Root must bind frozen official standard-parser params and unique canonical physical key before any call. No API performed here.','parent179_cold_CNY':'2.775738','base_receipts_count':179,'preserve_all_parent_attempts':True})
 write(OUT/'source_selection_open_log.json',access);cost=Decimal(len(physical))*Decimal('.05');total=Decimal('2.775738')+cost
 summary={'status':'source_only_ROI_and_lossless_mosaic_prepared_no_API','pages':len(pages),'pages_with_proposals':sum(bool(p['dedup_ROI_ids'])for p in pages),'raw_proposals':sum(len(p['raw_proposals'])for p in pages),'dedup_ROIs':len(allroi),'scheduled_ROIs':sum(len(r['mappings'])for r in physical),'review_only_oversize_ROIs':len(oversize),'all_ROIs_unreviewed':True,'no_candidate_page_count':sum(not p['dedup_ROI_ids']for p in pages),'physical_PDF_pages':len(physical),'proposed_additional_API_CNY':str(cost),'parent179_API_CNY':'2.775738','proposed_fullcold_API_CNY':str(total),'target20per1000_for167_CNY':'3.34','incremental_target_allowance_CNY':'.564262','within_target_API_cost':total<=Decimal('3.34'),'all167_stamp_scope_verified':False,'uncertain_or_uncovered_scope_requires_review':True,'no_budget_topK_or_ROI_drop':True,'new_API_calls':0,'source_only_prepare_wall_seconds':time.perf_counter()-start,'local_compute_CNY':None,'human_review_CNY':None,'protocol_ref':ref(OUT/'protocol_before_source_selection.json'),'selection_ref':ref(OUT/'source_only_selection_before_packing.json'),'physical_plan_ref':ref(OUT/'physical_mosaic_plan.json'),'access_log_ref':ref(OUT/'source_selection_open_log.json'),'source_only_code_unchanged':sha(__file__)==frozen['code_ref']['sha256']}
 write(OUT/'preparation_summary.json',summary);print(json.dumps(summary,ensure_ascii=False),flush=True)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);a=p.parse_args();freeze()if a.action=='freeze'else run()
