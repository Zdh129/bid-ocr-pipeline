"""Source-only two-crop supplement for actual DS finish_reason=length pages.

Preparation only. No API, ledger lock, retries, paid outputs or gold lookups.
One physical PDF page per crop; original PNG pixels cropped without resizing.
"""
from collections import Counter
from datetime import datetime,timezone
from decimal import Decimal
from io import BytesIO
import argparse,hashlib,json
from pathlib import Path
import sys

from PIL import Image
from pypdf import PdfReader
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader

Image.MAX_IMAGE_PIXELS=None
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'test_run/v2_cost_round7/apple_vision'
OUT=BASE/'deepseek_truncation_fallback_v1'
PARENT=ROOT/'test_run/v2_cost_round7/deepseek/ocr_small_v1'
COMMON=ROOT/'test_run/v2_cost_round7/source_input_manifest.json'
PURPOSES={'rich_layout_recognition':'rich','text_recognition':'text'}
RULES={
    'version':'DS_actual_length_two_original_pixel_crops_v1',
    'trigger':'Only actual parent provider_finish_reason exactly length; no gold, confidence, IDs, characters or CER used to choose pages.',
    'split':'mid=floor(original_height/2); top=[0,0,W,mid+64], bottom=[0,mid-64,W,H]; original-pixel overlap exactly128.',
    'source':'Original canonical PNG to RGB then integer-pixel crop; no resizing, deskew, interpolation or prior JPEG recompression.',
    'encoding':'JPEG quality95 optimize=True, original cropped pixel dimensions retained; lossy/color-mode conversion explicitly recorded.',
    'PDF':'Exactly one physical page/crop, original parent point-per-source-pixel X/Y scale retained; rotation0; embedded JPEG bytes verified identical.',
    'compatibility':'Do not silently lower JPEG quality or resize to meet8MiB. Oversize inputs are reported for root dispatch decision.',
    'parent_cost':'All original167 physical-page fees per purpose remain. Supplements add full physical crop page fees, not partial region discounts.',
    'collector':'Root alone dispatches official collector/shared ledger. This script makes zero API calls and does not touch ledger state.',
    'merge_inputs':'Keep original parent observation and every actual crop response, including failed/missing/truncated views.',
    'coordinates':'Rich normalized crop boxes map by crop_pixel_scale plus original integer offset. Crop viewport is not word/cell bbox.',
    'dedup':'Different observations only, exact nonempty Unicode visible literal, equal provider label, all actual source boxes center in common view overlap and bbox IoU>=0.7. Table additionally requires identical raw_content; keep earliest parent/top/bottom observation.',
    'partial_or_table':'Never splice partial strings or concatenate separate cross-crop HTML grids. Retain mismatched/overlapping alternatives and table fragments separately with review flags.',
    'no_box_text':'Text-purpose has no genuine OCR bbox: do not infer one from viewport, and do not text-only deduplicate. All unknown duplicates remain.',
    'order':'Rich boxed retained regions source y/x then view/region order; unboxed observations retained separately in view order. No gold-guided sort.',
    'coverage':'Always full167 source denominator. Parent finish length remains explicit even when all supplemental crops finish stop; no complete-source-text claim.',
    'new_API_calls':0,'human_gold_pages':0,'reference_reads':False,
}
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def value_sha(v):return hashlib.sha256(json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def write(p,v):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x',encoding='utf8') as f:json.dump(v,f,ensure_ascii=False,indent=2)
def rows(p):return [json.loads(l) for l in Path(p).read_text().splitlines() if l]

def freeze():
    files={str(Path(__file__).resolve()):sha(__file__),str(Path(__file__).with_name('merge_DS_truncation.py')):sha(Path(__file__).with_name('merge_DS_truncation.py')),str(COMMON):sha(COMMON)}
    selections={}
    for purpose,short in PURPOSES.items():
        candidate=PARENT/f'observations_{short}_full/candidate.jsonl';plan=PARENT/f'plan_{purpose}.json'
        files[str(candidate)]=sha(candidate);files[str(plan)]=sha(plan)
        rr=rows(candidate);assert len(rr)==len({r['page_id'] for r in rr})==167
        selections[purpose]=[{'page_id':r['page_id'],'cohort':r['cohort'],'provider_finish_reason':r['provider_finish_reason']} for r in rr if r['provider_finish_reason']=='length']
    write(OUT/'rules_before_preparation_and_provider.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'rules':RULES,'files_sha256':files,
          'selection':selections,'runtime_python':sys.executable,'parent_quality_scores_read':False,
          'crop_outputs_are_not_actual_OCR_responses':True})
    print({p:len(v) for p,v in selections.items()})

def parent_transforms(purpose):
    result={}
    for request in read(PARENT/f'plan_{purpose}.json')['requests']:
        for t in request['source_page_transforms']:
            result[t['page_id']]={'transform':t,'parent_input_file':request['input_file'],'parent_input_sha256':request['input_sha256'],'parent_request_id':request['request_id']}
    return result

