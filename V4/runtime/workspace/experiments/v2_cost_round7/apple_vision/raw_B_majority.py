"""Paid raw-B primary, conservative three-other-engine same-region corrections.

All 166 actual A requests remain charged even when no output is selected.
Unchosen OCR alternatives remain in the explicit disagreement queue. No scores,
references, baseline text or page-specific exceptions enter candidate choices.
"""
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
import copy,json,re,unicodedata
from paid_B_geometry import BASE,ROOT,read,sha,write,norm,inside,fraction
from raw_B_consensus_candidate import rendered
OUT=BASE/'raw_B_majority_v1'
BDEFAULT=ROOT/'test_run/v2_cost_round7/raw_B_control_v2/candidate.jsonl'
COMPLETE=BASE/'raw_B_consensus_v2/complete_boundary'
RULES={
    'version':'paid_raw_B_primary_other_three_exact_consensus_v1',
    'default':'all actual raw-B sections/cells/image content text retained exactly from paid raw_B_control_v2',
    'replace_only_if':'same true B region has nonempty normalized identical A+Vision+Rapid text; known calibrated bbox; every detected local unit overlapping region is uniquely owned there; candidate length cannot decrease',
    'coverage_limit':'Completeness is only for detected units. Undetected source ink/handwriting remains unknown; no source-accuracy proof.',
    'critical_protection':'NFKC ordered ASCII identifier/number/date/decimal/percent/symbol and Chinese numeral/unit tokens must be identical in B and proposed A text, in both directions; differing critical values veto replacement and queue conflict',
    'ownership_overlap_risk':'>=0.2 of a foreign/unowned word/line/actual-A-atom bbox overlapping region vetoes; unknown bbox on same line with foreign owner vetoes',
    'replacement_surface':'exact actual A region string, no spelling generation/LLM rewriting; all other B text unchanged',
    'unowned_observations':'kept in explicit alternate queue; not blindly appended to B primary canonical text and not deleted from evidence',
    'seals_images_tables':'retain actual paid raw B seal/image/grid/row associations; update only corresponding selected table cell text',
    'billing':'full B8.35 + all166 actual A6.64 =14.99, including A requests whose text was not selected',
    'source_gate_and_A_success_scope':'unchanged complete source-only166 A gate; no smaller retrospective cost claim',
    'confidence_used_as_truth':False,'no_page_or_target_text_exceptions':True,'reference_reads':False,'P2_read':False,'new_API_calls':0,
}
def freeze():
    deps=[Path(__file__).resolve(),Path(__file__).with_name('raw_B_consensus_candidate.py'),BDEFAULT,
          COMPLETE/'source_gate_pages.json',COMPLETE/'actual_dependency_union.json',
          COMPLETE/'executed/candidate_freeze.json',BASE/'paid_B_geometry_v2_raw_frame/candidate_freeze.json']
    files={str(p):sha(p) for p in deps}
    for p in read(COMPLETE/'source_gate_pages.json'):
        pid=p['page_id']
        for x in [COMPLETE/'executed/region_audits'/f'{pid}.json',BASE/'paid_B_geometry_v2_raw_frame/ownership_audits'/f'{pid}.json']:
            files[str(x)]=sha(x)
    write(OUT/'protocol_before_candidate.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'rules':RULES,'files_sha256':files,
          'other_route_score_results_not_read_by_this_module':True,'human_gold_pages':0,'new_blind_test':False})

def critical(text):
    s=unicodedata.normalize('NFKC',text)
    return re.findall(r'[A-Za-z0-9]+(?:[.,:/+\-_%°μµ][A-Za-z0-9]+)*(?:[%‰])?|[零〇一二三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟]+(?:元|圆|年|月|日|台|套)?|℃|‰|万元|亿元|元|年|月|日|台|套|号|毫米|厘米|米|升|毫升|微升',s)
def overlap_veto(units,region,owner_field):
    box=region['bbox_original_px'];bad=[]
    for unit in units:
        other=unit.get(owner_field)
        if other==region['owner_id']:continue
        ub=unit.get('bbox_original_px')
        if ub and (inside(ub,box) or fraction(ub,box)>=.2):bad.append(unit.get('token_id',unit.get('atom_id',unit.get('index'))))
    return bad
