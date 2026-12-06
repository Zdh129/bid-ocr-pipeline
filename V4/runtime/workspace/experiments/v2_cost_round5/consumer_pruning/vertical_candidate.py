"""Second vertical proof: dedup cannot delete any possible paragraph pair."""
from __future__ import annotations
from pathlib import Path
import argparse,json
from ocr_suite.core import engine as E
from ocr_suite.rules.quality import quality_guards
from .run import ROOT,OUT,BASE,copy_line_cache
from .adapter import potential_vertical_duplicate_pairs


def run(cohort,tag):
    E.install_offline_guard();config=E.read_json(BASE/cohort/'worker_config.json');selected=E.prepare_modules(config['source_root'])
    scan=OUT/'vertical_preflight'/cohort/tag;preflight=E.read_json(scan/'report.json')
    candidates=set(preflight['all_B_inside_local_pages'])
    sg=E.read_json(BASE/cohort/'intermediate'/tag/'execution_segment.json')
    if candidates!={int(q) for q in sg['page_map']}:raise ValueError('Prototype only runs a segment whose every page has the B-only proof')
    work=OUT/'vertical_dedup'/cohort/tag;work.mkdir(parents=True,exist_ok=True)
    staged={**sg,'vertical_results':str(scan/'pre_response_geometry_only.json')}
    c=E.read_json(scan/'baseline_c.json');E.write_json(work/'baseline_c.json',c)
    copy_line_cache(BASE/cohort/'intermediate'/tag/'lines',work/'lines')
    import dedup
    old=dedup.dedup;decisions=[]
    def observe(pred,units):
        for q,pg in pred.items():
            pairs=potential_vertical_duplicate_pairs(pg)
            decisions.append({'local_page':int(q),'page_id':sg['page_map'][q],
                              'possible_dedup_deletion_pairs':pairs,'safe_to_omit_all_vertical_OCR':not pairs})
        E.write_json(work/'decision_before_vertical_response.json',{'pages':decisions,'decision_reads_target_response':False})
        return old(pred,units)
    dedup.dedup=observe
    try:
        with quality_guards(work/'quality',certificate=True,table=True,page_map=sg['page_map']):pred,log=E.run_v2(c,staged,selected,work)
    finally:dedup.dedup=old
    base=E.read_json(BASE/cohort/'prediction.json')['pages']
    pages={sg['page_map'][q]:{**pg,'text':'\n'.join(s.get('text') or '' for s in pg['sections'])} for q,pg in pred.items()}
    report={'cohort':cohort,'tag':tag,'pages':decisions,'changed_page_ids':[pid for pid,pg in pages.items() if pg!=base[pid]],
            'proof_admitted_page_ids':[r['page_id'] for r in decisions if r['safe_to_omit_all_vertical_OCR']],
            'new_API_calls':0,'vertical_target_response_reads':0,
            'note':'All upstream B/P2/original A retain full cold costs. Geometry-only vertical input is a decision view, never a fabricated recognition receipt.'}
    E.write_json(work/'report.json',report);E.write_json(work/'prediction.json',{'pages':pages});print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--cohort',required=True);p.add_argument('--tag',required=True);a=p.parse_args();run(a.cohort,a.tag)
