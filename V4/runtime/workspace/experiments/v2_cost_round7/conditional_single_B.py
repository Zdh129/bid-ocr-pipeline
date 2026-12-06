"""Actual single-page B fallback for failed provider-format pages only.

Extract exactly one already submitted source JPEG-PDF page, preserving geometry
and embedded image bytes. Existing whole-file B outputs are never prorated.
"""
import argparse,fcntl,json
from pathlib import Path
import sys
import pymupdf as fitz

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'test_run'))
from test_run.collect_baidu import (Ledger,Collector,atomic_json,checked_plan,sha,request_identity,merge_part_results)

BASE=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_provider_failure_fallback_v1'
OUT=ROOT/'test_run/v2_cost_round7/conditional_single_B'
PLANS={'original':ROOT/'test_run/request_plan.json',
       'external':ROOT/'test_run/v2_round2/new_materials/request_plan.json',
       'holdout':ROOT/'test_run/v2_round3/holdout/materials/request_plan.json'}


def prepare():
    if (OUT/'plan.json').exists():raise ValueError('Frozen plan already prepared')
    selected=json.loads((BASE/'conditional_fallback_plan.json').read_text());rows=[]
    for target in selected['single_page_B_blueprints']:
        pid=target['page_id'];cohort=target['cohort'];source_plan=json.loads(PLANS[cohort].read_text())
        matches=[q for q in source_plan['requests']if q['endpoint']=='docparser_standard'and pid in q.get('page_map',{}).values()]
        if len(matches)!=1:raise ValueError('Source B physical definition ambiguous')
        source=matches[0];q=next(k for k,v in source['page_map'].items()if v==pid)
        index=next(int(k)for k,v in source['response_page_map'].items()if int(v)==int(q))
        if sha(source['pdf_path'])!=source['input_sha256']:raise ValueError('Prepared source input changed')
        out=OUT/'inputs'/(pid+'.pdf');out.parent.mkdir(parents=True,exist_ok=True)
        with fitz.open(source['pdf_path'])as pdf:
            page=pdf[index];dest=fitz.open();dest.insert_pdf(pdf,from_page=index,to_page=index);dest.save(out,garbage=4,deflate=True);dest.close()
            with fitz.open(out)as check:
                if page.rect!=check[0].rect or page.rotation!=check[0].rotation:raise ValueError('PDF source geometry changed')
                if page.get_pixmap(dpi=48,alpha=False).samples!=check[0].get_pixmap(dpi=48,alpha=False).samples:raise ValueError('Page render changed')
                a=sorted(__import__('hashlib').sha256(pdf.extract_image(i[0])['image']).hexdigest()for i in page.get_images(full=True))
                b=sorted(__import__('hashlib').sha256(check.extract_image(i[0])['image']).hexdigest()for i in check[0].get_images(full=True))
                if a!=b:raise ValueError('Embedded source image bytes changed')
        rows.append({'request_id':'R7_FLASH_PROVIDER_FAILURE_SINGLE_B_'+pid,'file_id':target.get('file_id',pid.split('_')[0]),
            'page_id':pid,'cohort':cohort,'kind':'docparser','endpoint':'docparser_standard','page_count':1,
            'pdf_path':str(out),'input_sha256':sha(out),'page_map':{'1':pid},'response_page_map':{'0':1},
            'params':source['params'],'output_raw_part':str(OUT/'raw'/(pid+'.json')),
            'combined_output_raw':str(OUT/'combined'/(pid+'.json')),
            'original_contract_execution_page':int(q),'original_source_page_number':target['original_page_number'],
            'source_request_id':source['request_id'],'source_PDF_input_sha256':source['input_sha256'],
            'source_PDF_physical_page_index':index,'source_geometry_and_embedded_image_bytes_preserved':True,
            'no_old_whole_file_response_used_or_prorated':True})
    atomic_json(OUT/'plan.json',{'selection_ref':{'path':str(BASE/'conditional_fallback_plan.json'),'sha256':sha(BASE/'conditional_fallback_plan.json')},
        'maximum_new_model_CNY':len(rows)*.05,'requests':rows})
    checked_plan(OUT/'plan.json')
    atomic_json(OUT/'authorization.json',{'authorized':True,'plan_sha256':sha(OUT/'plan.json'),'user_budget_quote':'追加至60上限','hard_cap_cny':60,
        'scope':'same previously authorized167 source pages, provider failure only; new single-page physical requests'})
    print(json.dumps({'single_page_B_requests':len(rows),'new_model_CNY':len(rows)*.05}))


def collect():
    plan=OUT/'plan.json';requests=checked_plan(plan);auth=json.loads((OUT/'authorization.json').read_text())
    if not auth['authorized']or auth['plan_sha256']!=sha(plan):raise ValueError('Authorization mismatch')
    state=ROOT/'test_run/collection'
    if not (state/'ledger.json').exists():raise ValueError('Cannot create a separate/empty research ledger')
    with (state/'collector.lock').open('a')as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);ledger=Ledger(state,6000);client=Collector(ledger,poll_timeout=240);results=[]
        for request in requests:
            key,ident=request_identity(request);old=ledger.get(key)
            if old and old['status']=='success':
                receipt=client.load_receipt(key,ident);client.materialize(request,receipt)
                result={'request_id':request['request_id'],'physical_key':key,'status':'immutable_existing_success_reuse'}
            else:
                result=client.process(request);result['physical_key']=key
            results.append(result)
            atomic_json(OUT/'collection.json',{'results':results,'shared_budget':ledger.totals(),'single_page_count':len(requests)})
            if result['status']not in {'success','immutable_existing_success_reuse'}:raise RuntimeError('Stopped without resubmission')
        merge_part_results(requests,strict=True)
        print(json.dumps({'complete_single_B':len(results),'shared_budget':ledger.totals()}))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=('prepare','collect'));a=p.parse_args()
    prepare()if a.action=='prepare'else collect()
