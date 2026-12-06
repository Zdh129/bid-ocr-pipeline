"""Real old-key baseline closure and explicitly hypothetical two-stage fee model."""
from __future__ import annotations
from collections import defaultdict
from pathlib import Path

from ocr_suite.core import engine as E,u_gate as G

ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'test_run/v2_cost_round4/integrated_1_1/runs'


def plan(p2_coverage_packs=7,vertical_packs=3):
    byid={};ids=set()
    for cohort in ('original','external','holdout'):
        config=E.read_json(BASE/cohort/'worker_config.json');ids|=set(E.read_json(BASE/cohort/'request_schedule.json')['request_ids'])
        for field in ('request_plan','supplemental_plan','u_plan'):
            byid.update({r['request_id']:r for r in G.load_request_plan(config[field])})
    retained=[byid[rid] for rid in ids if '_orig_scheme_a_' not in rid]
    unique={G.identity(request)[0]:request for request in retained}
    groups=defaultdict(lambda:{'unique_requests':0,'billable_units':0,'fee_fen':0})
    for request in unique.values():
        name=request['endpoint'] if request['kind']=='docparser' else request['kind']
        groups[name]['unique_requests']+=1
        groups[name]['billable_units']+=request.get('page_count',1) if request['kind']=='docparser' else 1
        groups[name]['fee_fen']+=G.price_fen(request)
    baseline=sum(G.price_fen(r) for r in unique.values())
    assert baseline==2481 and groups['coverage_retry']['fee_fen']==384 and groups['vertical']['fee_fen']==368
    modeled=baseline-groups['coverage_retry']['fee_fen']-groups['vertical']['fee_fen']+4*(p2_coverage_packs+vertical_packs)
    result={'status':'planning_only_requires_two_stage_quality_and_actual_request_repricing','configured_pages':167,
            'phase1_single_real_receipt_baseline_CNY':baseline/100,'phase1_components':dict(groups),
            'phase1_omit_original_main_and_original_coverage':True,
            'phase1_quality_admitted':False,'phase1_target_under20':baseline<2000,
            'phase2_assumed_P2_coverage_packed_calls':p2_coverage_packs,'phase2_assumed_vertical_packed_calls':vertical_packs,
            'phase2_keep_original_single_reread_unique_calls':groups['reread']['unique_requests'],
            'phase2_model_CNY_before_guards_and_downstream_changes':modeled/100,
            'room_until20_CNY':(2000-modeled)/100,
            'formula_with_new_unique_accurate_fallbacks':'modeled + 0.04*n_unique_fallbacks + changed B/U/main/reread fees; retained physical aliases deduplicate',
            'validation_not_performed_by_fee_model':['R6 shared-P2 logical original quality','P2 coverage actual packing geometry and responses','vertical packed quality','paid-anchor guard dynamic decisions','U and reread actual reselect','full source evidence export'],
            'new_API_calls':0,'no_tariff_or_quota_change':True,'truth_scope':'Exact first-stage historical physical closure, hypothetical second-stage pack counts only'}
    E.write_json(ROOT/'test_run/v2_cost_round6/paid_anchor_guard/fee_planning.json',result)
    print({key:value for key,value in result.items() if key not in {'phase1_components','validation_not_performed_by_fee_model'}})
    return result


if __name__=='__main__':plan()
