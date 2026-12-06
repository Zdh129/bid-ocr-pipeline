"""Exact numeric literal survival supported by actual B and P2, not an answer."""
from collections import Counter
from pathlib import Path
import re
from ocr_suite.core import engine as E
from .run import norm

PROTOCOL={'name':'packed_original_late_numeric_source_literal_guard:1.0',
 'development_after_seen_packed_numeric_failure':True,
 'source':'Actual paid retained B body/cells and genuine P2 main, with same literal present in own actual S6',
 'token':'Numeric runs of >=2 digits with optional internal decimal/comma/slash/colon/hyphen separators; no date, field-answer, filename, page or value whitelist',
 'selection':'Minimum number of literal occurrences in B,P2main,S6 exceeds occurrences in actual new packed-original late final. Only already selected real packed original pages eligible',
 'action':'Freeze predicate evidence then pay whole genuine original main and its causally reselected coverage and replay all late consumers; original pack probes remain payable',
 'old_original_targets_or_old_final_for_selection':False,'new_API_calls':0}
TOKEN=re.compile(r'[0-9]{2,}(?:[.,:/-][0-9]+)*|[0-9](?:[.,:/-][0-9]+)+')


def source_numbers(text):return [m.group() for m in TOKEN.finditer(norm(text)) if sum(c.isdigit() for c in m.group())>=2]


def decisions(segment,staged,s6,pages):
    B=E.read_json(segment['orig_b_doc']);B_texts={}
    for block in B['blocks']:
        if block.get('verification_status')=='rejected' or block['type'] in ['seal','image']:continue
        values=[c.get('text') or '' for c in (block.get('table') or {}).get('cells') or []] if block['type']=='table' else [block.get('text') or '']
        B_texts.setdefault(str(block['page']),[]).extend(values)
    summary=E.read_json(Path(staged['p2_scheme_a'])/'call_summary.json');actual={str(p['page']):p for p in summary['pages']}
    orig_summary=E.read_json(Path(staged['orig_scheme_a'])/'call_summary.json');out={}
    for pg in orig_summary['pages']:
        q=str(pg['page']);result={'selected':False,'policy':PROTOCOL['name'],'conflicts':[],'reads_original_single_target':False,'reference_used':False}
        recovery=pg.get('actual_recovery')
        if not recovery or not recovery['main'].get('derived_from_packed_parent'):
            out[q]=result;continue
        sourcepg=actual[q];path=Path(staged['p2_scheme_a'])/'raw'/f"p{int(q):02d}_main_{sourcepg['route']['api']}.json"
        P2words=E.read_json(path).get('words_result') or []
        texts=[w.get('words') or '' for w in P2words];Btexts=B_texts.get(q,[])
        candidates=set(t for text in texts+Btexts for t in source_numbers(text))
        s6text=norm(''.join(s.get('text') or '' for s in s6[q]['sections']));final=norm(''.join(s.get('text') or '' for s in pages[segment['page_map'][q]]['sections']))
        for literal in sorted(candidates):
            bc=sum(norm(t).count(literal) for t in Btexts);pc=sum(norm(t).count(literal) for t in texts);sc=s6text.count(literal);fc=final.count(literal);supported=min(bc,pc,sc)
            if supported>fc:result['conflicts'].append({'actual_source_literal':literal,'B_occurrences':bc,'P2main_occurrences':pc,'own_S6_occurrences':sc,'supported_min_occurrences':supported,'new_packed_late_final_occurrences':fc})
        result['selected']=bool(result['conflicts']);result.update(actual_P2_main_file={'path':str(path),'sha256':E.sha(path)},actual_B_file={'path':segment['orig_b_doc'],'sha256':E.sha(segment['orig_b_doc'])})
        out[q]=result
    return out
