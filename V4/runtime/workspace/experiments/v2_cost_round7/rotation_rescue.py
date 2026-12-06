"""Reference-free rescue of demonstrably fragmented paid pipeline paragraphs.

Directed development disclosure: a rotated image-contained certificate exposed
fragmentation. No page ID, target string, historical final or reference selects
pages. All existing primary/fallback API costs remain charged.
"""
from __future__ import annotations
from collections import Counter
from datetime import datetime,timezone
import copy
import hashlib
import json
from pathlib import Path
import re
import unicodedata

ROOT=Path(__file__).resolve().parents[2]
RUNTIME=ROOT/'test_run/v2_cost_round7/rapid_hybrid/runtime_v1'
OUT=ROOT/'test_run/v2_cost_round7/rotation_rescue_v1'


def read(path):return json.loads(Path(path).read_text())
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x')as f:json.dump(value,f,ensure_ascii=False,indent=2)
def norm(text):return ''.join(c for c in unicodedata.normalize('NFKC',text)if not c.isspace())
def critical(text):return Counter(re.findall(r'[A-Za-z][A-Za-z0-9_.:/+\-]*|\d{2,}',unicodedata.normalize('NFKC',text)))


RULES={'version':'rotation_fragmentation_rescue_v1','nonzero_quarter_angle':[90,270],
       'paid_pipeline_nonempty_lines_min':20,'short_line_chars_max':5,
       'short_line_fraction_min':.70,'B_raw_image_body_chars_min':100,
       'B_raw_image_nonempty_children_min':5,'tables_disallowed':True,
       'geometry_status_required':'provider_probe_calibrated_quarter_frame',
       'invalid_raw_regions_disallowed':True,
       'critical_literals':'every case-sensitive ASCII identifier and >=2digit token in rawB body must occur with at least same multiplicity in BOTH fresh Rapid and fresh Vision',
       'replacement':'rawB source body only, retain paid pipeline seal and all physical dependencies',
       'reference_or_historical_final_reads_for_decision':False,
       'development_disclosure':'Rotated source observation motivated generic fragmentation rules; not a new blind benchmark'}


def gate():
    write(OUT/'protocol_before_selection.json',{'rules':RULES,'code_sha256':sha(__file__),
          'frozen_utc':datetime.now(timezone.utc).isoformat(),'new_API_calls':0})
    raw_rows=[json.loads(s)for s in (ROOT/'test_run/v2_cost_round7/raw_B_control_v2/candidate.jsonl').read_text().splitlines()]
    local=[json.loads(s)for s in (ROOT/'test_run/v2_cost_round7/apple_vision/local_observations.jsonl').read_text().splitlines()]
    vision={r['page_id']:r['text']for r in local};current={}
    for cohort in ('original','external','holdout'):
        p=RUNTIME/f'recognition/{cohort}/coverage/prediction.json'
        current.update({pid:(value,p)for pid,value in read(p)['pages'].items()})
    decisions=[]
    for row in raw_rows:
        pid=row['page_id'];proof=row['geometry_transform_proofs'];angle=proof['source_frame']['page_angle']
        audit={'page_id':pid,'cohort':row['cohort'],'use_raw_B_body':False,
               'provider_page_angle':angle,'new_API_calls':0}
        if angle not in RULES['nonzero_quarter_angle']:
            audit['reason']='no_nonzero_quarter_rotation';decisions.append(audit);continue
        if pid not in current:
            audit['reason']='no_current_paid_pipeline_output';decisions.append(audit);continue
        value,path=current[pid]
        lines=[norm(s)for s in '\n'.join(s['text']for s in value['sections']).splitlines()if norm(s)]
        fraction=sum(len(s)<=RULES['short_line_chars_max']for s in lines)/max(1,len(lines))
        audit.update(current_paid_prediction_path=str(path),current_paid_prediction_sha256=sha(path),
                     pipeline_lines=len(lines),short_line_fraction=fraction)
        if len(lines)<20 or fraction<.70:
            audit['reason']='no_severe_paid_pipeline_fragmentation';decisions.append(audit);continue
        if row.get('tables'):
            audit['reason']='table_structure_not_replaced';decisions.append(audit);continue
        if proof['transform_status']!=RULES['geometry_status_required']or proof['invalid_raw_rectangles_not_clipped']:
            audit['reason']='unproven_source_frame_or_invalid_raw_rectangles';decisions.append(audit);continue
        raw_ref=row['source_refs'][0];raw_page=read(raw_ref['path'])['pages'][raw_ref['actual_page_array_index']]
        image_children=[c for image in raw_page.get('images')or[]for c in image.get('content_layouts')or[]if norm(c.get('text',''))]
        if len(image_children)<5 or sum(len(norm(c['text']))for c in image_children)<100:
            audit['reason']='insufficient_actual_B_image_OCR';decisions.append(audit);continue
        rapid_path=ROOT/f'test_run/v2_cost_round7/rapid_hybrid/raw/{pid}.json'
        rapid='\n'.join(b['txt']for b in read(rapid_path)['blocks'])
        wanted=critical(row['text']);rapid_tokens=critical(rapid);vision_tokens=critical(vision[pid])
        missingR=wanted-rapid_tokens;missingV=wanted-vision_tokens
        audit.update(raw_body_chars=len(norm(row['text'])),critical_literal_count=sum(wanted.values()),
                     missing_critical_in_Rapid=dict(missingR),missing_critical_in_Vision=dict(missingV),
                     Rapid_ref={'path':str(rapid_path),'sha256':sha(rapid_path)},
                     raw_B_candidate_ref={'path':str(ROOT/'test_run/v2_cost_round7/raw_B_control_v2/candidate.jsonl'),
                                          'sha256':sha(ROOT/'test_run/v2_cost_round7/raw_B_control_v2/candidate.jsonl')})
        if missingR or missingV:audit['reason']='critical_literals_not_independently_covered'
        else:audit.update(use_raw_B_body=True,reason='severe_fragmentation_with_source_B_and_dual_local_literal_support')
        decisions.append(audit)
    write(OUT/'selection_before_scoring.json',{'rules_sha256':sha(OUT/'protocol_before_selection.json'),
        'decisions':decisions,'selected_page_ids':[r['page_id']for r in decisions if r['use_raw_B_body']],
        'reference_reads':0,'old_final_reads':0,'cost_removed_CNY':'0','new_API_calls':0})
    print(json.dumps({'selected':[r['page_id']for r in decisions if r['use_raw_B_body']],
                      'fragmented':[(r['page_id'],r['reason'])for r in decisions if r.get('pipeline_lines',0)>=20 and r.get('short_line_fraction',0)>=.70]},ensure_ascii=False))


if __name__=='__main__':gate()