def prepare():
    freeze_doc=read(OUT/'rules_before_preparation_and_provider.json');assert freeze_doc['rules']==RULES
    for p,v in freeze_doc['files_sha256'].items():assert sha(p)==v,p
    common=read(COMMON);source={r['page_id']:r for r in common['pages']};encoded={};requests_by_purpose={};all_mappings=[];over_size=[];checks=[]
    for purpose,short in PURPOSES.items():
        parents={r['page_id']:r for r in rows(PARENT/f'observations_{short}_full/candidate.jsonl')};pt=parent_transforms(purpose);requests=[]
        for selection in freeze_doc['selection'][purpose]:
            pid=selection['page_id'];s=source[pid];parent=parents[pid];assert parent['provider_finish_reason']=='length'
            assert sha(s['image_path'])==s['image_sha256']
            transform=pt[pid]['transform'];assert transform['original_PDF_page_rotation']==0
            with Image.open(s['image_path']) as original:
                original_mode=original.mode;image=original.convert('RGB');w,h=image.size;assert h>=130
                assert [w,h]==transform['source_size_px']
                midpoint=h//2;rects={'top':[0,0,w,midpoint+64],'bottom':[0,midpoint-64,w,h]}
                assert rects['top'][3]-rects['bottom'][1]==128
                parent_rect=transform['original_PDF_page_rect'];sx=(parent_rect[2]-parent_rect[0])/w;sy=(parent_rect[3]-parent_rect[1])/h
                for half,rect in rects.items():
                    x0,y0,x1,y1=rect;view_id=pid+'__TRUNC_'+half.upper();cachekey=(pid,half)
                    if cachekey not in encoded:
                        crop=image.crop(tuple(rect));crop_path=OUT/'source_crops_PNG'/f'{view_id}.png';crop_path.parent.mkdir(parents=True,exist_ok=True);crop.save(crop_path,format='PNG')
                        lossless_rgb_sha=hashlib.sha256(crop.tobytes()).hexdigest()
                        with Image.open(crop_path) as check:assert check.size==(x1-x0,y1-y0) and hashlib.sha256(check.convert('RGB').tobytes()).hexdigest()==lossless_rgb_sha
                        stream=BytesIO();crop.save(stream,format='JPEG',quality=95,optimize=True);jpeg=stream.getvalue();jp=OUT/'encoded_JPEG95'/f'{view_id}.jpg';jp.parent.mkdir(parents=True,exist_ok=True);jp.write_bytes(jpeg)
                        with Image.open(BytesIO(jpeg)) as decoded:assert decoded.size==crop.size
                        pdf=OUT/'request_PDFs'/f'{view_id}.pdf';pdf.parent.mkdir(parents=True,exist_ok=True)
                        pw,ph=crop.width*sx,crop.height*sy
                        c=canvas.Canvas(str(pdf),pagesize=(pw,ph),pageCompression=1,invariant=1);c.setTitle(view_id);c.setAuthor('Source-only truncation supplement');c.drawImage(ImageReader(BytesIO(jpeg)),0,0,width=pw,height=ph,mask=None);c.showPage();c.save()
                        document=PdfReader(pdf);assert len(document.pages)==1
                        page=document.pages[0];assert int(page.get('/Rotate',0))==0
                        assert abs(float(page.mediabox.width)-pw)<.001 and abs(float(page.mediabox.height)-ph)<.001
                        xo=page['/Resources']['/XObject'].get_object();images=[v.get_object() for v in xo.values() if v.get_object().get('/Subtype')=='/Image'];assert len(images)==1
                        embedded=images[0];assert embedded['/Width']==crop.width and embedded['/Height']==crop.height
                        assert hashlib.sha256(embedded.get_data()).hexdigest()==hashlib.sha256(jpeg).hexdigest()
                        mapping={'view_id':view_id,'original_page_id':pid,'cohort':s['cohort'],'file_id':s['file_id'],
                                 'source_original_page_number':s['original_page_number'],'source_execution_page_number':s['page_number'],
                                 'source_image':{'path':s['image_path'],'sha256':s['image_sha256'],'width_px':w,'height_px':h,'mode':original_mode},
                                 'crop_rect_xyxy_original_px':rect,'crop_origin_original_px':[x0,y0],'crop_size_px':[crop.width,crop.height],
                                 'source_resampled':False,'source_RGB_color_conversion_declared':original_mode!='RGB','crop_RGB_pixel_sha256':lossless_rgb_sha,
                                 'crop_PNG':{'path':str(crop_path),'sha256':sha(crop_path)},'JPEG95':{'path':str(jp),'sha256':sha(jp),'bytes':len(jpeg),'quality':95,'lossy':True},
                                 'PDF':{'path':str(pdf),'sha256':sha(pdf),'physical_pages':1,'width_pt':pw,'height_pt':ph,'rotation':0},
                                 'parent_original_PDF_page_rect':parent_rect,'source_pixel_to_parent_pt_scale':[sx,sy],
                                 'normalized_1000_to_crop_px_affine':[[crop.width/1000,0,0],[0,crop.height/1000,0],[0,0,1]],
                                 'crop_px_to_original_px_affine':[[1,0,x0],[0,1,y0],[0,0,1]],
                                 'normalized_1000_to_original_px_affine':[[crop.width/1000,0,x0],[0,crop.height/1000,y0],[0,0,1]],
                                 'crop_contract':{'source_window_original_px':rect,'source_original_frame':[w,h],'local_crop_frame':[crop.width,crop.height],'overlap_with_other_half_px':128},
                                 'checks':{'lossless_crop_RGB_pixels_verified':True,'PDF_embedded_JPEG_bytes_identical':True,'PDF_frame_and_no_rotation_verified':True}}
                        encoded[cachekey]=mapping;all_mappings.append(mapping)
                        checks.append({'view_id':view_id,'PDF_sha256':sha(pdf),'embedded_size_px':[crop.width,crop.height],'JPEG_bytes_identical':True})
                        if pdf.stat().st_size>8*2**20:over_size.append({'view_id':view_id,'PDF_bytes':pdf.stat().st_size,'not_resized_or_reencoded_below95':True})
                    mapping=encoded[cachekey]
                    request={'request_id':'R7_DS_TRUNC_'+purpose+'_'+view_id,'kind':'deepseek_ocr','endpoint':'/v1/tools/ocr','params':{'purpose':purpose},
                             'cohort':s['cohort'],'file_id':s['file_id'],'original_page_id':pid,'view_id':view_id,'crop_half':half,
                             'input_file':mapping['PDF']['path'],'input_sha256':mapping['PDF']['sha256'],'page_count':1,'page_map':{'0':view_id},
                             'source_page_mapping':mapping,'parent_observation_ref':{'path':str(PARENT/f'observations_{short}_full/raw_pages/{pid}.json'),'sha256':sha(PARENT/f'observations_{short}_full/raw_pages/{pid}.json')},
                             'parent_request_ref':pt[pid],
                             'materialization_contract':'Use merge_DS_truncation.py; crop-local page_map view_id intentionally cannot be mapped as an ordinary full-source page.',
                             'source_resampled':False,'lossy_JPEG_encoding_declared':True,'quality':95}
                    requests.append(request)
        requests_by_purpose[purpose]=requests
        supplier=Decimal(len(requests))*Decimal('.0015')
        plan={'protocol':'actual_parent_length_two_pixel_halves_supplement_v1','source_selection':'actual finish_reason length only, no gold/CER/literal routing',
              'rules_ref':{'path':str(OUT/'rules_before_preparation_and_provider.json'),'sha256':sha(OUT/'rules_before_preparation_and_provider.json')},
              'parent_candidate_ref':{'path':str(PARENT/f'observations_{short}_full/candidate.jsonl'),'sha256':sha(PARENT/f'observations_{short}_full/candidate.jsonl')},
              'parent167_model_API_CNY':'0.2505','supplemental_model_API_CNY':str(supplier),'full_parent_plus_supplement_model_API_CNY':str(Decimal('.2505')+supplier),
              'integer_fen_reservation_ceiling':len(requests),'supplemental_physical_pages':len(requests),
              'original_source_denominator':167,'one_physical_page_per_request':True,'requests':requests,'new_API_calls':0}
        write(OUT/f'plan_{purpose}.json',plan)
    all_requests=[q for rr in requests_by_purpose.values() for q in rr]
    identities=[value_sha({'provider':'deepseek','official_host':'api.deepseek.com','endpoint':q['endpoint'],'input_sha256':q['input_sha256'],'params':q['params']}) for q in all_requests]
    assert len(identities)==len(set(identities))
    write(OUT/'source_crop_mappings.json',all_mappings);write(OUT/'PDF_embedding_checks.json',checks)
    summary={'status':'prepared_not_collected','created_utc':datetime.now(timezone.utc).isoformat(),'trigger_parent_pages':{p:len(v) for p,v in freeze_doc['selection'].items()},
             'supplemental_requests':len(all_requests),'unique_physical_request_identities':len(set(identities)),'physical_PDF_page_units':len(all_requests),
             'unique_source_crop_PDFs':len(encoded),'max_request_PDF_MiB':max(Path(q['input_file']).stat().st_size for q in all_requests)/2**20,
             'oversize_8MiB_inputs':over_size,'source_pixels_resampled':False,'JPEG_quality':95,'parent_model_API_CNY_two_purposes':'0.5010',
             'supplemental_supplier_model_API_CNY':str(Decimal(len(all_requests))*Decimal('.0015')),
             'parent_plus_supplement_both_purposes_model_API_CNY':str(Decimal('.501')+Decimal(len(all_requests))*Decimal('.0015')),
             'budget_integer_fen_reservations':len(all_requests),'new_API_calls':0,'ledger_modified':False,'human_gold_pages':0,
             'merge_rule_frozen_before_provider':True,'full167_denominator_retained':True,
             'PDF_skill_validation':'Embedded byte/pixel/frame checks complete; rendered visual QA follows before root dispatch notification.'}
    write(OUT/'preparation_summary.json',summary)
    print(json.dumps(summary,ensure_ascii=False))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','prepare']);a=p.parse_args();freeze() if a.action=='freeze' else prepare()
