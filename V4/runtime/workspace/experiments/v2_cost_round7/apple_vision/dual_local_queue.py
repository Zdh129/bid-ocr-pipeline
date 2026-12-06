"""Source-only disagreement queue: actual paid B + new Vision + new RapidOCR.

This is an attributed paid-B-text diagnostic, never the Vision-only candidate.
No decisions, substitutions, API calls, references, baseline or P2 are used.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from paid_B_geometry import BASE, OUT, ROOT, inputs, read, sha, write, norm, fraction, inside, render_tokens

DEST=OUT/'dual_local_queue'
RAPID=ROOT/'test_run/v2_cost_round7/rapid_hybrid/raw'
RULES={
    'version':'paid_B_Vision_Rapid_same_geometry_disagreements_v1',
    'source':'actual paid B body/cell text explicitly used and billed at full167 B8.35, new Vision and new RapidOCR',
    'Vision':'exact already-frozen word token ownership from paid_B_geometry_v1; no reroute',
    'Rapid':'real line polygon bbox; unique same B cell or body bbox center and intersection>=0.8; no fabricated words',
    'normalization':'NFKC plus ignore whitespace, preserve punctuation/case/sequence; only detects disagreement, never truth',
    'queue':'all regions where any of three source observations differ; unmatched local tokens in separate unresolved regions',
    'output_policy':'no automatic corrections or selection; source image adjudication required, preserve conflicting visible facts',
    'uses_P2_or_references':False,'paid_B_is_ground_truth':False,'new_API_calls':0,
}

def freeze():
    files={str(Path(__file__).resolve()):sha(__file__),str(OUT/'candidate.jsonl'):sha(OUT/'candidate.jsonl'),
           str(OUT/'candidate_freeze.json'):sha(OUT/'candidate_freeze.json')}
    for item in inputs():
        pid=item['source']['page_id']
        for p in [RAPID/f'{pid}.json',OUT/'ownership_audits'/f'{pid}.json',item['B_normalized_path']]:
            if str(p) not in files:files[str(p)]=sha(p)
    write(DEST/'protocol_before_queue.json',{'created_utc':datetime.now(timezone.utc).isoformat(),'rules':RULES,
          'files_sha256':files,'references_and_quality_reports_read':False})

def rect(poly):
    return [min(p[0] for p in poly),min(p[1] for p in poly),max(p[0] for p in poly),max(p[1] for p in poly)]

def literals(text):
    import unicodedata
    return re.findall(r'[A-Za-z0-9]+(?:[.,:/+\-_%°μµ][A-Za-z0-9]+)*(?:[%‰])?|℃|万元|亿元|元|年|月|日|台|套|号|毫米|厘米|米|升|毫升|微升',unicodedata.normalize('NFKC',text))

def run():
    protocol=read(DEST/'protocol_before_queue.json')
    assert protocol['rules']==RULES
    for p,v in protocol['files_sha256'].items():assert sha(p)==v,p
    pages=[];summary=Counter()
    for item in inputs():
        s=item['source'];pid=s['page_id'];doc=read(item['B_normalized_path']);q=s['page_number']
        audit=read(OUT/'ownership_audits'/f'{pid}.json');rapid=read(RAPID/f'{pid}.json')
        assert rapid['image_sha256']==s['raster_sha256_actual'] and rapid['inference_reused'] is False
        page=next(p for p in doc['pages'] if p['page_number']==q)
        sx,sy=s['width_px']/page['width'],s['height_px']/page['height']
        def bb(box):return [box[0]*sx,box[1]*sy,box[2]*sx,box[3]*sy]
        regions=[];seals=[]
        for block in doc['blocks']:
            if block['page']!=q:continue
            if block['type']=='seal':
                if block.get('bbox'):seals.append(bb(block['bbox']))
                continue
            if block['type']=='image':continue
            if block['type']=='table' and block.get('table'):
                for ci,cell in enumerate(block['table']['cells']):
                    if not cell.get('bbox'):continue
                    regions.append({'owner_id':f'{block["id"]}/cell{ci}','kind':'cell','bbox_original_px':bb(cell['bbox']),
                        'B_text':cell.get('text',''),'row':cell['row'],'col':cell['col'],'source_B_block_id':block['id']})
            elif block.get('bbox'):
                regions.append({'owner_id':block['id'],'kind':'body','bbox_original_px':bb(block['bbox']),
                                'B_text':block.get('text',''),'source_B_block_id':block['id']})
        owned=defaultdict(list);rapid_unowned=[]
        for index,line in enumerate(rapid['blocks']):
            box=rect(line['box'])
            # Match seal geometrically and by literal as in Vision route;
            # geometry-only seal envelope cannot erase body lines.
            local_seal=any(block['type']=='seal' and block.get('bbox') and inside(box,bb(block['bbox'])) and
                           fraction(box,bb(block['bbox']))>=.8 and norm(line['txt']) and norm(line['txt']) in norm(block.get('text',''))
                           for block in doc['blocks'] if block['page']==q)
            if local_seal:continue
            possible=[r for r in regions if inside(box,r['bbox_original_px']) and fraction(box,r['bbox_original_px'])>=.8]
            cells=[r for r in possible if r['kind']=='cell'];possible=cells or possible
            entry={'source_line_index':index,'text':line['txt'],'polygon_original_px':line['box'],'bbox_original_px':box,
                   'confidence_uncalibrated':line['score']}
            if len(possible)==1:owned[possible[0]['owner_id']].append(entry)
            else:rapid_unowned.append(entry)
        vision_byowner=defaultdict(list)
        for token in audit['tokens']:
            if token['owner_kind'] not in {'unowned','local_seal_partition'}:vision_byowner[token['owner_id']].append(token)
        # Restore source line geometry from fresh raw, never infer token boxes.
        raw=read(BASE/'raw/pages'/f'{pid}.json')
        from paid_B_geometry import px
        line_boxes={i:px(line['bbox_normalized'],s['width_px'],s['height_px']) for i,line in enumerate(raw['lines'])}
        mismatches=[]
        for region in regions:
            vt=vision_byowner.get(region['owner_id'],[]);rt=owned.get(region['owner_id'],[])
            vtext=render_tokens(vt,line_boxes)
            rtext='\n'.join(t['text'] for t in sorted(rt,key=lambda t:(t['bbox_original_px'][1],t['bbox_original_px'][0],t['source_line_index'])))
            values={'actual_paid_B':region['B_text'],'fresh_Vision':vtext,'fresh_RapidOCR':rtext}
            if len({norm(v) for v in values.values()})<=1:continue
            mismatches.append({**region,'observed_texts':values,'literal_sequences':{k:literals(v) for k,v in values.items()},
                               'Vision_token_ids':[t['token_id'] for t in vt],
                               'Rapid_real_line_indices':[t['source_line_index'] for t in rt],
                               'Vision_min_candidate_confidence_uncalibrated':min((t['candidate_confidence_uncalibrated'] for t in vt),default=None),
                               'Rapid_min_confidence_uncalibrated':min((t['confidence_uncalibrated'] for t in rt),default=None),
                               'decision':'unresolved_source_image_adjudication_required',
                               'local_models_agree':norm(vtext)==norm(rtext),
                               'local_agreement_proves_correctness':False})
        vp=[t for t in audit['tokens'] if t['owner_kind']=='unowned']
        if mismatches or vp or rapid_unowned:
            pages.append({'cohort':s['cohort'],'page_id':pid,'document_id':s['file_id'],
                          'original_page_number':s.get('original_page_number',q),
                          'canonical_raster':{'path':s['raster_path_absolute'],'sha256':s['raster_sha256_actual'],
                                              'width_px':s['width_px'],'height_px':s['height_px']},
                          'same_B_region_disagreements':mismatches,
                          'unowned_Vision_tokens':vp,'unowned_Rapid_real_lines':rapid_unowned,
                          'new_API_calls':0,'paid_B_full167_CNY':8.35,'P2_dependency':False,
                          'policy':'Use original source image only to adjudicate these source-owned observations. Preserve contradictory visible values. No automatic full-paragraph rewrite.',
                          'raw_provenance':[{'path':item['B_normalized_path'],'sha256':sha(item['B_normalized_path'])},
                                            {'path':str(BASE/'raw/pages'/f'{pid}.json'),'sha256':sha(BASE/'raw/pages'/f'{pid}.json')},
                                            {'path':str(RAPID/f'{pid}.json'),'sha256':sha(RAPID/f'{pid}.json')}]})
        summary.update({'source_pages':1,'queue_pages':bool(mismatches or vp or rapid_unowned),
                        'same_region_disagreements':len(mismatches),'unowned_Vision_tokens':len(vp),
                        'unowned_Rapid_real_lines':len(rapid_unowned),
                        'regions_local_models_agree_but_B_differs':sum(m['local_models_agree'] for m in mismatches)})
    write(DEST/'source_disagreement_queue.json',pages)
    write(DEST/'queue_summary.json',{'counts':dict(summary),'new_API_calls':0,'no_automatic_text_changes':True,
          'paid_B_text_dependency_full167_CNY':8.35,'P2_read':False,'references_read':False,
          'queue_sha256':sha(DEST/'source_disagreement_queue.json'),'protocol_sha256':sha(DEST/'protocol_before_queue.json')})
    for p,v in protocol['files_sha256'].items():assert sha(p)==v,p
    print(json.dumps(dict(summary)))

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);a=p.parse_args()
    freeze() if a.action=='freeze' else run()
