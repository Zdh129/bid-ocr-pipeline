"""Synthetic-only four-rotation calibration, sharing the authorized ledger.

No bidding text, company data, source document or real source image is uploaded.
The existing immutable Baidu collector is reused, with the user's new cap60.
"""
from __future__ import annotations
import argparse
import fcntl
import hashlib
import io
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'test_run'))
from test_run.collect_baidu import Ledger,Collector,checked_plan,atomic_json,merge_part_results

OUT=ROOT/'test_run/v2_cost_round7/geometry_probe'


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def prepare():
    import fitz
    from PIL import Image,ImageDraw,ImageFont
    OUT.mkdir(parents=True,exist_ok=True)
    if (OUT/'plan.json').exists():raise ValueError('Use the existing frozen probe plan')
    image=Image.new('RGB',(1800,2400),'white');draw=ImageDraw.Draw(image)
    font_path='/System/Library/Fonts/Supplemental/Arial.ttf'
    font=ImageFont.truetype(font_path,44)
    markers=[('TOP LEFT TL 12345',(90,110)),('TOP RIGHT TR 23456',(1170,110)),
             ('BOTTOM LEFT BL 34567',(90,2210)),('BOTTOM RIGHT BR 45678',(1090,2210))]
    boxes=[]
    for text,xy in markers:
        draw.text(xy,text,fill='black',font=font)
        boxes.append({'literal':text,'bbox':list(draw.textbbox(xy,text,font=font))})
    for i in range(12):
        draw.text((290,500+i*100),f'SYNTHETIC CALIBRATION LINE {i+1:02d}',fill='black',font=font)
    pdf=fitz.open();truth=[]
    for index,degrees in enumerate((0,90,180,270),1):
        rotated=image.rotate(degrees,expand=True)
        path=OUT/f'synthetic_CCW_{degrees:03d}.png';rotated.save(path)
        stream=io.BytesIO();rotated.save(stream,format='JPEG',quality=95,subsampling=0)
        page=pdf.new_page(width=rotated.width*72/200,height=rotated.height*72/200)
        page.insert_image(page.rect,stream=stream.getvalue())
        truth.append({'page':index,'rotation_PIL_positive_CCW':degrees,
                      'image_path':str(path),'image_sha256':sha(path),
                      'image_size':list(rotated.size),'upright_size':list(image.size),
                      'upright_marker_boxes':boxes})
    dest=OUT/'synthetic_only_four_rotations.pdf';pdf.save(dest,garbage=4,deflate=True);pdf.close()
    q={'request_id':'R7_SYNTHETIC_GEOMETRY_FOUR_ROTATIONS_B_STANDARD',
       'kind':'docparser','endpoint':'docparser_standard','edition':'standard',
       'pdf_path':str(dest),'input_sha256':sha(dest),'page_count':4,
       'page_map':{str(i):f'SYNTHETIC_{i:03d}'for i in range(1,5)},
       'response_page_map':{str(i):i+1 for i in range(4)},
       'params':{'detect_seal':'True','recognize_seal':'True'},
       'output_raw_part':str(OUT/'actual_raw.json'),
       'combined_output_raw':str(OUT/'actual_raw_assembled.json')}
    atomic_json(OUT/'plan.json',{'purpose':'synthetic-only coordinate/rotation calibration; no real source data',
        'contains_company_person_or_bidding_data':False,'requests':[q]})
    atomic_json(OUT/'source_truth_before_provider.json',truth)
    atomic_json(OUT/'authorization.json',{'authorized':True,'user_quote':'多路线并行测试，最后进行最优方法整合；追加至60上限',
        'plan_sha256':sha(OUT/'plan.json'),'hard_cap_cny':60,'additional_max_CNY':.20,
        'source_material':'new synthetic English marker pages only','new_provider':False})
    print(json.dumps({'synthetic_pages':4,'maximum_new_CNY':.20,'new_API_calls':0}))


def collect():
    plan=OUT/'plan.json';requests=checked_plan(plan)
    auth=json.loads((OUT/'authorization.json').read_text())
    if auth['plan_sha256']!=sha(plan) or not auth['authorized']:raise ValueError('authorization mismatch')
    state=ROOT/'test_run/collection'
    with (state/'collector.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        ledger=Ledger(state,6000);collector=Collector(ledger,poll_seconds=4,poll_timeout=240,http_timeout=90)
        result=collector.process(requests[0])
        if result['status'] not in {'success','cache_hit'}:
            raise RuntimeError('Synthetic probe did not confirm success; no resubmit')
        merge_part_results(requests,strict=True)
        atomic_json(OUT/'collection.json',{'result':result,'shared_budget':ledger.totals(),
                    'cold_modeled_probe_CNY':.20,'contains_real_source_material':False})
        print(json.dumps({'probe_status':result['status'],**ledger.totals()}))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['prepare','collect']);a=p.parse_args()
    prepare()if a.action=='prepare'else collect()
