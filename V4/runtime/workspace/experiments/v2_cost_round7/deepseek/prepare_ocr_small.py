"""Declared small-PDF compatibility variant after an actual67.8MiB HTTP413.

New input bytes/protocol, not an automatic resend. Preserve pixel dimensions and
PDF page extents; explicitly record lossy JPEG encoding. No reference reads.
"""
import io,json,hashlib
from pathlib import Path
import pymupdf as fitz
from PIL import Image
from test_run.collect_baidu import atomic_json
from .collect import ROOT

Image.MAX_IMAGE_PIXELS=None
OUT=ROOT/'test_run/v2_cost_round7/deepseek/ocr_small_v1'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def prepare():
    if (OUT/'plan_rich_layout_recognition.json').exists():raise ValueError('Preparation is immutable')
    common_path=ROOT/'test_run/v2_cost_round7/source_input_manifest.json'
    common=json.loads(common_path.read_text());byid={p['page_id']:p for p in common['pages']}
    OUT.mkdir(parents=True,exist_ok=True);parts=[];transforms=[]
    for source in common['prepared_scan_PDFs']:
        with fitz.open(source['path'])as original:
            page_inputs=[]
            for i in range(len(original)):
                pid=source['page_map'][str(i+1)];row=byid[pid]
                if sha(row['image_path'])!=row['image_sha256']:raise ValueError('source changed')
                with Image.open(row['image_path'])as image:
                    image=image.convert('RGB');data=None
                    for quality in (95,90,85,80,75,70):
                        stream=io.BytesIO();image.save(stream,format='JPEG',quality=quality,optimize=True)
                        data=stream.getvalue()
                        if len(data)<=7*2**20:break
                    if len(data)>7*2**20:raise ValueError('No silent source resampling after JPEG bound')
                    transform={'page_id':pid,'source_image_sha256':row['image_sha256'],
                               'source_size_px':list(image.size),'source_resampled':False,
                               'encoding':'JPEG','quality':quality,'lossy_encoding_declared':True,
                               'encoded_sha256':hashlib.sha256(data).hexdigest(),
                               'original_PDF_page_rect':list(original[i].rect),
                               'original_PDF_page_rotation':original[i].rotation}
                    page_inputs.append((pid,data,transform));transforms.append(transform)
            def emit(items):
                doc=fitz.open()
                for _,data,t in items:
                    if t['original_PDF_page_rotation']!=0:raise ValueError('Nonzero prepared PDF rotation needs an explicit separate adapter')
                    rect=fitz.Rect(t['original_PDF_page_rect']);page=doc.new_page(width=rect.width,height=rect.height)
                    page.insert_image(page.rect,stream=data)
                encoded=doc.tobytes(garbage=4,deflate=True);doc.close()
                if len(encoded)>8*2**20:
                    if len(items)==1:raise ValueError('Single page exceeds PDF compatibility bound')
                    mid=len(items)//2;emit(items[:mid]);emit(items[mid:]);return
                dest=OUT/'source_PDF_parts'/f'{source["cohort"]}_{items[0][0]}_{items[-1][0]}.pdf'
                dest.parent.mkdir(exist_ok=True);dest.write_bytes(encoded)
                with fitz.open(dest)as check:
                    for i,(_,data,t)in enumerate(items):
                        embedded=check.extract_image(check[i].get_images()[0][0])['image']
                        if hashlib.sha256(embedded).hexdigest()!=t['encoded_sha256']:raise ValueError('Embedded JPEG changed')
                parts.append({'cohort':source['cohort'],'file_id':source['file_id'],'input_file':str(dest),
                              'input_sha256':sha(dest),'page_count':len(items),
                              'page_map':{str(i):pid for i,(pid,_,_)in enumerate(items)},
                              'source_resampled':False,'lossy_JPEG_encoding_declared':True,
                              'source_page_transforms':[t for _,_,t in items]})
            for start in range(0,len(page_inputs),3):emit(page_inputs[start:start+3])
    if sum(p['page_count']for p in parts)!=167:raise ValueError('scope mismatch')
    for purpose in ('text_recognition','rich_layout_recognition'):
        requests=[{**p,'request_id':f'R7_DS_SMALL_{purpose}_{i:03d}','kind':'deepseek_ocr',
                   'endpoint':'/v1/tools/ocr','params':{'purpose':purpose}}for i,p in enumerate(parts)]
        atomic_json(OUT/f'plan_{purpose}.json',{'protocol':'small_source_PDF_compatibility_v1',
           'cause':'earlier source-byte-preserving67.8MiB input returned HTTP413; old failed reservation retained, no resend',
           'same167_original_source_selection':True,'source_manifest_sha256':sha(common_path),
           'preparer_sha256':sha(__file__),'pages':167,'full_cold_CNY_decimal':'0.2505','requests':requests})
    atomic_json(OUT/'source_encoding_transforms.json',transforms)
    atomic_json(OUT/'smoke_selection.json',{'request_ids':[r['request_id']for r in requests[:2]],
                                          'selection':'source-order first2, no OCR or reference based selection'})
    print(json.dumps({'parts':len(parts),'pages':167,'max_MiB':max(Path(p['input_file']).stat().st_size for p in parts)/2**20}))


if __name__=='__main__':prepare()
