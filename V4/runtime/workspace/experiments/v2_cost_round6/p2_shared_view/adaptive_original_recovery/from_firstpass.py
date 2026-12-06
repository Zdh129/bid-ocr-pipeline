"""Apply the frozen recovery protocol to a fresh genuine first-pass state.

This wrapper changes no frozen route source. The worker's existing config
first_pass path selects its actual S6/final/materialized views, so risk decisions
are computed again instead of importing any previous decision/page list.
"""
import argparse
from pathlib import Path
from ocr_suite.core import engine as E
from . import run as A


def run(firstpass,cohort,label,gate_kind,recovery_mode,workers=2):
    firstpass=Path(firstpass).resolve()
    for name in ['prediction.json','execution_contract.json','report.json','config.json']:
        if not (firstpass/cohort/name).is_file():raise ValueError('Completed actual first-pass artifact required: '+name)
    output=A.BASE/'adaptive_original_recovery'/label/gate_kind/recovery_mode/cohort
    before={'wrapper_path':str(Path(__file__).resolve()),'wrapper_sha256':E.sha(__file__),
        'firstpass_root':str(firstpass),'previous_risk_decisions_or_page_lists_reused':False,
        'firstpass_artifact_sha256':{name:E.sha(firstpass/cohort/name) for name in ['prediction.json','execution_contract.json','report.json','config.json']}}
    E.write_json(output.parent/(cohort+'_wrapper_before_prediction.json'),before)
    # The original worker subprocess receives this exact path through config.
    A.FIRST=firstpass
    result=A.run(cohort,gate_kind,recovery_mode,str(output),workers)
    if E.sha(__file__)!=before['wrapper_sha256'] or any(E.sha(firstpass/cohort/name)!=sha for name,sha in before['firstpass_artifact_sha256'].items()):raise ValueError('First-pass wrapper/input changed during recovery')
    E.write_json(output/'new_firstpass_wrapper.json',{
        'wrapper_path':str(Path(__file__).resolve()),'wrapper_sha256':E.sha(__file__),
        'firstpass_root':str(firstpass),'previous_risk_decisions_or_page_lists_reused':False,
        'frozen_risk_protocol':A.PROTOCOL,'gate_recomputed_from_actual_firstpass':True,
        'firstpass_artifact_sha256':{name:E.sha(firstpass/cohort/name) for name in ['prediction.json','execution_contract.json','report.json','config.json']}})
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--firstpass',required=True);p.add_argument('--cohort',choices=['original','external','holdout'],required=True);p.add_argument('--label',required=True);p.add_argument('--gate-kind',choices=['critical_or_tax','all_alnum_or_tax'],required=True);p.add_argument('--recovery-mode',choices=['main_only','main_plus_coverage'],required=True);p.add_argument('--workers',type=int,default=2);a=p.parse_args()
    run(a.firstpass,a.cohort,a.label,a.gate_kind,a.recovery_mode,a.workers)
