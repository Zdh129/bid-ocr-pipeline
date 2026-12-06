"""Rebuild original-A coverage from packed main observations, with real inputs."""
from __future__ import annotations
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import shutil

from ocr_suite.core import engine as E, u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache, MissingReceipt, UnresolvedRequest
from ocr_suite.rules.retry import _canonical_response

ROOT = Path(__file__).resolve().parents[3]


def stage(index_path, output):
    E.install_offline_guard();E.prepare_modules(ROOT/'repo_fixed')
    import cv2
    import opt2_scheme_a_call as A
    from baidu_ocr.blind20_local import load_bgr, text_segments
    # Explicit legacy preparation helper only prepares bytes; recognition remains
    # the frozen rules. It never authenticates or submits an image.
    helper = ROOT/'test_run/prepare_pipeline_cache.py'
    spec=importlib.util.spec_from_file_location('_r5_main_actual_api_bytes',helper)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    index=E.read_json(index_path);entries=index['entries']
    out=Path(output).resolve();out.mkdir(parents=True,exist_ok=True)
    state=ROOT/'test_run/collection';cache=LedgerReceiptCache(state)
    ledger=E.read_json(state/'ledger.json');start_ledger=E.sha(state/'ledger.json')
    reports=[];all_requests=[];all_new=[];contracts={}
    for cohort in ('original','external','holdout'):
        baseline=ROOT/'test_run/v2_cost_round4/integrated_1_1/runs'/cohort
        config=E.read_json(baseline/'worker_config.json')
        contract=E.contract(baseline/'execution_contract.json')
        old_base=G.load_request_plan(config['request_plan'])
        old_supp=G.load_request_plan(config['supplemental_plan'])
        retained=set(E.read_json(baseline/'request_schedule.json')['request_ids'])
        dropped_main=[];dropped_coverage=[];pending=[];cohort_new=[]
        for sg in contract['segments']:
            changed={k:v for k,v in entries.items() if v['original_request']['file_id']==sg['tag'] and v['original_request']['cohort']==cohort}
            if not changed:continue
            pages={int(v['original_request']['page']):v for v in changed.values()}
            original=Path(sg['orig_scheme_a']);folder=out/cohort/sg['tag']/'orig_scheme_a'
            folder.mkdir(parents=True,exist_ok=True)
            # Never open eliminated original main/retry responses. Reconstruct
            # those pages solely from the actual new main receipt and selector.
            for source in original.rglob('*.json'):
                if source.parent.name=='raw' and any(source.name.startswith(f'p{p:02d}_') for p in pages):continue
                target=folder/source.relative_to(original);target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)
            if not (folder/'renders').exists():(folder/'renders').symlink_to((original/'renders').resolve(),target_is_directory=True)
            summary=E.read_json(original/'call_summary.json')
            for pg in summary['pages']:
                page=int(pg['page'])
                if page not in pages:continue
                observed=pages[page];old=observed['original_request'];rid=old['request_id']
                if E.sha(observed['path'])!=observed['sha256']:raise ValueError('Derived main observation changed')
                main=E.read_json(observed['path']);words=main.get('words_result') or []
                E.write_json(folder/'raw'/f'p{page:02d}_main_{pg["route"]["api"]}.json',main)
                dropped_main.append(rid)
                dropped_coverage += [r['request_id'] for r in old_supp if r['kind']=='coverage_retry' and r.get('segment')==sg['tag'] and int(r['page'])==page and '_orig_scheme_a_' in r['request_id']]
                image=load_bgr(pg['image_ref']);segments,mask=text_segments(image,seal_boxes=pg['route']['seal_boxes'])
                need=[s for s in segments if not s['in_seal']]
                coverage=A.coverage(need,mask,words,image.shape);missing=[s for s in coverage if not s['covered']]
                pg.update(main_ok=True,n_words_main=len(words))
                pg['coverage']={'expected_line_boxes':len(need),'covered_first_pass':len(need)-len(missing),
                   'missing_first_pass':len(missing),'retry':None,'still_missing':missing,
                   'seal_region_boxes_excluded':sum(s['in_seal'] for s in segments)}
                if not missing:
                    E.write_json(folder/'raw'/f'p{page:02d}_retry_mapped.json',[]);continue
                canvas,metas,scale=A.build_composite(image,[s['bbox'] for s in missing])
                if canvas.shape[0]>8000:
                    factor=8000/canvas.shape[0];canvas=cv2.resize(canvas,None,fx=factor,fy=factor)
                    for m in metas:m['dst']=[v*factor for v in m['dst']]
                    scale*=factor
                new_id=f'R5MC_{sg["tag"]}_orig_p{page:02d}_retry'
                canonical=out/cohort/sg['tag']/'crops'/(new_id+'.png');canonical.parent.mkdir(parents=True,exist_ok=True)
                if not cv2.imwrite(str(canonical),canvas):raise ValueError('Cannot write reselected coverage input')
                transform=mod.jpeg_for_api(canonical,canonical.parent/(new_id+'.jpg'),'accurate')
                request={'request_id':new_id,'cohort':cohort,'file_id':sg['tag'],'segment':sg['tag'],'page':page,
                   'kind':'coverage_retry','scheme_a':'orig_scheme_a','endpoint':'accurate','params':E.PARAMS,
                   **transform,'metas':metas,'scale':scale,'missing':missing,
                   'api_raw_output':str(out/'api_raw'/(new_id+'.json')),
                   'canonical_raw_output':str(out/'canonical'/(new_id+'.json'))}
                key,_=G.identity(request);request['request_key_sha256']=key
                cohort_new.append(request);all_new.append(request)
                try:payload=cache.get_request(request,verify_input=True)
                except (MissingReceipt,UnresolvedRequest):
                    pending.append(new_id);continue
                mapped=A.map_back(_canonical_response(payload,request).get('words_result') or [],metas,scale)
                E.write_json(folder/'raw'/f'p{page:02d}_retry_mapped.json',mapped)
                after=A.coverage(need,mask,words+mapped,image.shape)
                pg['coverage'].update(retry={'n_missing_before':len(missing),'retry_api':'accurate','n_retry_words':len(mapped),
                    'n_missing_after':sum(not s['covered'] for s in after),'composite':str(canonical)},still_missing=[s for s in after if not s['covered']])
            E.write_json(folder/'call_summary.json',summary)
            sg['orig_scheme_a']=str(folder)
            if any(r['segment']==sg['tag'] and r['request_id'] in pending for r in cohort_new):sg['supplemental_complete']=False
        request_index={r['request_id']:r for r in old_base+old_supp+G.load_request_plan(config['u_plan'])}
        selected=[request_index[r] for r in sorted(retained) if r not in set(dropped_main+dropped_coverage)] + cohort_new
        packed=G.load_request_plan(Path(index_path).parent.parent/'request_plan.json')
        selected += [r for r in packed if r['cohort']==cohort]
        # Every packed probe is billed, including an ownership fallback group.
        all_requests += selected
        E.write_json(out/cohort/'execution_contract.json',contract)
        E.write_json(out/cohort/'selected_requests.json',{'requests':selected})
        report={'cohort':cohort,'changed_main_pages':len(dropped_main),'dropped_main_ids':dropped_main,
          'dropped_old_coverage_ids':dropped_coverage,'reselected_coverage_ids':[r['request_id'] for r in cohort_new],
          'pending_new_coverage_ids':pending,'execution_ready':not pending,
          'old_removed_main_or_coverage_receipts_read':False,'P2_inputs_unchanged':True}
        E.write_json(out/cohort/'report.json',report);reports.append(report);contracts[cohort]=str(out/cohort/'execution_contract.json')
    unique={G.identity(r)[0]:r for r in all_requests}
    missing={G.identity(r)[0]:r for r in all_new if G.identity(r)[0] not in ledger['requests']}
    result={'status':'actual_main_staged_coverage_replanned','reports':reports,'contracts':contracts,
       'reselected_coverage_requests':len(all_new),'missing_coverage_unique':len(missing),
       'maximum_new_missing_coverage_CNY':sum(G.price_fen(r) for r in missing.values())/100,
       'cold_main_only_API_CNY':sum(G.price_fen(r) for r in unique.values())/100,
       'ledger_unchanged':E.sha(state/'ledger.json')==start_ledger,'recognition_executed':False}
    E.write_json(out/'new_coverage_request_plan.json',{'requests':all_new})
    E.write_json(out/'report.json',result)
    print(json.dumps({k:v for k,v in result.items() if k not in ('reports','contracts')},ensure_ascii=False))
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--index',required=True);p.add_argument('--out',required=True)
    a=p.parse_args();stage(a.index,a.out)
