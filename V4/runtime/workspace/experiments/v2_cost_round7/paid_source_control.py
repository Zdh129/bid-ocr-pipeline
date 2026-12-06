"""Complete the source-only consensus experiment using the existing Baidu protocol.

The source-only frozen plan selects missing receipts, never test references.
Old successful ledger records remain immutable, even for identical input reuse.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
import fcntl
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'test_run'))
from test_run.collect_baidu import (Ledger,Collector,checked_plan,request_identity,
                                  charge_fen,atomic_json,sha)
from prepare_pipeline_cache import jpeg_for_api

OUT=ROOT/'test_run/v2_cost_round7/paid_source_control'
SOURCE_PLAN=ROOT/'test_run/v2_cost_round7/apple_vision/raw_B_consensus_v2/missing_original_A_request_plan_dry.json'


def prepare():
    if (OUT/'plan.json').exists():raise ValueError('Use existing frozen plan')
    common=json.loads((ROOT/'test_run/v2_cost_round7/source_input_manifest.json').read_text())
    pages={p['page_id']:p for p in common['pages']};requests=[]
    for source in json.loads(SOURCE_PLAN.read_text())['requests']:
        pid=source['page_id'];expected=pages[pid]
        if source['canonical_sha256']!=expected['image_sha256']or sha(source['canonical_image_path'])!=expected['image_sha256']:
            raise ValueError('source selection/input identity mismatch')
        dest=OUT/'api_images'/(pid+'.jpg');dest.parent.mkdir(parents=True,exist_ok=True)
        transform=jpeg_for_api(source['canonical_image_path'],dest,'accurate')
        request={'request_id':'R7_CONSENSUS_ORIGINAL_A_'+pid,'file_id':source['document_id'],
                 'page_id':pid,'page':source['original_page_number'],'cohort':source['cohort'],
                 'kind':'scheme_a_main','endpoint':'accurate','params':source['params'],
                 **transform,'canonical_image_path':source['canonical_image_path'],
                 'canonical_sha256':source['canonical_sha256'],
                 'canonical_raw_output':str(OUT/'mapped_raw'/(pid+'.json')),
                 'api_raw_output':str(OUT/'actual_raw'/(pid+'.json'))}
        requests.append(request)
    atomic_json(OUT/'plan.json',{'protocol':'same existing accurate source encoding/coordinate mapping',
                 'source_selection_plan_path':str(SOURCE_PLAN),'source_selection_plan_sha256':sha(SOURCE_PLAN),
                 'source_only_selection_not_gold':True,'maximum_new_CNY':len(requests)*.04,'requests':requests})
    checked_plan(OUT/'plan.json')
    atomic_json(OUT/'authorization.json',{'authorized':True,'user_task_quote':'多路线并行测试，最后进行最优方法整合；追加至60上限',
                 'destination':'aip.baidubce.com','plan_sha256':sha(OUT/'plan.json'),'hard_cap_cny':60,
                 'maximum_planned_CNY':len(requests)*.04,'same_previously_authorized167_material':True})
    print(json.dumps({'prepared_requests':len(requests),'maximum_new_CNY':len(requests)*.04,'new_API_calls':0}))


def collect():
    plan=OUT/'plan.json';requests=checked_plan(plan);auth=json.loads((OUT/'authorization.json').read_text())
    if not auth['authorized']or auth['plan_sha256']!=sha(plan):raise ValueError('authorization changed')
    if len(requests)>37:raise ValueError('Source-only experiment maximum37 missing physical requests')
    state=ROOT/'test_run/collection'
    with (state/'collector.lock').open('a')as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        ledger=Ledger(state,6000);collector=Collector(ledger,http_timeout=90);results=[]
        def process(request):
            key,ident=request_identity(request);old=ledger.get(key)
            if old and old['status']=='success':
                receipt=collector.load_receipt(key,ident)
                if not receipt:raise ValueError('Successful receipt absent')
                collector.materialize(request,receipt)
                return {'request_id':request['request_id'],'status':'immutable_existing_success_reuse','physical_key':key,'new_call':False}
            value=collector.process(request);value['physical_key']=key;value['new_call']=old is None
            return value
        with ThreadPoolExecutor(max_workers=2)as executor:
            futures=[executor.submit(process,q)for q in requests]
            for future in as_completed(futures):
                if future.cancelled():continue
                value=future.result();results.append(value)
                atomic_json(OUT/'collection.json',{'results':results,'shared_budget':ledger.totals(),
                                                  'planned_maximum_new_CNY':len(requests)*.04})
                if value['status']=='error':
                    collector.stop.set()
                    for pending in futures:
                        if not pending.running():pending.cancel()
        print(json.dumps({'statuses':{s:sum(r['status']==s for r in results)for s in {r['status']for r in results}},
                           **ledger.totals()}))
        if any(r['status']in{'error','not_started'}for r in results):raise RuntimeError('Stopped without automatic paid retries')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['prepare','collect']);a=p.parse_args()
    prepare()if a.action=='prepare'else collect()
