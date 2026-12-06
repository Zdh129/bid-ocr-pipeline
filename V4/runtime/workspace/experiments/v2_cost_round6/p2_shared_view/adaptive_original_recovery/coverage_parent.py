"""Original-main stays genuine single; only same-input coverage may be packed."""
from collections import defaultdict
from pathlib import Path
from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules.retry import _canonical_response
from experiments.v2_cost_round5.cross_page_pack.moat_v2 import split_payload,verify_white_moats,MappingAmbiguity
from experiments.v2_cost_round5.cross_page_pack.support_guard import check as source_support
from experiments.v2_cost_round6.paid_anchor_guard.lexical import tokens_for_word,compare,contained
from .run import ROOT,describe_request

SUP=ROOT/'test_run/v2_cost_round5/cross_page_pack'
PROTOCOL={'name':'original_single_main_packed_coverage_paid_source_guard:1.0',
 'phase_A':'Actual retained P2 single main plus real packed/guarded coverage and vertical observations; dynamic risk from its own actual S6/final',
 'original_main':'Always genuine same-input original main; no original main mosaic in this variant',
 'coverage':'Actual original-main selector reverified before matching the original SUP source canvas; no main-changed R5 causal-coverage alias',
 'guard':'Every packed mapped word must have spatial same-text support in actually paid original-main/P2-main or retained B; independent numeric/unknown-char geometry checked against retained main/B tokens; unknown or conflicting whole-crop uses true same-input coverage',
 'cascade':'Original true-direction parent probe, independently declared same-bitmap direction-off retry if that group geometry is blocked, then whole-single fallback; every probe and actual fallback counts',
 'decision_timing':'Risk first, causal source selector then packed observation, sealed source guard before old same-input coverage target read',
 'old_reference_or_original_target_as_teacher':False,'new_API_calls':0,'quality_admitted':False}


def parent_description(r,state):
    v={**r};v.setdefault('canonical_image_path',v['image_path']);v.setdefault('canonical_sha256',v['input_sha256']);v.setdefault('scale_to_canonical',{'x':1,'y':1})
    return describe_request(v,state)


class Reader:
    def __init__(self,state,work,decision_file):
        self.state=state;self.work=Path(work);self.risk=Path(decision_file);self.risksha=E.sha(self.risk);self.cache=LedgerReceiptCache(state)
        self.byid={r['request_id']:r for r in G.load_request_plan(SUP/'request_plan.json')};self.placements=E.read_json(SUP/'mapping.json')['placements']
        self.off={r['original_packed_probe_id']:r for r in G.load_request_plan(SUP/'orientation_off/request_plan.json')}
        self.groups=defaultdict(list)
        for p in self.placements:self.groups[p['packed_request_id']].append(p)
        self.cached={};self.used=[];self.audit=[]
    def fetch(self,r):
        if E.sha(self.risk)!=self.risksha:raise ValueError('Frozen risk changed')
        self.used.append(r['request_id']);return self.cache.get_request(r,verify_input=True)
    def decode(self,r,placements):
        if r['request_id'] not in self.cached:
            verify_white_moats(r,placements)
            try:self.cached[r['request_id']]=(split_payload(self.fetch(r),placements,detect_direction=r['params'].get('detect_direction','true')),None)
            except MappingAmbiguity as error:self.cached[r['request_id']]=(None,str(error))
        return self.cached[r['request_id']]
    def get(self,request,source,segment,anchor_summary,canonical_main,gated):
        import opt2_scheme_a_call as A
        q=int(request['page']);candidates=[]
        for p in self.placements:
            for a in p['source']['aliases']:
                if a['request']['request_id']==request['request_id'] and a['request'].get('segment',a['request'].get('file_id'))==segment['tag'] and G.identity(a['request'])[0]==G.identity(request)[0]:candidates.append(p)
        if len(candidates)!=1:raise ValueError('Original coverage logical identity is not one exact SUP tile')
        p=candidates[0];parent=self.byid[p['packed_request_id']];attempted=[parent['request_id']];values,problem=self.decode(parent,self.groups[parent['request_id']])
        if problem and parent['request_id'] in self.off:
            off=self.off[parent['request_id']];attempted.append(off['request_id']);values,problem=self.decode(off,self.groups[parent['request_id']]);parent=off
        decision={'protocol':PROTOCOL,'request_id':request['request_id'],'attempted_packed_ids':attempted,'geometry_problem':problem,'risk_sha256':self.risksha,'fallback_whole_same_input_coverage':bool(problem)}
        canonical=None
        if values is not None:
            canonical=_canonical_response(values[p['source_key']],request)
            # The original main has already been genuinely read and billed.
            anchor=self.work/'paid_original_main_anchor';(anchor/'raw').mkdir(parents=True,exist_ok=True)
            E.write_json(anchor/'call_summary.json',{'pages':[anchor_summary]});E.write_json(anchor/'raw'/f"p{q:02d}_main_{anchor_summary['route']['api']}.json",canonical_main)
            sg={**segment,'orig_scheme_a':str(anchor)};support=source_support(request,canonical,source,sg)
            target=anchor_summary;sx,sy=target['width_pdf']/target['width_px'],target['height_pdf']/target['height_px']
            refs=[t for word in canonical_main.get('words_result') or [] for t in tokens_for_word(word,sx,sy,'actual_paid_original_main')]
            p2pg=next(x for x in E.read_json(Path(segment['p2_scheme_a'])/'call_summary.json')['pages'] if int(x['page'])==q)
            raw=E.read_json(Path(segment['p2_scheme_a'])/'raw'/f"p{q:02d}_main_{p2pg['route']['api']}.json")
            refs += [t for word in raw.get('words_result') or [] for t in tokens_for_word(word,p2pg['width_pdf']/p2pg['width_px'],p2pg['height_pdf']/p2pg['height_px'],'actual_paid_P2_main')]
            rois=[[m['src'][0]*sx,m['src'][1]*sy,m['src'][2]*sx,m['src'][3]*sy] for m in source['metas']]
            mapped=A.map_back(canonical.get('words_result') or [],source['metas'],source['scale']);new=[t for w in mapped for t in tokens_for_word(w,sx,sy)]
            conflicts=compare(refs,new,rois);unknown=[t for t in refs if not t['geometry_resolvable'] and any(contained(t['bbox_pt'],roi) for roi in rois)]
            decision.update(source_support=support,numeric_conflicts=conflicts,unknown_geometry=unknown)
            decision['fallback_whole_same_input_coverage']=not support['accept_packed_observation'] or bool(conflicts or unknown)
        dpath=self.work/'decisions'/f'{request["request_id"]}_before_single_coverage.json';E.write_json(dpath,decision);sha=E.sha(dpath)
        if decision['fallback_whole_same_input_coverage']:
            canonical=_canonical_response(gated.get(request),request);actual=request
        else:actual=parent
        if E.sha(dpath)!=sha:raise ValueError('Frozen source guard changed')
        record={**parent_description(actual,self.state),'logical_source_request_id':request['request_id'],
            'logical_source_input':{'path':request['image_path'],'sha256':request['input_sha256']},'derived_from_packed_parent':actual['request_id']!=request['request_id'],
            'source_to_parent_box_px':p['mosaic_box'] if actual['request_id']!=request['request_id'] else None,
            'source_guard':{'path':str(dpath),'sha256':sha},'attempted_packed_request_ids':attempted}
        self.audit.append(record);return canonical,record
