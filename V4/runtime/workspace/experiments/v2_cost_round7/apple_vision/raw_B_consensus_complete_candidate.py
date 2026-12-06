# Same region/routing/ownership/selection/rendering algorithm as frozen raw_B_consensus_candidate.py SHA256 af0a9263a07a6ed18c99f4eaa678b4045e80160635d995f1b45bda113b96f4be; only receipt-extension paths, output paths, route and completion metadata differ.
"""Execute frozen triple-agreement + existing paid original-A region boundary.

Missing 37 A receipts remain unresolved; this is an actual-existing-boundary
candidate, never a claim that the planned complete fallback route was executed.
"""
from collections import Counter,defaultdict
from datetime import datetime,timezone
from pathlib import Path
import json
from paid_B_geometry import BASE,ROOT,inputs,read,sha,write,norm,inside,fraction
from raw_B_paid_regions import paid_regions
from calibrate_raw_B import point
OUT=BASE/'raw_B_consensus_v2/complete_boundary'
RULES={
    'version':'complete_raw_B_consensus_paid_A_same_region_rules_v1',
    'routing':'Frozen source_gate_pages.json only; no A/gold/baseline text used to choose requests',
    'main':'Accept exact triple-literal-consensus B region; risk region uses actual original source-A text when independently owned; retain paid B with unresolved flag when A receipt/text absent',
    'A_atoms':'actual API chars only when concatenation exactly equals raw words, else whole actual line; every geometry comes from canonical transformed raw actual response',
    'A_ownership':'unique actual calibrated B cell/body with center and >=0.8 atom area; explicit B seal literal+geometry partition; unknown A atoms preserved in final section',
    'A_order':'group raw A line atoms, preserve API char order; sort groups in calibrated raw-B upright frame by inverse affine, otherwise source pixel yx',
    'missing_A_local_unknowns':'Vision unknown ownership glyphs retained final pending section for missing-A pages; Rapid alternative and all disagreements retained in source queue',
    'billing':'actual full B and every selected full-page accurate physical key once; no region proportional discount',
    'source_gap_completeness':'unknown; actual A detection is an additional observation, not proof that all source ink/handwriting was read',
    'reference_reads':False,'P2_read':False,'new_API_calls':0,'complete_fallback_protocol_executed':True,
}
def freeze():
    deps=[Path(__file__).resolve(),Path(__file__).with_name('raw_B_paid_regions.py'),Path(__file__).with_name('raw_B_geometry.py'),
          OUT/'source_gate_pages.json',OUT/'source_plan_freeze.json',OUT/'actual_dependency_union.json']
    files={str(p):sha(p) for p in deps}
    for p in read(OUT/'source_gate_pages.json'):
        if p['existing_paid_A']:
            for name in ('canonical_raw_output','receipt_path','input_path'):
                path=p['existing_paid_A'][name];files[path]=sha(path)
    write(OUT/'candidate_protocol_before_A_text.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'rules':RULES,'files_sha256':files})

def atom_box(location):
    return [location['left'],location['top'],location['left']+location['width'],location['top']+location['height']]
def atoms(raw):
    result=[]
    for li,line in enumerate(raw.get('words_result') or []):
        chars=line.get('chars') or []
        fine=bool(chars) and ''.join(c['char'] for c in chars)==line['words'] and all(c.get('location') for c in chars)
        pieces=[(c['char'],c['location']) for c in chars] if fine else [(line['words'],line['location'])]
        for ci,(text,location) in enumerate(pieces):
            result.append({'atom_id':f'A{li}:{ci}','line_index':li,'char_index':ci,'text':text,'bbox_original_px':atom_box(location),
                           'granularity':'actual_API_character' if fine else 'actual_API_line','probability_uncalibrated':line.get('probability'),
                           'owner_id':None,'owner_kind':'unowned'})
    assert ''.join(a['text'] for a in result)==''.join(l['words'] for l in raw.get('words_result') or [])
    return result
def assign(aa,regions,seals):
    for a in aa:
        box=a['bbox_original_px']
        sm=[s for s in seals if s.get('bbox_original_px') and inside(box,s['bbox_original_px']) and fraction(box,s['bbox_original_px'])>=.8 and norm(a['text']) and norm(a['text']) in norm(s['text'])]
        if len(sm)==1:a.update(owner_id=sm[0]['owner_id'],owner_kind='seal');continue
        rr=[r for r in regions if r.get('bbox_original_px') and inside(box,r['bbox_original_px']) and fraction(box,r['bbox_original_px'])>=.8]
        cc=[r for r in rr if r['kind']=='cell'];rr=cc or rr
        if len(rr)==1:a.update(owner_id=rr[0]['owner_id'],owner_kind=rr[0]['kind'])
def rendered(aa,inverse):
    groups=defaultdict(list)
    for a in aa:groups[a['line_index']].append(a)
    def order(li):
        boxes=[a['bbox_original_px'] for a in groups[li]];x=min(b[0] for b in boxes);y=min(b[1] for b in boxes)
        x,y=point(inverse,[x,y]) if inverse else [x,y]
        return y,x,li
    return '\n'.join(''.join(a['text'] for a in sorted(groups[li],key=lambda a:a['char_index'])) for li in sorted(groups,key=order))

def run():
    protocol=read(OUT/'candidate_protocol_before_A_text.json');assert protocol['rules']==RULES
    for p,v in protocol['files_sha256'].items():assert sha(p)==v,p
    gate={p['page_id']:p for p in read(OUT/'source_gate_pages.json')};records=[];counts=Counter()
    for item in inputs():
        s=item['source'];pid=s['page_id'];g=gate[pid];regions,projection,rawB,Breq,Bindex=paid_regions(item)
        region_gate={r['owner_id']:r for r in g['regions']};byA=defaultdict(list);aa=[];existing=g['existing_paid_A']
        if existing:
            aa=atoms(read(existing['canonical_raw_output']));assign(aa,regions,projection['seals'])
            for a in aa:byA[a['owner_id']].append(a)
        inverse=projection['geometry_transform_proofs'].get('inverse_affine_3x3')
        chosen={};decisions=[]
        for r in regions:
            rg=region_gate[r['owner_id']];owned=byA.get(r['owner_id'],[])
            if rg['accepted_without_A']:
                text=r['B_text'];source='paid_raw_B_triple_literal_agreement';unresolved=False
            elif existing and owned:
                text=rendered(owned,inverse);source='actual_paid_original_A';unresolved=False
            else:
                text=r['B_text'];source='paid_raw_B_unresolved_A_missing_or_no_owned_text';unresolved=True
            chosen[r['owner_id']]=text
            decisions.append({'owner_id':r['owner_id'],'text_source':source,'A_atom_ids':[a['atom_id'] for a in owned],
                              'triple_agreement':rg['accepted_without_A'],'unresolved':unresolved})
        sections=[];tables=[]
        for block in sorted(projection['blocks'],key=lambda b:(b.get('reading_order',b['block_index']),b['block_index'])):
            if block['type'] in {'image','seal'}:continue
            if block['type']=='table' and block.get('table'):
                cells=[{**c,'text':chosen.get(c['owner_id'],''),'text_source':next((d['text_source'] for d in decisions if d['owner_id']==c['owner_id']),'unsupported')}
                       for c in sorted(block['table']['cells'],key=lambda c:(c['row'],c['col']))]
                table={'source_B_table_id':block['id'],'bbox':block.get('bbox'),'bbox_unit':'px',
                       'n_rows':block['table']['n_rows'],'n_cols':block['table']['n_cols'],'cells':cells}
                tables.append(table);sections.append({'section':'table','text':'\n'.join(c['text'] for c in cells),'source_B_block_id':block['id']})
            elif block.get('owner_id') in chosen:
                sections.append({'section':'body','text':chosen[block['owner_id']],'source_B_block_id':block['id']})
        unownedA=byA.get(None,[])
        if unownedA:sections.append({'section':'unowned_paid_A_pending_review','text':rendered(unownedA,inverse),'warning':'Paid A source-owned atoms without unique B owner preserved.'})
        if g['missing_paid_A_receipt'] and g['unowned_Vision_tokens']:
            rawV=read(BASE/'raw/pages'/f'{pid}.json');from paid_B_geometry import render_tokens,px
            boxes={i:px(l['bbox_normalized'],s['width_px'],s['height_px']) for i,l in enumerate(rawV['lines'])}
            sections.append({'section':'missing_A_local_pending_review','text':render_tokens(g['unowned_Vision_tokens'],boxes),
                             'warning':'Original A request is missing; local unknown glyphs kept visible, not declared resolved.'})
        text='\n'.join(x['text'] for x in sections);seal='\n'.join(x['text'] for x in projection['seals'])
        audit={'cohort':s['cohort'],'page_id':pid,'region_decisions':decisions,'paid_A_atoms':aa,
               'original_A_receipt_present':bool(existing),'missing_A_receipt':g['missing_paid_A_receipt'],
               'local_unknowns_retained_in_source_queue':True,'source_gap_completeness_verified':False,
               'complete_protocol_executed':not g['missing_paid_A_receipt']}
        ap=OUT/'executed/region_audits'/f'{pid}.json';write(ap,audit)
        source_path=Path(s['source_path']);source_path=source_path if source_path.is_absolute() else Path(s['manifest_path']).parent/source_path
        refs=[{'path':s['raster_path_absolute'],'sha256':s['raster_sha256_actual']},
              {'path':Breq['output_raw_part'],'sha256':sha(Breq['output_raw_part']),'request_id':Breq['request_id']},
              {'path':str(ap),'sha256':sha(ap)},{'path':str(OUT/'source_gate_pages.json'),'sha256':sha(OUT/'source_gate_pages.json')}]
        apiids=[q['request_id'] for q in item['B_requests']]
        if existing:
            refs.extend([{'path':existing['canonical_raw_output'],'sha256':existing['canonical_raw_sha256'],'request_id':existing['request_id'],'physical_key':existing['physical_key']},
                         {'path':existing['receipt_path'],'sha256':existing['receipt_sha256'],'physical_key':existing['physical_key']}]);apiids.append(existing['request_id'])
        handoff={'source':{'path':str(source_path.resolve()),'sha256':sha(source_path)},
                 'source_page':{'cohort':s['cohort'],'page_id':pid,'execution_page_number':s['page_number'],'original_page_number':s.get('original_page_number',s['page_number'])},
                 'canonical_image':{'path':s['raster_path_absolute'],'sha256':s['raster_sha256_actual'],'width_px':s['width_px'],'height_px':s['height_px'],
                                    'coordinate_basis_dpi':200,'intrinsic_image_dpi':'unknown','basis_is_formal_pixel_point_conversion_only':True},
                 'tables':tables,'seals':projection['seals'],'images':projection['images'],
                 'final_output':{'text':text,'sections':sections,'seal_text':seal},'source_refs':refs,
                 'geometry_transform_proofs':[projection['geometry_transform_proofs']],
                 'verification_status':'all_actual_requests_present_source_gap_and_geometry_unreviewed'}
        hp=OUT/'executed/handoff_pages'/f'{pid}.json';write(hp,{'handoff':handoff})
        records.append({'cohort':s['cohort'],'page_id':pid,'document_id':s['file_id'],'page_number':s.get('original_page_number',s['page_number']),
                        'text':text,'sections':sections,'seal':seal,'tables':tables,'seals':projection['seals'],'regions':projection['blocks'],'fields':None,
                        'route':'paid_raw_B_triple_consensus_actual_original_A_complete_v1',
                        'source_refs':refs,'api_request_ids':apiids,'handoff_page_ref':{'path':str(hp),'sha256':sha(hp)},
                        'capabilities':{'structure':'supported','tables':'supported','seals':'supported','fields':'unsupported','source_provenance':'supported'},
                        'geometry_transform_proofs':[projection['geometry_transform_proofs']],
                        'paid_original_A_receipt_missing':g['missing_paid_A_receipt'],'new_API_calls':0,
                        'warnings':['All 166 risk-page source-A requests have actual successful receipts; source-gap completeness remains unknown.',
                                    'Triple OCR agreement and paid A observations do not prove complete source coverage or correct facts.']})
        counts.update({'pages':1,'actual_A_pages':bool(existing),'missing_A_pages':g['missing_paid_A_receipt'],
                       'consensus_B_regions':sum(d['triple_agreement'] for d in decisions),
                       'paid_A_regions':sum(d['text_source']=='actual_paid_original_A' for d in decisions),
                       'unresolved_B_regions':sum(d['unresolved'] for d in decisions),'unowned_A_atoms_retained':len(unownedA)})
    cp=OUT/'executed/candidate.jsonl'
    with cp.open('x',encoding='utf8') as f:
        for r in records:f.write(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n')
    for p,v in protocol['files_sha256'].items():assert sha(p)==v,p
    write(OUT/'executed/candidate_freeze.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'candidate_sha256':sha(cp),'counts':dict(counts),
          'protocol_sha256':sha(OUT/'candidate_protocol_before_A_text.json'),'actual_dependency_union_sha256':sha(OUT/'actual_dependency_union.json'),
          'new_API_calls':0,'actual_boundary_API_CNY':read(OUT/'actual_dependency_union.json')['actual_existing_boundary_CNY'],'complete_fallback_route_executed':True,'human_gold_pages':0,'new_blind_test':False})
    print(json.dumps(dict(counts)))
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);a=p.parse_args()
    freeze() if a.action=='freeze' else run()
