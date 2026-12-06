"""Content-risk-gated real original-A recovery; zero new network submissions.

The completed, frozen genuine-P2 phase is an actual route observation, never a
reference answer. Decisions are recomputed from its own S6 and final page, sealed
on disk before any selected original receipt is opened. All old original raw
directories remain forbidden even for selected pages: verified ledger receipts
are materialized only under this independent experiment.
"""
from __future__ import annotations
import argparse
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import copy
import json
from pathlib import Path
import subprocess
import sys
import unicodedata

from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.core.scheduler import source_audit
from ocr_suite.rules import retry
from ocr_suite.rules.quality import quality_guards
from ..run import deny_original_raw
from . import source_rules as SC

ROOT=Path(__file__).resolve().parents[4]
BASE=ROOT/'test_run/v2_cost_round6/p2_shared_view'
FIRST=ROOT/'test_run/v2_cost_round6/qr_reread_pipeline/QR_R_guarded_winner_v1'
STABLE=ROOT/'test_run/v2_cost_round4/integrated_1_1/runs'
PROTOCOL={
 'name':'risk_gated_actual_original_A:1.0',
 'development_after_seen_failures':True,'new_blind_gold':False,'new_API_calls':0,
 'phase_A':'Actual P2 single main plus real packed/guarded P2 coverage, vertical and reread observations; exact physical parents and guarded singles tracked by firstpass provenance',
 'selection':'Own S6 minus own derived-late-final normalized character multiset; critical is CJK+digits, all_alnum is all Unicode alphanumeric. OR unchanged original v3_layers.is_tax_form(own S6). No filename/page ID list or original response/old final/reference in gate',
 'gate_timing':'Persist and hash decisions plus planned physical identities before selected original ledger read; runtime get_request checks selected identities and sealed decisions',
 'variants':'critical_or_tax / all_alnum_or_tax X main_only / main_plus_coverage; no cherry-picking after scores',
 'coverage':'main_plus_coverage reselects original coverage from actual newly retained main; exact source bitmap/metas/scale/missing must match the paid historical request before reuse',
 'consistency':'Third original alternative only where a real independent original main exists; derived pages retain only genuine P2 plus fused C',
 'source_constraints':'Source-CV/B-cell header order and actual B+P2 identifier boundary only; defective post-hoc formal section-index fuse is excluded',
 'quality':'Development candidate; unchanged strict references and full167 source/content regression required',
 'old_original_raw_paths':'Always denied; selected genuine observations obtained only through ledger identity and input verification',
 'production_modified':False,'reference_modified':False,
}


def norm(text):return ''.join(c for c in unicodedata.normalize('NFKC',text or '') if not c.isspace())
def page_bag(page):return Counter(norm(''.join(s.get('text') or '' for s in page['sections'])))


def select(s6,final,gate_kind,is_tax):
    loss=page_bag(s6)-page_bag(final)
    if gate_kind=='critical_or_tax':chosen={c:n for c,n in loss.items() if c.isdigit() or '\u3400'<=c<='\u9fff'}
    elif gate_kind=='all_alnum_or_tax':chosen={c:n for c,n in loss.items() if c.isalnum()}
    else:raise ValueError('Unknown gate')
    tax=bool(is_tax(s6))
    return {'selected':bool(chosen or tax),'deleted_character_counts':chosen,'actual_S6_tax_form_consumer':tax,
            'gate_kind':gate_kind,'selection_reads_original_observation':False,'selection_reads_old_final_or_reference':False}


def describe_request(request,state):
    key=G.identity(request)[0];receipt=Path(state)/'responses'/(key+'.json')
    return {'request_id':request['request_id'],'request_key_sha256':key,'endpoint':request['endpoint'],
            'receipt_file':{'path':str(receipt),'sha256':E.sha(receipt)},
            'input_file':{'path':request['image_path'],'sha256':request['input_sha256']},
            'canonical_input_file':{'path':request['canonical_image_path'],'sha256':request['canonical_sha256']},
            'scale_to_canonical':request['scale_to_canonical'],'params':request['params']}


