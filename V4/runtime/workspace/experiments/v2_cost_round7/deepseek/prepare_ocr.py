"""Freeze same-page source-preserving PDF parts for two official OCR purposes."""
from pathlib import Path
import hashlib,json
import pymupdf as fitz
from test_run.collect_baidu import atomic_json

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'test_run/v2_cost_round7/deepseek/ocr'
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def prepare():
    common=ROOT/'test_run/v2_cost_round7/source_input_manifest.json';sources=json.loads(common.read_text());OUT.mkdir(parents=True,exist_ok=True)
    if (OUT/'plan_rich_layout_recognition.json').exists():raise ValueError('Use immutable new preparation')
    parts=[]
    for source in sources['prepared_scan_PDFs']:
        path=Path(source['path'])
        if sha(path)!=source['sha256']:raise ValueError('Frozen source changed')
        with fitz.open(path) as doc:
            if len(doc)!=len(source['page_map']):raise ValueError('Prepared source PDF physical pages differ from configured complete scope')
            def emit(start,end):
                part=OUT/'source_PDF_parts'/f"{source['cohort']}_{source['file_id']}_{start+1:03d}_{end+1:03d}.pdf";part.parent.mkdir(parents=True,exist_ok=True)
                dst=fitz.open();dst.insert_pdf(doc,from_page=start,to_page=end);dst.save(part,garbage=4,deflate=True);dst.close()
                if part.stat().st_size>80*2**20:
                    if start==end:raise ValueError('Single source page too large; do not silently resample')
                    part.unlink();mid=(start+end)//2;emit(start,mid);emit(mid+1,end);return
                with fitz.open(part) as check:
                    for q in range(start,end+1):
                        a,b=doc[q],check[q-start]
                        if a.rect!=b.rect or a.rotation!=b.rotation:raise ValueError('Source PDF geometry changed')
                        if a.get_pixmap(dpi=48,alpha=False).samples!=b.get_pixmap(dpi=48,alpha=False).samples:raise ValueError('Source page render changed during extraction')
                        im=lambda d,p:sorted(hashlib.sha256(d.extract_image(t[0])['image']).hexdigest() for t in p.get_images(full=True))
                        if im(doc,a)!=im(check,b):raise ValueError('Embedded source image bytes changed during extraction')
                parts.append({'cohort':source['cohort'],'file_id':source['file_id'],'input_file':str(part),'input_sha256':sha(part),
                  'page_count':end-start+1,'page_map':{str(q-start):source['page_map'][str(q+1)] for q in range(start,end+1)},
                  'source_PDF':{'path':str(path),'sha256':source['sha256']},'source_pages_one_based':list(range(start+1,end+2)),
                  'source_geometry_and_embedded_image_bytes_verified':True,'source_resampled':False})
            for start in range(0,len(doc),6):emit(start,min(len(doc)-1,start+5))
    assert sum(p['page_count'] for p in parts)==167
    for purpose in ['text_recognition','rich_layout_recognition']:
        requests=[{**p,'request_id':f"R7_DS_{purpose}_{p['cohort']}_{p['file_id']}_{i:03d}",'kind':'deepseek_ocr','endpoint':'/v1/tools/ocr','params':{'purpose':purpose}} for i,p in enumerate(parts)]
        atomic_json(OUT/f'plan_{purpose}.json',{'protocol':'source-preserving same167 official DeepSeek OCR, two globally frozen purpose variants; no reference for request selection',
          'source_manifest':{'path':str(common),'sha256':sha(common)},'official_documentation':['https://api-docs.deepseek.com/zh-cn/guides/ocr/','https://api-docs.deepseek.com/zh-cn/quick_start/pricing/'],
          'requests':requests,'pages':167,'full_cold_CNY_decimal':'0.2505','confidence_missing_policy':'null, never fabricate calibrated confidence'})
    # First two requests are a source-order capability probe, not selected by quality.
    atomic_json(OUT/'smoke_selection.json',{'request_ids':[r['request_id'] for r in requests[:2]],'selection':'first two source-order chunks, prior to any provider response'})
    print({'source_parts':len(parts),'pages':167,'two_purpose_cold_CNY':.501,'max_MiB':max(Path(p['input_file']).stat().st_size for p in parts)/2**20})

if __name__=='__main__':prepare()
