"""Run new v3 proof scan without changing the other agent's v2 modules."""
from pathlib import Path
import types
from . import confidence_bound_v3 as V
import experiments.v2_cost_round4.consensus_reread.run as SOURCE


if __name__=="__main__":
    module=types.ModuleType("_isolated_confidence_v3_scan")
    module.__file__=SOURCE.__file__;module.__package__=SOURCE.__package__
    exec(compile(Path(SOURCE.__file__).read_text(encoding="utf-8"),SOURCE.__file__,"exec"),module.__dict__)
    module.OUT=Path(__file__).resolve().parents[3]/"test_run/v2_cost_round4/selective_a/proof_v3"
    module.run("confidence_bound_v3",adapter=V)