def run():
    protocol=read(OUT/'protocol_before_candidate.json');assert protocol['rules']==RULES
    for p,v in protocol['files_sha256'].items():assert sha(p)==v,p
    gate={p['page_id']:p for p in read(COMPLETE/'source_gate_pages.json')}
    complete_rows={x['page_id']:x for x in (json.loads(l) for l in (COMPLETE/'executed/candidate.jsonl').read_text().splitlines())}
    records=[];queue=[];counts=Counter();edits_all=[]
    for line in BDEFAULT.read_text().splitlines():
        b=json.loads(line);pid=b['page_id'];g=gate[pid];ca=read(COMPLETE/'executed/region_audits'/f'{pid}.json');va=read(BASE/'paid_B_geometry_v2_raw_frame/ownership_audits'/f'{pid}.json')
        proof=g['geometry_transform_proofs'][0];inverse=proof.get('inverse_affine_3x3');a_atoms=ca['paid_A_atoms'];replace={};decisions=[]
        for region in g['regions']:
            owner=region['owner_id'];a_owned=[a for a in a_atoms if a['owner_id']==owner and a['owner_kind'] not in {'unowned','seal'}]
            atext=rendered(a_owned,inverse);vtext=region['observed_texts']['fresh_Vision'];rtext=region['observed_texts']['fresh_RapidOCR'];btext=region['observed_texts']['paid_raw_B']
            reasons=[]
            if not region.get('bbox_original_px'):reasons.append('unknown_or_invalid_region_geometry')
            if not all(norm(t) for t in (atext,vtext,rtext)):reasons.append('one_or_more_other_engine_regions_empty')
            if len({norm(atext),norm(vtext),norm(rtext)})!=1:reasons.append('three_other_engines_do_not_exactly_agree')
            if len(norm(atext))<len(norm(btext)):reasons.append('candidate_would_remove_B_characters')
            if critical(atext)!=critical(btext):reasons.append('critical_literal_sequence_change_veto')
            if region.get('bbox_original_px'):
                if overlap_veto(a_atoms,region,'owner_id'):reasons.append('foreign_or_unowned_A_atoms_overlap_region')
                if overlap_veto(va['tokens'],region,'owner_id'):reasons.append('foreign_or_unowned_Vision_words_overlap_region')
                # Rapid gate retains all unowned actual lines. Foreign uniquely
                # owned line indices are reconstructed from frozen regions.
                rapid_foreign=list(g['unowned_Rapid_real_lines'])
                for rg in g['regions']:
                    if rg['owner_id']!=owner:
                        # Only positioned conflicting regions can imply an
                        # ownership overlap; actual Rapid lines are read below.
                        pass
                rawrapid=read(ROOT/'test_run/v2_cost_round7/rapid_hybrid/raw'/f'{pid}.json')
                own_ids=set(region['Rapid_real_line_indices'])
                for index,rl in enumerate(rawrapid['blocks']):
                    if index in own_ids:continue
                    poly=rl['box'];box=[min(p[0] for p in poly),min(p[1] for p in poly),max(p[0] for p in poly),max(p[1] for p in poly)]
                    rapid_foreign.append({'index':index,'bbox_original_px':box,'owner_id':None})
                if overlap_veto(rapid_foreign,region,'owner_id'):reasons.append('foreign_or_unowned_Rapid_line_overlaps_region')
                # Punctuation lacks measured substring geometry. It can only
                # remain covered when its exact source-line owner is uniform.
                a_lines={a['line_index'] for a in a_owned};v_lines={t['source_line_index'] for t in va['tokens'] if t['owner_id']==owner}
                if any(t['bbox_original_px'] is None and t['source_line_index'] in v_lines and t['owner_id']!=owner for t in va['tokens']):reasons.append('unlocated_Vision_gap_has_different_line_owner')
            changed=norm(atext)!=norm(btext)
            allowed=not reasons and changed
            if allowed:replace[owner]=atext
            if changed or reasons:
                decisions.append({'owner_id':owner,'bbox_original_px':region.get('bbox_original_px'),'B_text':btext,'A_text':atext,'Vision_text':vtext,'Rapid_text':rtext,
                                  'critical_B':critical(btext),'critical_A':critical(atext),'replacement_applied':allowed,
                                  'veto_reasons':reasons,'decision':'replace_with_actual_A_three_other_engine_exact_consensus' if allowed else 'retain_paid_B_and_queue'})
        row=copy.deepcopy(b);edits=[]
        for table in row['tables']:
            tid=table['actual_raw_B_layout_id']
            for cell in table['cells']:
                owner=f'{tid}/cell{cell["index"]}'
                if owner in replace:
                    before=cell['text'];cell['text']=replace[owner];edits.append({'owner_id':owner,'before':before,'after':cell['text'],'kind':'cell'})
        for section in row['sections']:
            owner=section['actual_raw_B_owner_id']
            if section['section']=='table':
                table=next(t for t in row['tables'] if t['actual_raw_B_layout_id']==owner);order=[]
                for mr in table['raw_matrix']:
                    for i in mr:
                        if isinstance(i,int) and 0<=i<len(table['cells']) and i not in order:order.append(i)
                order += [i for i in range(len(table['cells'])) if i not in order]
                section['text']='\n'.join(table['cells'][i]['text'] for i in order)
            elif owner in replace:
                before=section['text'];section['text']=replace[owner];edits.append({'owner_id':owner,'before':before,'after':section['text'],'kind':'body_or_image_content'})
        assert len(edits)==len(replace)
        row['text']='\n'.join(s['text'] for s in row['sections']);row['route']='paid_raw_B_primary_three_other_engine_exact_majority_v1'
        ap=OUT/'page_audits'/f'{pid}.json';write(ap,{'page_id':pid,'edits':edits,'decisions':decisions,
               'unowned_Vision_tokens':g['unowned_Vision_tokens'],'unowned_Rapid_real_lines':g['unowned_Rapid_real_lines'],
               'unowned_A_atoms':[a for a in a_atoms if a['owner_kind']=='unowned'],
               'alternative_glyphs_retained_outside_canonical_B_primary_text':True})
        cr=complete_rows[pid];row['api_request_ids']=cr['api_request_ids'];row['source_refs']+=cr['source_refs']+[{'path':str(ap),'sha256':sha(ap)}]
        oldho=read(cr['handoff_page_ref']['path']);ho=copy.deepcopy(oldho);hh=ho['handoff']
        hh['tables']=row['tables'];hh['seals']=row['seals'];hh['final_output']={'text':row['text'],'sections':row['sections'],'seal_text':row['seal']}
        hh['majority_audit_ref']={'path':str(ap),'sha256':sha(ap)};hh['source_refs']=row['source_refs'];hh['verification_status']='experimental_B_primary_majority_source_review_required'
        hp=OUT/'handoff_pages'/f'{pid}.json';write(hp,ho);row['handoff_page_ref']={'path':str(hp),'sha256':sha(hp)}
        row['geometry_transform_proofs']=g['geometry_transform_proofs'];row['source_coordinate_basis_dpi']=200
        row['paid_A_requests_charged_even_when_text_unselected']=True;row['cold_API_CNY_full167']=14.99
        row['warnings']+=['All166 actual paid A requests are charged even if no A text selected.','B is a paid OCR observation, not gold; unmatched alternatives retained in queue.']
        records.append(row);edits_all += [{'page_id':pid,**e} for e in edits]
        if decisions or g['unowned_Vision_tokens'] or g['unowned_Rapid_real_lines']:queue.append({'page_id':pid,'cohort':g['cohort'],'audit_ref':{'path':str(ap),'sha256':sha(ap)},'replacement_count':len(edits),'status':'source_review_required'})
        counts.update({'pages':1,'edits':len(edits),'changed_pages':bool(edits),'queued_pages':bool(decisions or g['unowned_Vision_tokens'] or g['unowned_Rapid_real_lines'])})
    cp=OUT/'candidate.jsonl'
    with cp.open('x',encoding='utf8') as f:
        for r in records:f.write(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n')
    write(OUT/'changes.json',edits_all);write(OUT/'source_disagreement_queue_index.json',queue)
    for p,v in protocol['files_sha256'].items():assert sha(p)==v,p
    write(OUT/'candidate_freeze.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'candidate_sha256':sha(cp),'counts':dict(counts),
          'protocol_sha256':sha(OUT/'protocol_before_candidate.json'),'B_default_sha256':sha(BDEFAULT),
          'actual_dependency_union_ref':{'path':str(COMPLETE/'actual_dependency_union.json'),'sha256':sha(COMPLETE/'actual_dependency_union.json')},
          'cold_API_CNY':14.99,'new_API_calls':0,'human_gold_pages':0,'new_blind_test':False,'whole167_real_accuracy':None})
    print(json.dumps(dict(counts)))
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);a=p.parse_args()
    freeze() if a.action=='freeze' else run()
