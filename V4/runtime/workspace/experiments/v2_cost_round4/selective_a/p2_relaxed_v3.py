"""Reprice relaxed cheap-P2 proposals with the independent v3 whole-page proof."""
from __future__ import annotations
import argparse
import types
from pathlib import Path
from . import p2_relaxed as L, confidence_bound_v3 as V
from . import adapter as ORIGINAL_ADAPTER, p2_replan as ORIGINAL_PLANNER, relaxed_router as RELAXED

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/"test_run/v2_cost_round4/selective_a/p2_relaxed_v3_plans"


def plan_cohort(cohort,mode):
    router=RELAXED.frozen_router_namespace(mode)
    adapter=L.namespace(ORIGINAL_ADAPTER,"_relaxed_v3_A_adapter");adapter.R=router
    planner=L.namespace(ORIGINAL_PLANNER,"_relaxed_v3_P2_planner");planner.A=adapter;planner.R=router;planner.OUT=OUT
    old_retry=planner.retry
    proxy=types.ModuleType("_v3_dual_consumer_proof_proxy")
    proxy.plan_segment=lambda sg,selected,out:V.plan_segment(sg,selected,out,consumer_format=True)
    proxy.before_reread=old_retry.before_reread
    planner.retry=proxy
    return planner.plan_cohort(cohort,mode)


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--cohort",choices=["original","external","holdout"],required=True)
    p.add_argument("--mode",choices=list(RELAXED.PRESETS),default="relaxed_99_97_85");a=p.parse_args();plan_cohort(a.cohort,a.mode)
