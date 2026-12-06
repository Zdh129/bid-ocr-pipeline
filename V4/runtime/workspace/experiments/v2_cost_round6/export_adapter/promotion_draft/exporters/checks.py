from __future__ import annotations
from collections import Counter
from pathlib import Path
from . import common as S
from .common import norm
from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules.retry import _canonical_response
def bag(page):return Counter(norm(''.join(s.get('text') or '' for s in page['sections'])))

def risk(s6,final,kind,is_tax):
    loss=bag(s6)-bag(final)
    if kind=='critical_or_tax':chosen={c:n for c,n in loss.items() if c.isdigit() or '\u3400'<=c<='\u9fff'}
    elif kind=='all_alnum_or_tax':chosen={c:n for c,n in loss.items() if c.isalnum()}
    else:raise ValueError('Unsupported frozen risk predicate')
    tax=bool(is_tax(s6))
    return {'selected':bool(chosen or tax),'deleted_character_counts':chosen,
        'actual_S6_tax_form_consumer':tax,'gate_kind':kind,
        'selection_reads_original_observation':False,'selection_reads_old_final_or_reference':False}

def verify_gate_data(document,segment,steps,pages,kind,mode,requests,sources,is_tax):
    """Pure pre-read predicate and planned-identity verification."""
    if document.get('page_map')!=segment['page_map'] or document.get('recovery_mode')!=mode:
        raise ValueError('Risk gate page map or recovery mode changed')
    if mode not in ('main_only','main_plus_coverage'):raise ValueError('Unknown original recovery mode')
    decisions={q:risk(steps['S6_竖排融合'][q],pages[pid],kind,is_tax) for q,pid in segment['page_map'].items()}
    if document.get('decisions')!=decisions:raise ValueError('Risk selection is not the independently recomputed pre-original predicate')
    allowed={}
    for q,value in decisions.items():
        if not value['selected']:continue
        main=[r for r in requests if r['kind']=='scheme_a_main' and r.get('file_id',r.get('segment'))==segment['tag'] and int(r['page'])==int(q) and '_orig_scheme_a_' in r['request_id']]
        if len(main)!=1:raise ValueError('Risk-selected page lacks exactly one prepared original main')
        coverage=[r for r in requests if r['kind']=='coverage_retry' and r.get('segment')==segment['tag'] and int(r['page'])==int(q) and sources[r['request_id']]['scheme_a']=='orig_scheme_a'] if mode=='main_plus_coverage' else []
        if len(coverage)>1:raise ValueError('Ambiguous original coverage identity')
        allowed[q]={'main':main[0],'coverage':coverage[0] if coverage else None}
    planned=[{'request_id':r['request_id'],'key':G.identity(r)[0]} for row in allowed.values() for r in (row['main'],row['coverage']) if r]
    key=lambda x:(x['request_id'],x['key'])
    if sorted(document.get('planned_original_requests',[]),key=key)!=sorted(planned,key=key):
        raise ValueError('Original request plan differs from the pre-response risk selection')
    return decisions,allowed

def load_registry(config):
    requests=G.load_request_plan(config['request_plan'])+G.load_request_plan(config['supplemental_plan'])
    source=S.read(config['supplemental_plan']);path=Path(source['source_plan'])
    if not path.is_absolute():path=Path(config['supplemental_plan']).parent/path
    if S.sha(path)!=source['source_plan_sha256']:raise ValueError('Frozen coverage source plan SHA changed')
    sources={r['request_id']:r for r in S.read(path)['requests']}
    return requests,sources,path.resolve()

def verify_descriptor(value,request,state,cache):
    """Called only after the complete page gate has passed."""
    key=G.identity(request)[0];receipt=Path(state).resolve()/'responses'/(key+'.json')
    if not isinstance(value,dict) or not isinstance(value.get('receipt_file'),dict) or set(value['receipt_file'])!={'path','sha256'}:
        raise ValueError('Actual original descriptor missing before any original receipt read')
    digest=value['receipt_file']['sha256']
    if not isinstance(digest,str) or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):
        raise ValueError('Actual original receipt SHA declaration is invalid')
    expected={'request_id':request['request_id'],'request_key_sha256':key,'endpoint':request['endpoint'],
        'receipt_file':{'path':str(receipt),'sha256':digest},'input_file':{'path':request['image_path'],'sha256':request['input_sha256']},
        'canonical_input_file':{'path':request['canonical_image_path'],'sha256':request['canonical_sha256']},
        'scale_to_canonical':request['scale_to_canonical'],'params':request['params']}
    if value!=expected:raise ValueError('Recovered original source descriptor differs from the actual prepared receipt identity')
    S.checked_ref(value['receipt_file'])
    S.checked_ref(value['input_file']);S.checked_ref(value['canonical_input_file'])
    return _canonical_response(cache.get_request(request,verify_input=True),request)

def verify_independence(record,p2_keys,original_keys,main_keys):
    independent=bool(set(original_keys)-set(p2_keys))
    expected={'actual_P2_request_keys':sorted(p2_keys),'actual_original_request_keys':sorted(original_keys),
        'distinct_text_observation_request_keys':sorted(set(p2_keys)|set(original_keys)),'independent_from_actual_P2':independent}
    if any(record.get(k)!=v for k,v in expected.items()):raise ValueError('Physical source alias is falsely declared independent or request keys changed')
    return {'independent_original_alternative':independent,'distinct_whole_page_main_request_count':len(set(main_keys)),
        'distinct_text_observation_request_count':len(set(p2_keys)|set(original_keys)),**expected}

def coverage_geometry(pg,main,request,sources):
    """Reselect actual original coverage before opening its response."""
    import cv2
    import numpy as np
    import opt2_scheme_a_call as A
    from baidu_ocr.blind20_local import load_bgr,text_segments
    image=load_bgr(pg['image_ref']);segments,mask=text_segments(image,seal_boxes=pg['route']['seal_boxes'])
    need=[s for s in segments if not s['in_seal']]
    missing=[s for s in A.coverage(need,mask,main.get('words_result') or [],image.shape) if not s['covered']]
    if bool(request)!=bool(missing):raise ValueError('Retained original coverage no longer matches the actual-main selector')
    if not request:return None
    source=sources[request['request_id']];canvas,metas,scale=A.build_composite(image,[s['bbox'] for s in missing])
    if canvas.shape[0]>8000:
        factor=8000/canvas.shape[0];canvas=cv2.resize(canvas,None,fx=factor,fy=factor)
        for item in metas:item['dst']=[v*factor for v in item['dst']]
        scale*=factor
    expected=cv2.imread(request['canonical_image_path'])
    if expected is None or not np.array_equal(canvas,expected) or metas!=source['metas'] or scale!=source['scale'] or missing!=source['missing']:
        raise ValueError('Original coverage source pixels, selected regions or crop mapping changed')
    return {'metas':metas,'scale':scale,'missing':missing}

def check_source_refs(value):
    if isinstance(value,dict):
        if 'path' in value and 'sha256' in value and S.sha(value['path'])!=value['sha256']:raise ValueError('Mixed source changed after validation')
        if 'phase_A_inputs' in value and any(S.sha(path)!=digest for path,digest in value['phase_A_inputs'].items()):raise ValueError('First-pass risk snapshots changed after validation')
        for child in value.values():check_source_refs(child)
    elif isinstance(value,list):
        for child in value:check_source_refs(child)
