"""Whole original-single recovery after a sealed actual source-literal guard."""
from pathlib import Path
from ocr_suite.core import engine as E
from . import run as A
from .field_guard import PROTOCOL

PACK_PROTOCOL={**PROTOCOL,'name':'packed_original_then_paid_B_P2_numeric_guard_single_recovery:1.0'}
MAIN=Path(__file__).resolve().parents[4]/'test_run/v2_cost_round5/main_page_pack/grid9'
COVERAGE=MAIN/'causal_coverage_pack'


def mixed_view(original,staged,decisions,base,supp,sources,mode,state,work,phase_a_files):
    packed_config=E.read_json(phase_a_files[-1].parents[2]/'config.json')
    actual_first_work=Path(packed_config['first_pass'])/'intermediate'/original['tag']
    first_staged=E.read_json(actual_first_work/'execution_segment.json')
    recovered,used,sha,independent=A.mixed_view(original,first_staged,decisions,base,supp,sources,mode,state,work,phase_a_files)
    new=E.read_json(Path(recovered['orig_scheme_a'])/'call_summary.json');old=E.read_json(Path(staged['orig_scheme_a'])/'call_summary.json')
    oldpg={str(p['page']):p for p in old['pages']};folder=work/'numeric_guarded_original_consumer';(folder/'raw').mkdir(parents=True,exist_ok=True)
    (folder/'renders').symlink_to((Path(staged['orig_scheme_a'])/'renders').resolve(),target_is_directory=True)
    pages=[];all_independent=set()
    for fresh in new['pages']:
        q=str(fresh['page']);page=int(q);selected=decisions[q]['selected'];pg=fresh if selected else oldpg[q];source=Path(recovered['orig_scheme_a'] if selected else staged['orig_scheme_a'])
        for name in [f"p{page:02d}_main_{pg['route']['api']}.json",f'p{page:02d}_retry_mapped.json']:
            path=source/'raw'/name
            if path.exists():(folder/'raw'/name).write_bytes(path.read_bytes())
        pages.append(pg)
        if (pg.get('actual_recovery') or {}).get('independent_from_actual_P2'):all_independent.add(q)
    E.write_json(folder/'call_summary.json',{'pages':pages,'observation_policy':'mixed_actual_source_with_numeric_guarded_whole_single_fallback','protocol':PACK_PROTOCOL})
    return {**staged,'orig_scheme_a':str(folder)},used,sha,all_independent
