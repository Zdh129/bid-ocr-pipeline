"""P2 second-batch planning using frozen relaxed presets and original geometry."""
from __future__ import annotations
import argparse
import json
import types
from pathlib import Path
from . import adapter as ORIGINAL_ADAPTER, p2_replan as ORIGINAL_PLANNER, relaxed_router as RELAXED

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "test_run/v2_cost_round4/selective_a/p2_relaxed_plans"


def namespace(source, name):
    module = types.ModuleType(name);module.__file__ = source.__file__;module.__package__ = source.__package__
    exec(compile(Path(source.__file__).read_text(encoding="utf-8"), source.__file__, "exec"), module.__dict__)
    return module


def plan_cohort(cohort, mode):
    # Execute the frozen staging/planning source in isolated module namespaces;
    # do not monkeypatch its public module or change the original protocol.
    router = RELAXED.frozen_router_namespace(mode)
    adapter = namespace(ORIGINAL_ADAPTER, "_isolated_second_batch_adapter")
    adapter.R = router
    planner = namespace(ORIGINAL_PLANNER, "_isolated_second_batch_p2_planner")
    planner.A = adapter;planner.R = router;planner.OUT = OUT
    return planner.plan_cohort(cohort, mode)


if __name__ == "__main__":
    p = argparse.ArgumentParser();p.add_argument("--cohort", choices=["original", "external", "holdout"], required=True)
    p.add_argument("--mode", choices=list(RELAXED.PRESETS), default="relaxed_99_97_85");a=p.parse_args();plan_cohort(a.cohort,a.mode)
