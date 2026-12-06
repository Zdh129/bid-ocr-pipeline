"""Bounded three-worker official collection under ONE existing ledger/lock.

Explicit source-data approval required. No retry, no second ledger, no mutation
of old success rows. Pre-reserve every concurrent attempt before network I/O.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed,CancelledError
from decimal import Decimal
import fcntl
import json
from pathlib import Path
import threading
import time
import requests
from .collect import (ROOT,STATE,TARIFF,digest,identity,bound,ceil_fen,settle_cost,
                      Ledger,atomic_json,headers,BASE_URL)


def preflight(request):
    kind=request['kind'];endpoint=request['endpoint'];params=request['params']
    if kind=='deepseek_ocr':
        if endpoint!='/v1/tools/ocr' or set(params)!={'purpose'} or params['purpose']not in {'text_recognition','rich_layout_recognition'}:
            raise ValueError('Unpriced OCR endpoint/parameters')
        if type(request['page_count'])is not int or not 1<=request['page_count']<=1000:raise ValueError('Invalid submitted PDF page count')
    elif kind=='deepseek_chat':
        if endpoint!='/chat/completions':raise ValueError('Chat endpoint mismatch')
        body=json.loads(Path(request['input_file']).read_text())
        allowed={'model','thinking','temperature','max_tokens','response_format','messages'}
        if set(body)-allowed or body.get('model')!=params.get('model') or body.get('model')!='deepseek-flash':
            raise ValueError('Actual body model or unpriced body features differ from frozen tariff')
        maximum=body.get('max_tokens')
        if type(maximum)is not int or not 1<=maximum<=4096 or maximum!=params.get('max_tokens'):raise ValueError('Output bound is not tied to actual body')
        if body.get('thinking')!={'type':'disabled'} or body.get('response_format')!={'type':'json_object'}:
            raise ValueError('Unpriced reasoning or response format')
        messages=body.get('messages')
        if not isinstance(messages,list) or not 1<=len(messages)<=8:raise ValueError('2048 overhead bound requires at most8 plain messages')
        images=0
        for message in messages:
            if set(message)!={'role','content'} or message['role']not in {'system','user','assistant'}:raise ValueError('Unpriced message fields')
            content=message['content']
            if isinstance(content,str):continue
            if not isinstance(content,list):raise ValueError('Unknown input modality')
            for item in content:
                if item.get('type')=='text' and set(item)=={'type','text'} and isinstance(item['text'],str):continue
                if item.get('type')!='image_url' or set(item)!={'type','image_url'}:raise ValueError('Unpriced modality or tool use')
                image=item['image_url'];images+=1
                if set(image)-{'url','detail'} or not isinstance(image.get('url'),str) or not image['url'].startswith(('data:image/jpeg;base64,','data:image/png;base64,')):
                    raise ValueError('Only frozen embedded JPEG/PNG inputs permitted')
                if image.get('detail','original')!='original':raise ValueError('Unpriced vision detail')
        if images>5:raise ValueError('Vision control supports at most5 images per request')
    else:raise ValueError('Unknown request kind')
    if digest(request['input_file'])!=request['input_sha256']:raise ValueError('Prepared input changed')
    return bound(request)


def collect(plan_path,approval_path,workers=3):
    plan=Path(plan_path).resolve();approval_path=Path(approval_path).resolve()
    prepared=json.loads(plan.read_text());approval=json.loads(approval_path.read_text())
    if (approval.get('status')!='user_explicitly_approved' or approval.get('destination')!='api.deepseek.com'
        or not approval.get('user_quote') or not {'source_PDF','source_image_crops','recognition_text'}.issubset(set(approval.get('allowed_materials',[])))):
        raise ValueError('Explicit real-source transfer authorization missing')
    plan_sha=digest(plan);groups={}
    for request in prepared['requests']:
        preflight(request);key,_=identity(request);groups.setdefault(key,[]).append(request)
    started=time.time();stop=threading.Event();records=[]
    with (STATE/'collector.lock').open('a')as process_lock:
        fcntl.flock(process_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not (STATE/'ledger.json').is_file():raise ValueError('Existing cumulative ledger is required; cannot create a new empty ledger')
        ledger=Ledger(STATE,6000)
        auth=headers()
        atomic_json(plan.parent/f'authorization_parallel_{plan.stem}_{int(started*1000)}.json',{
            'plan_sha256':plan_sha,'collector_sha256':digest(__file__),'pricing_source_sha256':digest(ROOT/'experiments/v2_cost_round7/deepseek/collect.py'),
            'data_transfer_approval_path':str(approval_path),'data_transfer_approval_sha256':digest(approval_path),
            'total_shared_cap_fen':6000,'workers':workers,'no_automatic_retry':True,'new_ledger_created':False})
        def execute(aliases):
            request=aliases[0];key,ident=identity(request)
            if stop.is_set():return {'key':key,'status':'not_started','new_call':False}
            if digest(plan)!=plan_sha or digest(request['input_file'])!=request['input_sha256']:raise ValueError('Frozen plan/input changed')
            if request['kind']=='deepseek_ocr':
                import pymupdf as fitz
                with fitz.open(request['input_file'])as pdf:
                    if len(pdf)!=request['page_count']:raise ValueError('Submitted PDF physical page count differs')
            old=ledger.get(key)
            if old:
                if old['status']=='success':
                    if digest(STATE/'responses'/(key+'.json'))!=old['response_sha256']:raise ValueError('Receipt changed')
                    return {'key':key,'status':'immutable_existing_success_reuse','new_call':False,'request_ids':[r['request_id']for r in aliases]}
                stop.set();return {'key':key,'status':'existing_unresolved_no_resend','new_call':False}
            maximum=preflight(request);reserved=ceil_fen(maximum)
            with ledger.lock:
                if stop.is_set():return {'key':key,'status':'not_started','new_call':False}
                exposure=sum(r.get('committed_fen',0)+r.get('reserved_fen',0)for r in ledger.data['requests'].values())
                if exposure+reserved>ledger.cap:
                    stop.set();return {'key':key,'status':'cap_not_submitted','new_call':False}
                ledger.data['requests'][key]={**ident,'key':key,'request_ids':[r['request_id']for r in aliases],
                    'status':'reserved','units':request.get('page_count',1),'submitted_physical_PDF_pages':request.get('page_count')if request['kind']=='deepseek_ocr'else None,
                    'cost_fen':reserved,'reserved_fen':reserved,'committed_fen':0,'maximum_supplier_cost_CNY':str(maximum),
                    'tariff':TARIFF,'original_plan_file':str(plan),'original_plan_sha256':plan_sha,
                    'source_input_file':str(Path(request['input_file']).resolve()),'created_at':time.time(),'updated_at':time.time()}
                ledger.save()
            result={'key':key,'request_ids':[r['request_id']for r in aliases],'new_call':True}
            try:
                with requests.Session()as session:
                    session.mount('https://',requests.adapters.HTTPAdapter(max_retries=0))
                    with ledger.lock:
                        if stop.is_set():
                            ledger.update(key,status='not_submitted_before_network',reserved_fen=0,committed_fen=0)
                            return {**result,'status':'not_submitted_before_network','new_call':False}
                        ledger.update(key,status='submitting',network_start_authorized_at=time.time())
                    if request['kind']=='deepseek_ocr':
                        with Path(request['input_file']).open('rb')as stream:
                            response=session.post(BASE_URL+request['endpoint'],headers=auth,
                                files={'file':(Path(request['input_file']).name,stream,'application/pdf')},
                                data={'purpose':request['params']['purpose']},timeout=(20,210))
                    else:
                        response=session.post(BASE_URL+request['endpoint'],headers=auth,
                                               json=json.loads(Path(request['input_file']).read_text()),timeout=(20,120))
                try:payload=response.json()
                except ValueError:payload={'non_JSON_response_text':response.text}
                attempt=STATE/'attempts_deepseek'/(key+'.json')
                atomic_json(attempt,{'provider':'deepseek','key':key,'identity':ident,'http_status':response.status_code,
                                    'response':payload,'received_at':time.time()})
                ledger.update(key,attempt_response_file=str(attempt),attempt_response_sha256=digest(attempt),http_status=response.status_code)
                if response.status_code!=200 or 'error'in payload:raise RuntimeError('HTTP_or_provider_error')
                exact,usage=settle_cost(request,payload);charged=ceil_fen(exact)
                receipt=STATE/'responses'/(key+'.json')
                atomic_json(receipt,{'provider':'deepseek','request_id':request['request_id'],'key':key,'identity':ident,
                    'response':payload,'usage_and_cost_evidence':usage,'modeled_peak_uncached_cost_CNY':str(exact),
                    'received_at':time.time(),'account_invoice_verified':False})
                # A supplier violation must never be hidden behind a smaller
                # reservation. Record the received actual usage in full and
                # stop every queued call if the declared bound was exceeded.
                status='over_bound_success'if charged>reserved else 'success'
                ledger.update(key,status=status,cost_fen=charged,committed_fen=charged,reserved_fen=0,
                    actual_model_cost_CNY_decimal=str(exact),response_file=str(receipt),response_sha256=digest(receipt),usage_and_cost_evidence=usage)
                result.update(status=status,exact_modeled_CNY=str(exact),budget_charged_fen=charged)
                if charged>reserved:stop.set()
            except Exception as exc:
                ledger.update(key,status='unknown_or_failed_no_resend',error_type=type(exc).__name__)
                result.update(status='unknown_or_failed_no_resend',error_type=type(exc).__name__);stop.set()
            return result
        def one(aliases):
            try:return execute(aliases)
            except Exception as exc:
                # Includes pre-network SHA/PDF/cache/preflight failures. The
                # executor must not silently drain the entire paid queue.
                stop.set();request=aliases[0];key,_=identity(request)
                return {'key':key,'request_ids':[r['request_id']for r in aliases],
                        'status':'preflight_or_cache_error_stopped','new_call':False,'error_type':type(exc).__name__}
        with ThreadPoolExecutor(max_workers=workers)as pool:
            futures=[pool.submit(one,aliases)for aliases in groups.values()]
            for future in as_completed(futures):
                try:result=future.result()
                except CancelledError:result={'status':'canceled_before_network','new_call':False}
                except Exception as exc:
                    stop.set();result={'status':'unexpected_future_error_stopped','new_call':False,'error_type':type(exc).__name__}
                records.append(result)
                if stop.is_set():
                    for pending in futures:
                        if not pending.running():pending.cancel()
                if result['status']!='not_started':print(json.dumps(result),flush=True)
                atomic_json(plan.parent/('collection_parallel_'+plan.stem+'.json'),{
                    'records':records,'cap':ledger.totals(),'tariff':TARIFF,'workers':workers,'plan_sha256':plan_sha})
        print(json.dumps({'done':len(records),'cap':ledger.totals(),'unknown_or_unstarted':sum(r['status']not in {'success','immutable_existing_success_reuse'}for r in records)}),flush=True)
        if any(r['status']not in {'success','immutable_existing_success_reuse'}for r in records):raise RuntimeError('Incomplete, no automatic paid resubmission')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--plan',required=True);p.add_argument('--data-transfer-approval',required=True);p.add_argument('--workers',type=int,choices=(1,2,3),default=3)
    a=p.parse_args();collect(a.plan,a.data_transfer_approval,a.workers)
