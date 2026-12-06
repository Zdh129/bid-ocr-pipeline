"""Development whole-coverage fallback based on earlier paid observations.

No old coverage result or reference is read for the decision. Novel text is
conservatively sent to a real single-source fallback, rather than discarded.
"""
from __future__ import annotations
from pathlib import Path
import unicodedata
from .plan import read

PROTOCOL={
    'name':'packed_coverage_primary_support:1.0',
    'development_after_packing_failure_analysis':True,
    'decision_inputs':'Actual mapped packed coverage words and already-retained original/P2 main observations or nonrejected B body/table-cell observations',
    'same_text':'NFKC without whitespace; preserve punctuation, letters and numbers',
    'spatial_support':'Mapped word center in matching earlier observation rectangle expanded4pt',
    'whole_request':'Every nonempty mapped word must have same-text support; empty/unknown/novel source triggers full single-canvas request fallback',
    'not_a_correctness_proof':True,
    'old_coverage_or_reference_read_for_decision':False,
    'unsupported_words_deleted':False,
    'expense':'Packed probe plus actual original request fallback both charged',
}


def norm(text):return ''.join(c for c in unicodedata.normalize('NFKC',text or '') if not c.isspace())


def check(request,payload,source,segment):
    import opt2_scheme_a_call as A
    which=source['scheme_a'];page=int(request['page'])
    summaries={view:next(p for p in read(Path(segment[view])/'call_summary.json')['pages'] if int(p['page'])==page) for view in ['orig_scheme_a','p2_scheme_a']}
    target=summaries[which];xscale=target['width_px']/target['width_pdf'];yscale=target['height_px']/target['height_pdf']
    supports=[]
    def add(text,box,kind):
        text=norm(text)
        if text and box:supports.append((text,box,kind))
    for view,pg in summaries.items():
        raw=read(Path(segment[view])/'raw'/f"p{page:02d}_main_{pg['route']['api']}.json")
        sx,sy=pg['width_pdf']/pg['width_px'],pg['height_pdf']/pg['height_px']
        for word in raw.get('words_result') or []:
            l=word.get('location')
            if l:add(word.get('words'),[l['left']*sx,l['top']*sy,(l['left']+l['width'])*sx,(l['top']+l['height'])*sy],view+'_actual_main')
    document=read(segment['orig_b_doc'])
    for block in document['blocks']:
        if int(block['page'])!=page or block.get('verification_status')=='rejected':continue
        if block['type'] not in ['table','seal','image']:add(block.get('text'),block.get('bbox'),'B_body')
        if block['type']=='table':
            for cell in (block.get('table') or {}).get('cells') or []:add(cell.get('text'),cell.get('bbox'),'B_cell')
    mapped=A.map_back(payload.get('words_result') or [],source['metas'],source['scale'])
    checks=[]
    for word in mapped:
        text=norm(word.get('words'))
        if not text:continue
        loc=word.get('location')
        if not loc:checks.append({'text':text,'supported':False,'reason':'unknown_location'});continue
        cx=(loc['left']+loc['width']/2)/xscale;cy=(loc['top']+loc['height']/2)/yscale
        matches=[kind for known,box,kind in supports if text in known and box[0]-4<=cx<=box[2]+4 and box[1]-4<=cy<=box[3]+4]
        checks.append({'text':text,'supported':bool(matches),'support_kinds':sorted(set(matches)),'center_pt':[cx,cy]})
    return {'request_id':request['request_id'],'accept_packed_observation':bool(checks) and all(c['supported'] for c in checks),
            'words_checked':len(checks),'unsupported_words':[c for c in checks if not c['supported']],
            'old_coverage_response_opened':False,'reference_read':False,'protocol':PROTOCOL}
