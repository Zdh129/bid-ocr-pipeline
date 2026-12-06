"""R5 late original-view consumers: a narrow whole-request no-op gate.

Decision inputs are completed B + P2 branches, including all their paid OCR
dependencies. The original main/coverage responses are blocked until the gate
is frozen. No synthetic OCR result file is created: unused original-view
reader calls short-circuit only for pages proved to have empty section text.
"""
from __future__ import annotations
from contextlib import contextmanager
from pathlib import Path
import builtins,copy,io,json,re


PROTOCOL={
 'name':'original_A_empty_late_consumer_v1',
 'decision_boundary':'after paid B/P2 schemeE+S6, before original A main or original coverage',
 'section_text_requirement':'Every section text must be exactly empty; no table section',
 'B_requirement':'No original B table block on that page',
 'decision_reads_original_A_response':False,
 'decision_reads_original_coverage_response':False,
 'decision_reads_prediction_or_reference':False,
 'proof_scope':'Frozen suite1.1 page objects; observation provenance must explicitly report omitted OCR, never forge an old raw response.',
 'quality_caveat':'Preserves an already empty result; does not claim that a source image has no text.',
}


def plan_original_empty(pre_s6,b_doc,page_map):
    """All late original-A consumers are no-ops on these exact empty sections.

    LP.apply_text returns before achars; CC is non-invoice; L1 has no B table;
    eseal only removes existing characters; PO.locate yields n=0 before any
    unit height/confidence read; tax-form reorder cannot trigger on empty text.
    """
    table_pages={b['page'] for b in b_doc['blocks'] if b['type']=='table'}
    rows=[]
    for q,pg in pre_s6.items():
        sections=pg.get('sections')
        empty=isinstance(sections,list) and all(isinstance(s,dict) and s.get('text')=='' and s.get('section')!='table' for s in sections)
        no_table=int(q) not in table_pages
        rows.append({'local_page':int(q),'page_id':page_map[str(q)],'all_section_text_exactly_empty':empty,
                     'no_B_table':no_table,'omit_original_main_and_coverage':empty and no_table})
    return {'protocol':PROTOCOL,'pages':rows,'dropped_local_pages':[r['local_page'] for r in rows if r['omit_original_main_and_coverage']]}


@contextmanager
def block_original_raw(a_dir,phase):
    """Observe all file reads; no target response is used before the decision."""
    raw=(Path(a_dir)/'raw').resolve();old_open,old_io=builtins.open,io.open
    audit={'opened_original_response_paths':[],'blocked_attempts':[]}
    def check(file,mode):
        if not isinstance(file,(str,bytes,Path)) or not any(c in str(mode) for c in ('r','+')):return
        p=Path(file).resolve()
        if p.parent!=raw or p.suffix!='.json':return
        name=p.name
        if '_main_' not in name and '_retry_' not in name:return
        matched=re.match(r'p(\d+)_',name)
        if matched is None:raise RuntimeError('Unsupported original observation filename')
        q=int(matched.group(1))
        forbidden=phase['name']=='planning' or q in phase.get('dropped',set())
        if forbidden:
            audit['blocked_attempts'].append(str(p));raise RuntimeError('Unpaid original response read blocked: '+str(p))
        audit['opened_original_response_paths'].append(str(p))
    def fopen(file,mode='r',*a,**kw):check(file,mode);return old_open(file,mode,*a,**kw)
    def iopen(file,mode='r',*a,**kw):check(file,mode);return old_io(file,mode,*a,**kw)
    builtins.open,io.open=fopen,iopen
    try:yield audit
    finally:builtins.open,io.open=old_open,old_io


@contextmanager
def original_empty_consumers(a_dir,dropped):
    """Short-circuit unused consumers without inventing a successful OCR result."""
    from baidu_ocr.hybrid import inputs
    import phys_order as PO,eseal,layer1
    root=Path(a_dir).resolve();dropped=set(dropped);calls=[]
    old_a,old_units,old_words,old_lines=inputs.a_chars_for_page,PO.load_units,eseal.words,layer1.a_lines
    def omit(path,q,consumer):
        hit=Path(path).resolve()==root and int(q) in dropped
        if hit:calls.append({'page':int(q),'consumer':consumer,'reason':'proved_no_state_change_on_empty_sections','OCR_result_created':False})
        return hit
    def chars(path,summary):return [] if omit(path,summary['page'],'original_char_geometry') else old_a(path,summary)
    def units(path,q):return [] if omit(path,q,'noise_or_physical_units') else old_units(path,q)
    def words(path,q):return [] if omit(path,q,'electronic_seal_remove_only') else old_words(path,q)
    def lines(path,q):
        if omit(path,q,'table_lines'):raise RuntimeError('No-table proof failed: original table-line consumer reached')
        return old_lines(path,q)
    inputs.a_chars_for_page,PO.load_units,eseal.words,layer1.a_lines=chars,units,words,lines
    try:yield calls
    finally:inputs.a_chars_for_page,PO.load_units,eseal.words,layer1.a_lines=old_a,old_units,old_words,old_lines


def potential_vertical_duplicate_pairs(page):
    """Superset of every pair dedup could delete, independent of future reads."""
    import re
    from dedup import nz,psim
    secs=page.get('sections') or [];texts=[nz(s.get('text')) for s in secs];pairs=[]
    for vi,v in enumerate(texts):
        if len(v)<3 or '\n' in secs[vi]['text'].strip():continue
        for j,t in enumerate(texts):
            if j==vi or '\n' in secs[j]['text'].strip():continue
            if 2<=len(t)<=len(v)+3 and t!=v and psim(t,v)>=.5 and not re.search(r'[\u4e00-\u9fff]{4,}',t.replace(v[:4],'')):
                pairs.append({'possible_kept_section':vi,'possible_deleted_section':j})
    return pairs


def simulate_B_only_vertical(doc,units):
    """If every strip already has inside B text, OCR cannot choose its text.

    Whole-page fail-closed induction: one unfilled strip makes the entire page
    retain its OCR, because an earlier unknown insertion can affect later strips.
    """
    from baidu_ocr.postprocess import vertical_margin as V
    state=copy.deepcopy(doc);rows=[]
    for unit in units:
        p=unit['page'];X0,Y0,X1,Y1=[v/V.PX_PER_PT for v in unit['box_px']]
        pad=10/V.PX_PER_PT;hpad=max(30/V.PX_PER_PT,X1-X0)
        inside=[b for b in state['blocks'] if b['page']==p and b['type'] not in ('seal','table') and b.get('verification_status')!='rejected'
                and (b['bbox'][2]-b['bbox'][0])*V.PX_PER_PT<40
                and X0-hpad<=(b['bbox'][0]+b['bbox'][2])/2<=X1+hpad and Y0-pad<=(b['bbox'][1]+b['bbox'][3])/2<=Y1+pad]
        row={'page':p,'side':unit['side'],'box_px':unit['box_px'],'known_inside_block_ids':[b['id'] for b in inside],
             'OCR_text_needed_by_vertical_margin':not bool(inside)}
        rows.append(row)
        if inside:V.apply(state,[{**unit,'reads':{},'best':None}],[])
    pages={r['page'] for r in rows}
    return {'strips':rows,'all_B_inside_local_pages':sorted(p for p in pages if all(not r['OCR_text_needed_by_vertical_margin'] for r in rows if r['page']==p))}
