"""Budget-capped official DeepSeek collector sharing the existing Baidu ledger.

No automatic resend. Unknown submissions retain their full reservation. Exact
supplier costs are separate from conservatively rounded integer-fen cap charges.
"""
from __future__ import annotations
import argparse
from decimal import Decimal, ROUND_CEILING
import fcntl
import hashlib
import json
from pathlib import Path
import time

import requests
from test_run.collect_baidu import atomic_json, Ledger
from .access import headers, BASE_URL

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT/'test_run/collection'
TARIFF = {'currency': 'CNY', 'flash_peak_uncached_input_per_million': '2',
          'flash_peak_output_per_million': '8', 'ocr_per_page': '0.0015',
          'source': 'https://api-docs.deepseek.com/zh-cn/quick_start/pricing/',
          'frozen_client_date': '2026-11-25', 'cache_or_offpeak_saving_claimed': False}


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def value_digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def ceil_fen(value):return int((Decimal(value)*100).to_integral_value(rounding=ROUND_CEILING))


def identity(request):
    data={'provider':'deepseek','official_host':'api.deepseek.com','endpoint':request['endpoint'],
          'input_sha256':request['input_sha256'],'params':request['params']}
    return value_digest(data),data


def bound(request):
    if request['kind']=='deepseek_ocr':return Decimal(request['page_count'])*Decimal('0.0015')
    if request['kind']!='deepseek_chat' or request['params']['model']!='deepseek-flash':
        raise ValueError('No approved tariff for this request kind/model')
    body=json.loads(Path(request['input_file']).read_text())
    if body.get('thinking')!={'type':'disabled'}:raise ValueError('This cost-bound protocol requires explicit non-thinking mode')
    # UTF8 bytes conservatively exceed normal text-token count. Vision adds at
    # most1024/input image according to the frozen official Vision guide.
    text_bytes=0;images=0
    for message in body['messages']:
        content=message.get('content') or ''
        if isinstance(content,str):text_bytes+=len(content.encode())
        else:
            for item in content:
                if item['type']=='text':text_bytes+=len(item['text'].encode())
                elif item['type']=='image_url':images+=1
                else:raise ValueError('Unpriced content modality')
    maximum_input=text_bytes+images*1024+2048
    return (Decimal(maximum_input)*2+Decimal(body['max_tokens'])*8)/1_000_000


def settle_cost(request,response):
    if request['kind']=='deepseek_ocr':
        if response.get('object')!='ocr.result' or int(response['page_count'])!=int(request['page_count']):
            raise ValueError('Actual OCR page count differs from prepared physical source')
        pages=response['pages']
        if len(pages)!=int(request['page_count']) or [p['index'] for p in pages]!=list(range(len(pages))):
            raise ValueError('Missing/reordered OCR physical pages')
        return Decimal(response['page_count'])*Decimal('0.0015'), {'page_count':response['page_count'],'token_usage_not_billing':response.get('usage')}
    model=response.get('model','')
    if model not in {'deepseek-flash','deepseek-v4.1-flash-1017','DeepSeek-V4.1-Flash-1017'}:
        raise ValueError('Unrecognized returned model; preserve reservation instead of guessing tariff')
    usage=response.get('usage') or {};prompt=usage.get('prompt_tokens');completion=usage.get('completion_tokens')
    if type(prompt) is not int or type(completion) is not int or prompt<0 or completion<0:
        raise ValueError('No complete provider token usage; preserve reservation')
    return (Decimal(prompt)*2+Decimal(completion)*8)/1_000_000, {'returned_model':model,'usage':usage,
          'cold_input_policy':'all actual prompt tokens at peak cache-miss rate; reasoning included in provider completion_tokens'}


