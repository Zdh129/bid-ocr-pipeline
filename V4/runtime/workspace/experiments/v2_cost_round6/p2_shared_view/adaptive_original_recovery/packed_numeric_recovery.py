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
FIRST=BASE/'adaptive_original_recovery/packed_existing_v2/all_alnum_or_tax/main_plus_coverage'
STABLE=ROOT/'test_run/v2_cost_round4/integrated_1_1/runs'
PROTOCOL={
 'name':'risk_gated_actual_original_A:1.0',
 'development_after_seen_failures':True,'new_blind_gold':False,'new_API_calls':0,
 'phase_A':'Frozen completed genuine-P2 single-receipt route; exact same source observations and S6, identified by files and SHA256',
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


from .numeric_provider import mixed_view,PACK_PROTOCOL,MAIN,COVERAGE
PROTOCOL={**PROTOCOL,**PACK_PROTOCOL}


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
        from .field_guard import decisions as numeric_decisions
        decisions=numeric_decisions(source,staged,s6,first_pages)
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
    first=FIRST/cohort;config=E.read_json(first/'config.json');output=Path(out or BASE/'adaptive_original_recovery/packed_numeric_v1'/gate_kind/recovery_mode/cohort).resolve()
    if not output.is_relative_to((BASE/'adaptive_original_recovery').resolve()) or output.exists():raise ValueError('Use a fresh adaptive output inside its experiment')
    output.mkdir(parents=True)
    config.update(out=str(output),first_pass=str(first),gate_kind=gate_kind,recovery_mode=recovery_mode,recovery_main_plan=str(MAIN/'request_plan.json'),recovery_coverage_plan=str(COVERAGE/'request_plan.json'))
    E.write_json(output/'config.json',config);E.write_json(output/'protocol_before_prediction.json',PROTOCOL)
    files=[Path(__file__).resolve(),Path(SC.__file__).resolve(),Path(__file__).parent/'numeric_provider.py',Path(__file__).resolve().parent.parent/'run.py']+list((ROOT/'ocr_suite').rglob('*.py'))
    from experiments.v2_cost_round5.main_page_pack import materialize as main_geometry
    from experiments.v2_cost_round5.cross_page_pack import moat_v2
    files += [Path(__file__).parent/'field_guard.py',MAIN/'request_plan.json',MAIN/'tile_mapping.json',COVERAGE/'request_plan.json',COVERAGE/'mapping.json',Path(main_geometry.__file__),Path(moat_v2.__file__)]
    files+=list(first.rglob('*.json'));frozen={str(p):E.sha(p) for p in files};E.write_json(output/'input_code_freeze.json',frozen);source=source_audit(config['source_root'])
    tags=[s['tag'] for s in E.contract(config['contract'])['segments']]
    def one(tag):
        with (output/(tag+'.log')).open('w') as log:
            result=subprocess.run([sys.executable,'-B','-m','experiments.v2_cost_round6.p2_shared_view.adaptive_original_recovery.packed_numeric_recovery','worker','--config',str(output/'config.json'),'--tag',tag],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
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
