"""Self-contained genuine-original adaptive consumer view; explicit actual inputs."""
from collections import Counter
from contextlib import contextmanager
import copy
from pathlib import Path
import unicodedata
from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules import retry

PROTOCOL={
 'name':'adaptive_genuine_original_after_actual_P2_firstpass:1.0',
 'phase_A':'Actual retained P2 single main plus genuinely paid packed/guarded coverage, vertical and reread observations, with full physical request lineage',
 'selection':'Own actual S6 minus own late derived-view final normalized character multiset; all_alnum includes Unicode alphanumeric, OR existing frozen tax-form consumer',
 'gate_timing':'Frozen actual-stage file hashes and selected identities before any original observation; no historical prediction/reference for runtime selection',
 'coverage':'Only after newly retained actual original main, reselect original missing/metas/scale/canonical source pixels and verify exact submitted request identity',
 'derived_original_is_independent_observation':False,'original_source_image_role':'source geometry; only selected original requests represent real original API observations',
 'old_original_raw':'Denied by workflow; verified selected ledger receipt only',
 'new_API_calls_in_replay':0,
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