class GatedReceipts:
    def __init__(self,state,decision_file,allowed_keys):
        self.cache=LedgerReceiptCache(state);self.file=Path(decision_file);self.sha=E.sha(self.file);self.allowed=set(allowed_keys);self.reads=[]
    def get(self,request):
        if E.sha(self.file)!=self.sha:raise ValueError('Frozen decision changed')
        key=G.identity(request)[0]
        if key not in self.allowed:raise ValueError('Original request not admitted by frozen pre-response risk gate')
        value=self.cache.get_request(request,verify_input=True)
        self.reads.append({'request_id':request['request_id'],'request_key_sha256':key,'decision_sha256':self.sha})
        return value


def mixed_view(original,staged,decisions,base,supp,sources,mode,state,work,phase_a_files):
    import cv2
    import numpy as np
    import opt2_scheme_a_call as A
    from baidu_ocr.blind20_local import load_bgr,text_segments
    source_summary=E.read_json(Path(original['orig_scheme_a'])/'call_summary.json')
    original_pages={int(p['page']):p for p in source_summary['pages']}
    derived=E.read_json(Path(staged['orig_scheme_a'])/'call_summary.json')
    out=work/'mixed_original_consumer';(out/'raw').mkdir(parents=True,exist_ok=True)
    (out/'renders').symlink_to((Path(original['orig_scheme_a'])/'renders').resolve(),target_is_directory=True)
    allowed=[];plans={}
    for q,d in decisions.items():
        if not d['selected']:continue
        main=next(r for r in base if r.get('file_id',r.get('segment'))==original['tag'] and r['kind']=='scheme_a_main' and '_orig_scheme_a_' in r['request_id'] and int(r['page'])==int(q))
        cov=[r for r in supp if r.get('segment')==original['tag'] and r['kind']=='coverage_retry' and int(r['page'])==int(q) and sources[r['request_id']]['scheme_a']=='orig_scheme_a'] if mode=='main_plus_coverage' else []
        if len(cov)>1:raise ValueError('Ambiguous source coverage')
        plans[q]=(main,cov);allowed.extend([main]+cov)
    decision_file=work/'risk_decisions_before_original.json'
    E.write_json(decision_file,{'protocol':PROTOCOL,'decisions':decisions,'recovery_mode':mode,
        'planned_original_requests':[{'request_id':r['request_id'],'key':G.identity(r)[0]} for r in allowed],
        'phase_A_inputs':{str(p):E.sha(p) for p in phase_a_files},'page_map':original['page_map']})
    cache=GatedReceipts(state,decision_file,[G.identity(r)[0] for r in allowed]);pages=[];used=[];independent_pages=set()
    for derived_pg in derived['pages']:
        q=str(derived_pg['page']);page=int(q)
        if q not in plans:
            pg=copy.deepcopy(derived_pg);pg['observation_policy']='derived_P2_consumer_view_not_original_API'
            for name in [f'p{page:02d}_main_accurate.json',f'p{page:02d}_retry_mapped.json']:
                path=Path(staged['orig_scheme_a'])/'raw'/name
                if path.exists():(out/'raw'/name).write_bytes(path.read_bytes())
            pages.append(pg);continue
        request,cov=plans[q];pg=copy.deepcopy(original_pages[page]);main=retry._canonical_response(cache.get(request),request)
        shared=derived_pg['shared_observation'];p2_keys={shared['actual_main_request_key_sha256']}
        if shared.get('actual_coverage_identity'):p2_keys.add(shared['actual_coverage_identity']['request_key_sha256'])
        original_keys={G.identity(r)[0] for r in [request]+cov};independent=bool(original_keys-p2_keys)
        if independent:independent_pages.add(q)
        record={'policy':'actual_original_API_after_risk_gate','main':describe_request(request,state),'coverage':None,
            'risk_decision':{'path':str(decision_file),'sha256':cache.sha,'local_page':q,'predicate':decisions[q]},
            'source_image_ref':{'path':pg['image_ref'],'sha256':E.sha(pg['image_ref'])},
            'canonical_frame':'unchanged_original_summary_pixels_via_request.scale_to_canonical',
            'independent_from_actual_P2':independent,'actual_P2_request_keys':sorted(p2_keys),
            'actual_original_request_keys':sorted(original_keys),'distinct_text_observation_request_keys':sorted(p2_keys|original_keys),
            'recovery_mode':mode}
        main['_actual_original_recovery']=record;main['_observation_policy']='actual_original_API_after_risk_gate'
        E.write_json(out/'raw'/f"p{page:02d}_main_{request['endpoint']}.json",main);used.append(request['request_id'])
        pg.update(main_ok=True,n_words_main=len(main.get('words_result') or []));pg['route']['api']=request['endpoint']
        image=load_bgr(pg['image_ref']);segments,mask=text_segments(image,seal_boxes=pg['route']['seal_boxes']);need=[s for s in segments if not s['in_seal']]
        before=A.coverage(need,mask,main.get('words_result') or [],image.shape);missing=[s for s in before if not s['covered']]
        mapped=[]
        if mode=='main_plus_coverage' and bool(cov)!=bool(missing):raise ValueError('Actual original main coverage selection changed')
        if cov:
            r=cov[0];s=sources[r['request_id']];canvas,metas,scale=A.build_composite(image,[x['bbox'] for x in missing])
            if canvas.shape[0]>8000:
                factor=8000/canvas.shape[0];canvas=cv2.resize(canvas,None,fx=factor,fy=factor)
                for m in metas:m['dst']=[v*factor for v in m['dst']]
                scale*=factor
            expected=cv2.imread(r['canonical_image_path'])
            if expected is None or not np.array_equal(canvas,expected) or metas!=s['metas'] or scale!=s['scale'] or missing!=s['missing']:raise ValueError('Newly selected original coverage identity or geometry differs')
            mapped=A.map_back(retry._canonical_response(cache.get(r),r).get('words_result') or [],metas,scale)
            E.write_json(out/'raw'/f'p{page:02d}_retry_mapped.json',mapped);used.append(r['request_id']);record['coverage']=describe_request(r,state)
        after=A.coverage(need,mask,(main.get('words_result') or [])+mapped,image.shape)
        pg['coverage']={'expected_line_boxes':len(need),'covered_first_pass':sum(x['covered'] for x in before),'missing_first_pass':len(missing),
            'retry':{'retry_api':'accurate','n_retry_words':len(mapped),'n_missing_after':sum(not x['covered'] for x in after)} if cov else None,
            'still_missing':[x for x in after if not x['covered']],'seal_region_boxes_excluded':sum(x['in_seal'] for x in segments),
            'recovery_policy':mode}
        pg['observation_policy']='actual_original_API_after_risk_gate';pg['actual_recovery']=record;pages.append(pg)
        # Write the final complete actual provenance after coverage is known.
        main['_actual_original_recovery']=record;E.write_json(out/'raw'/f"p{page:02d}_main_{request['endpoint']}.json",main)
    E.write_json(out/'call_summary.json',{'pages':pages,'observation_policy':'mixed_page_specific_actual_or_derived','protocol':PROTOCOL})
    E.write_json(work/'original_receipt_access_audit.json',cache.reads)
    return {**staged,'orig_scheme_a':str(out)},used,cache.sha,independent_pages