def collect(plan,selection=None,live=False,data_transfer_approval=None):
    plan=Path(plan).resolve();prepared=json.loads(plan.read_text());requests_=prepared['requests']
    if selection:
        ids=set(json.loads(Path(selection).read_text())['request_ids']);requests_=[r for r in requests_ if r['request_id'] in ids]
        if {r['request_id'] for r in requests_}!=ids:raise ValueError('Unknown selected request IDs')
    for request in requests_:
        if request['endpoint'] not in {'/v1/tools/ocr','/chat/completions'}:raise ValueError('Only official approved endpoint paths are permitted')
        if digest(request['input_file'])!=request['input_sha256']:raise ValueError('Prepared input changed')
    if not live:
        print(json.dumps({'dry_run':True,'requests':len(requests_),'maximum_bound_CNY':str(sum((bound(r) for r in requests_),Decimal(0))),
                          'integer_fen_reservations':sum(ceil_fen(bound(r)) for r in requests_)},ensure_ascii=False));return
    # Separate a spending cap from authorization to transfer actual source data.
    # A desktop automatic review rejected the first attempted invocation before
    # process execution. Until the user's explicit answer is recorded, no source
    # PDF, raster crop or recognition text may be submitted to this provider.
    if not data_transfer_approval:
        raise ValueError('Source-data transfer approval or synthetic-only scope record required')
    approval_path=Path(data_transfer_approval).resolve()
    approval=json.loads(approval_path.read_text())
    real_source_allowed=(approval.get('status')=='user_explicitly_approved' and
        approval.get('destination')=='api.deepseek.com' and approval.get('user_quote') and
        {'source_PDF','source_image_crops','recognition_text'}.issubset(set(approval.get('allowed_materials',[]))))
    synthetic_only=(approval.get('status')=='task_authorized_synthetic_test_only' and
        approval.get('destination')=='api.deepseek.com' and approval.get('plan_sha256')==digest(plan) and
        prepared.get('data_classification')=='generated_synthetic_only_no_real_source_data' and
        all(r.get('data_classification')=='generated_synthetic_only_no_real_source_data' for r in requests_))
    if not (real_source_allowed or synthetic_only):
        raise ValueError('Approval record does not cover this source-data transfer')
    records=[];plan_sha=digest(plan);started=time.time()
    with (STATE/'collector.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        ledger=Ledger(STATE,6000)
        atomic_json(plan.parent/('authorization_'+plan.stem+'.json'),{'user_authorization':'多路线并行测试，最后进行最优方法整合；追加至60上限',
           'plan_sha256':plan_sha,'collector_sha256':digest(__file__),
           'data_transfer_approval_path':str(approval_path),'data_transfer_approval_sha256':digest(approval_path),
           'total_shared_cap_fen':6000,'official_only':True,'time_unix':started,'new_ledger_created':False})
        session=requests.Session();session.mount('https://',requests.adapters.HTTPAdapter(max_retries=0))
        auth=headers()
        for request in requests_:
            if digest(plan)!=plan_sha:raise ValueError('Sealed plan changed during collection')
            key,ident=identity(request);old=ledger.get(key)
            if old:
                records.append({'request_id':request['request_id'],'key':key,'status':'existing_'+old['status'],'new_call':False})
                if old['status']!='success':
                    print(json.dumps(records[-1]),flush=True)
                    continue
                receipt=STATE/'responses'/(key+'.json')
                if digest(receipt)!=old['response_sha256']:raise ValueError('Existing actual receipt changed')
                print(json.dumps(records[-1]),flush=True);continue
            maximum=bound(request);reserved=ceil_fen(maximum)
            with ledger.lock:
                exposure=sum(r.get('committed_fen',0)+r.get('reserved_fen',0) for r in ledger.data['requests'].values())
                if exposure+reserved>ledger.cap:raise RuntimeError('Shared cumulative research cap reached before submission')
                ledger.data['requests'][key]={**ident,'key':key,'request_ids':[request['request_id']],
                   'status':'reserved','units':request.get('page_count',1),'cost_fen':reserved,'reserved_fen':reserved,'committed_fen':0,
                   'created_at':time.time(),'updated_at':time.time(),'maximum_supplier_cost_CNY':str(maximum),'tariff':TARIFF,
                   'rounding_policy':'budget cap uses integer-fen ceiling; exact modeled CNY stored separately',
                   'original_plan_file':str(plan),'original_plan_sha256':plan_sha,'source_input_file':str(Path(request['input_file']).resolve())}
                ledger.save()
            try:
                if digest(request['input_file'])!=request['input_sha256']:raise ValueError('Prepared source changed after reservation')
                if request['kind']=='deepseek_ocr':
                    with Path(request['input_file']).open('rb') as stream:
                        response=session.post(BASE_URL+request['endpoint'],headers=auth,
                           files={'file':(Path(request['input_file']).name,stream,'application/pdf')},
                           data={'purpose':request['params']['purpose']},timeout=(20,210))
                else:
                    body=json.loads(Path(request['input_file']).read_text())
                    response=session.post(BASE_URL+request['endpoint'],headers=auth,json=body,timeout=(20,120))
                # Preserve the received response before validating model/usage.
                # An unfamiliar response must remain auditable, not disappear
                # merely because its fee cannot yet be settled. No auth headers
                # or credential-bearing configuration is persisted.
                try:
                    payload=response.json()
                except ValueError:
                    payload={'non_JSON_response_text':response.text}
                attempt_receipt=STATE/'attempts_deepseek'/(key+'.json')
                atomic_json(attempt_receipt,{'provider':'deepseek','request_id':request['request_id'],
                    'key':key,'identity':ident,'http_status':response.status_code,
                    'response':payload,'received_at':time.time()})
                ledger.update(key,attempt_response_file=str(attempt_receipt),
                              attempt_response_sha256=digest(attempt_receipt),http_status=response.status_code)
                if response.status_code!=200:raise RuntimeError('HTTP_'+str(response.status_code))
                if 'error' in payload:raise RuntimeError('Provider_error_object')
                exact,usage=settle_cost(request,payload);cost=ceil_fen(exact)
                if cost>reserved:raise ValueError('Actual token usage exceeds conservative reservation')
                receipt=STATE/'responses'/(key+'.json')
                atomic_json(receipt,{'provider':'deepseek','request_id':request['request_id'],'key':key,'identity':ident,
                   'response':payload,'usage_and_cost_evidence':usage,'modeled_peak_uncached_cost_CNY':str(exact),
                   'received_at':time.time(),'account_invoice_verified':False})
                with ledger.lock:
                    ledger.data['requests'][key].update(status='success',cost_fen=cost,committed_fen=cost,reserved_fen=0,
                       actual_model_cost_CNY_decimal=str(exact),response_sha256=digest(receipt),response_file=str(receipt),
                       usage_and_cost_evidence=usage,updated_at=time.time())
                    ledger.save()
                records.append({'request_id':request['request_id'],'key':key,'status':'success','new_call':True,
                                'exact_modeled_CNY':str(exact),'budget_charged_fen':cost})
            except Exception as exc:
                ledger.update(key,status='unknown_or_failed_no_resend',error_type=type(exc).__name__)
                records.append({'request_id':request['request_id'],'key':key,'status':'unknown_or_failed_no_resend','new_call':True,'error_type':type(exc).__name__})
                print(json.dumps(records[-1]),flush=True)
                atomic_json(plan.parent/('collection_'+plan.stem+'.json'),{'records':records,'cap':ledger.totals(),'tariff':TARIFF})
                # Do not burn all planned requests if configuration/provider fails.
                raise RuntimeError('Stopped after ambiguous/failed request; reservation retained, no resend') from None
            print(json.dumps(records[-1]),flush=True)
            atomic_json(plan.parent/('collection_'+plan.stem+'.json'),{'records':records,'cap':ledger.totals(),'tariff':TARIFF})
            time.sleep(.12)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--plan',required=True);p.add_argument('--selection');p.add_argument('--live',action='store_true');p.add_argument('--data-transfer-approval')
    a=p.parse_args();collect(a.plan,a.selection,a.live,a.data_transfer_approval)
