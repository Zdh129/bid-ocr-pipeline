"""Sequential recovery workers over this invocation's actual first-pass output."""
from pathlib import Path
from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.rules.quality import quality_guards
from .shared import deny_original_raw
from .helpers import checked_lines
from . import adaptive as A,sequential as Q,source_constraints as SC


def worker(config,tag,phase):
    E.install_offline_guard();selected=E.prepare_modules(config['source_root']);import v3_layers as V
    first=Path(config['first_pass']);first_work=first/'intermediate'/tag
    work=Path(config['out'])/'intermediate'/tag;work.mkdir(parents=True,exist_ok=True)
    original=next(s for s in E.contract(config['contract'])['segments'] if s['tag']==tag)
    base=G.load_request_plan(config['request_plan']);supp=G.load_request_plan(config['supplemental_plan'])
    api=E.read_json(config['supplemental_plan']);sourcepath=Path(api['source_plan'])
    if not sourcepath.is_absolute():sourcepath=(Path(config['supplemental_plan']).parent/sourcepath).resolve()
    if E.sha(sourcepath)!=api['source_plan_sha256']:raise ValueError('Supplemental source changed')
    sources={r['request_id']:r for r in E.read_json(sourcepath)['requests']}
    with deny_original_raw(config['all_original_raw_prefixes']) as denied:
        staged=E.read_json(first_work/'execution_segment.json');c=E.read_json(first_work/'baseline_c.json')
        E.write_json(work/'baseline_c.json',c)
        steps=E.read_json(first_work/'round3_steps.json');s6=steps['S6_竖排融合'];prior=E.read_json(first_work/'prediction.json')['pages']
        phase_files=[first_work/'round3_steps.json',first_work/'prediction.json',first_work/'execution_segment.json']
        if phase=='main':
            decisions={q:A.select(s6[q],prior[pid],'all_alnum_or_tax',V.is_tax_form) for q,pid in original['page_map'].items()}
            staged,extra,decision_sha,independent=A.mixed_view(original,staged,decisions,base,supp,sources,'main_only',config['state_dir'],work,phase_files)
        elif phase=='coverage':
            decisions=Q.decisions(original,staged,s6,prior)
            initial=E.read_json(Path(config['initial_firstpass'])/'intermediate'/tag/'execution_segment.json')
            staged,extra,decision_sha,independent=Q.merge_selected_coverage(original,staged,initial,decisions,base,supp,sources,'main_plus_coverage',config['state_dir'],work,phase_files)
        else:raise ValueError('Unknown recovery stage')
        checked_lines(first_work/'lines',work/'lines',original['pdf'])
        with quality_guards(work/'quality',certificate=True,table=True,page_map=original['page_map']),A.independent_alternatives(independent) as alternatives:
            with SC.header_guard(staged,work):pred,log=E.run_v2(c,staged,selected,work)
            pred,boundary=SC.identifier_boundaries(pred,staged,work)
        if E.read_json(work/'round3_steps.json')!=steps:raise ValueError('Recovery altered actual upstream S6')
        pages={pid:{**pred[q],'text':'\n'.join(s.get('text') or '' for s in pred[q]['sections'])} for q,pid in original['page_map'].items()}
        selected_pages={q for q,d in decisions.items() if d['selected']}
        report={'tag':tag,'phase':phase,'actual_original_page_ids':[original['page_map'][q] for q in sorted(selected_pages,key=int)],
                'decisions_sha256':decision_sha,'request_ids':sorted(set(E.read_json(first_work/'report.json')['request_ids']+extra)),
                'added_original_request_ids':extra,'upstream_S6_equal_actual_previous_phase':True,
                'original_raw_payload_reads':0,'original_raw_denials':denied,
                'original_ledger_reads_only_after_frozen_gate':E.read_json(work/'original_receipt_access_audit.json'),
                'source_header_constraints':E.read_json(work/'source_header_constraint.json'),'identifier_boundaries':boundary,
                'consistency_alternative_audit':alternatives,'new_API_calls':0}
        E.write_json(work/'prediction.json',{'pages':pages});E.write_json(work/'execution_segment.json',staged);E.write_json(work/'report.json',report)