@contextmanager
def independent_alternatives(actual_pages):
    import consistency_check as C
    original=C.check_pred;audits=[]
    def check(pred,alts_of=None,reread=None):
        def alternatives(page):
            values=alts_of(page) if alts_of else [];actual=str(page) in actual_pages;kept=list(values if actual else values[:2])
            audits.append({'page':str(page),'actual_independent_original':actual,'input_alternatives':len(values),'kept_alternatives':len(kept)})
            return kept
        return original(pred,alternatives,reread)
    C.check_pred=check
    try:yield audits
    finally:C.check_pred=original


def worker(config,tag):
    E.install_offline_guard();selected=E.prepare_modules(config['source_root']);import v3_layers as V
    first=Path(config['first_pass']);first_work=first/'intermediate'/tag;work=Path(config['out'])/'intermediate'/tag;work.mkdir(parents=True,exist_ok=True)
    source=next(s for s in E.contract(config['contract'])['segments'] if s['tag']==tag)
    base=G.load_request_plan(config['request_plan']);supp=G.load_request_plan(config['supplemental_plan']);api=E.read_json(config['supplemental_plan']);sourcepath=Path(api['source_plan'])
    if E.sha(sourcepath)!=api['source_plan_sha256']:raise ValueError('Supplemental source changed')
    sources={r['request_id']:r for r in E.read_json(sourcepath)['requests']}
    with deny_original_raw(config['all_original_raw_prefixes']) as denied:
        staged=E.read_json(first_work/'execution_segment.json');c=E.read_json(first_work/'baseline_c.json')
        E.write_json(work/'baseline_c.json',c)
        steps=E.read_json(first_work/'round3_steps.json');s6=steps['S6_竖排融合'];first_pages=E.read_json(first_work/'prediction.json')['pages']
        decisions={q:select(s6[q],first_pages[pid],config['gate_kind'],V.is_tax_form) for q,pid in source['page_map'].items()}
        staged,extra,decision_sha,independent=mixed_view(source,staged,decisions,base,supp,sources,config['recovery_mode'],config['state_dir'],work,
            [first_work/'round3_steps.json',first_work/'prediction.json',first_work/'execution_segment.json'])
        from experiments.v2_cost_round5.cross_page_pack.joint import checked_lines
        checked_lines(first_work/'lines',work/'lines',source['pdf'])
        actual={q for q,d in decisions.items() if d['selected']}
        with quality_guards(work/'quality',certificate=True,table=True,page_map=source['page_map']),independent_alternatives(independent) as alt:
            with SC.header_guard(staged,work):pred,log=E.run_v2(c,staged,selected,work)
            pred,boundary=SC.identifier_boundaries(pred,staged,work)
        if E.read_json(work/'round3_steps.json')!=steps:raise ValueError('Recovery changed upstream actual B/P2/U/R/S6')
        pages={pid:{**pred[q],'text':'\n'.join(s.get('text') or '' for s in pred[q]['sections'])} for q,pid in source['page_map'].items()}
        report={'tag':tag,'actual_original_page_ids':[source['page_map'][q] for q in sorted(actual,key=int)],'decisions_sha256':decision_sha,
            'request_ids':sorted(set(E.read_json(first_work/'report.json')['request_ids']+extra)),'added_original_request_ids':extra,
            'upstream_S6_equal_actual_first_pass':True,'original_raw_paths_denied':True,'original_raw_denials':denied,
            'original_ledger_reads_only_after_frozen_gate':E.read_json(work/'original_receipt_access_audit.json'),
            'source_header_constraints':E.read_json(work/'source_header_constraint.json'),'identifier_boundaries':boundary,'consistency_alternative_audit':alt,'new_API_calls':0}
        E.write_json(work/'prediction.json',{'pages':pages});E.write_json(work/'execution_segment.json',staged);E.write_json(work/'report.json',report)


def run(cohort,gate_kind,recovery_mode,out=None,workers=2):
    first=FIRST/cohort;config=E.read_json(first/'config.json');output=Path(out or BASE/'adaptive_original_recovery/sequential_main_v1'/gate_kind/recovery_mode/cohort).resolve()
    if not output.is_relative_to((BASE/'adaptive_original_recovery').resolve()) or output.exists():raise ValueError('Use a fresh adaptive output inside its experiment')
    output.mkdir(parents=True)
    config.update(out=str(output),first_pass=str(first),gate_kind=gate_kind,recovery_mode=recovery_mode)
    E.write_json(output/'config.json',config);E.write_json(output/'protocol_before_prediction.json',PROTOCOL)
    files=[Path(__file__).resolve(),Path(SC.__file__).resolve(),Path(__file__).resolve().parent.parent/'run.py']+list((ROOT/'ocr_suite').rglob('*.py'))
    files+=list(first.rglob('*.json'));frozen={str(p):E.sha(p) for p in files};E.write_json(output/'input_code_freeze.json',frozen);source=source_audit(config['source_root'])
    tags=[s['tag'] for s in E.contract(config['contract'])['segments']]
    def one(tag):
        with (output/(tag+'.log')).open('w') as log:
            result=subprocess.run([sys.executable,'-B','-m','experiments.v2_cost_round6.p2_shared_view.adaptive_original_recovery.sequential_main','worker','--config',str(output/'config.json'),'--tag',tag],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        if result.returncode:raise RuntimeError(str(output/(tag+'.log')))
        return E.read_json(output/'intermediate'/tag/'report.json')
    with ThreadPoolExecutor(max_workers=workers) as pool:reports=list(pool.map(one,tags))
    if any(E.sha(p)!=sha for p,sha in frozen.items()) or source_audit(config['source_root'])!=source:raise ValueError('Frozen inputs changed')
    pages={};segments=[]
    for tag in tags:pages.update(E.read_json(output/'intermediate'/tag/'prediction.json')['pages']);segments.append(E.read_json(output/'intermediate'/tag/'execution_segment.json'))
    E.write_json(output/'prediction.json',{'pages':pages,'version':'risk_gated_actual_original_A','new_API_calls':0,'routing_uses_reference':False})
    contract=E.read_json(config['contract']);contract['segments']=segments;E.write_json(output/'execution_contract.json',contract)
    ids=sorted({r for s in reports for r in s['request_ids']});extra=sorted({r for s in reports for r in s['added_original_request_ids']})
    E.write_json(output/'request_schedule.json',{'request_ids':ids,'added_original_request_ids':extra})
    # Independent old-final comparison is deliberately after decisions, receipts,
    # materialization, replay and final prediction have all been sealed.
    baseline=E.read_json(STABLE/cohort/'prediction.json')['pages']
    r={'status':'completed_development_candidate','cohort':cohort,'gate_kind':gate_kind,'recovery_mode':recovery_mode,'pages':len(pages),
       'changed_page_ids':[pid for pid in pages if pages[pid]!=baseline[pid]],'seal_changed_page_ids':[pid for pid in pages if pages[pid].get('seal')!=baseline[pid].get('seal')],
       'actual_original_page_ids':[p for r in reports for p in r['actual_original_page_ids']], 'added_original_requests':len(extra),
       'upstream_B_P2_U_R_S6_unchanged':True,'original_raw_payload_reads':0,'original_observations_only_by_frozen_gate':True,'new_API_calls':0}
    E.write_json(output/'report.json',r);print(json.dumps(r,ensure_ascii=False));return r


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['run','worker']);p.add_argument('--cohort',choices=['original','external','holdout']);p.add_argument('--gate-kind',choices=['critical_or_tax','all_alnum_or_tax']);p.add_argument('--recovery-mode',choices=['main_only','main_plus_coverage']);p.add_argument('--out');p.add_argument('--workers',type=int,default=2);p.add_argument('--config');p.add_argument('--tag');a=p.parse_args()
    if a.action=='worker':worker(E.read_json(a.config),a.tag)
    else:run(a.cohort,a.gate_kind,a.recovery_mode,a.out,a.workers)
