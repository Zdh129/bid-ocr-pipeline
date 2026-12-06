"""Three observations in actual raw-B regions, page billing and real-A boundary.

Freezes source-only region agreement before looking at A text or score reports.
Actual accurate requests are available only for identical canonical source SHA.
Missing original A receipts become explicit proposed paid work, never results.
"""
from collections import Counter,defaultdict
from datetime import datetime,timezone
import hashlib,json
from pathlib import Path
from paid_B_geometry import BASE,ROOT,inputs,read,sha,write,norm,inside,fraction,render_tokens
from raw_B_paid_regions import paid_regions
from raw_B_geometry import CALIBRATION
OUT=BASE/'raw_B_consensus_v2'
RAPID=ROOT/'test_run/v2_cost_round7/rapid_hybrid/raw'
RULES={
    'version':'triple_local_paid_raw_B_source_only_v2',
    'B_text':'actual raw paid B body/cells/images.content_layouts, full167 B8.35 CNY dependency; never gold',
    'geometry':'actual raw meta positive CCW quarter rotation, empirically calibrated; invalid/skew regions unassigned',
    'Vision':'new original full167 word ownership under raw_B_geometry_v2; no old text or P2',
    'Rapid':'new full167 real line bbox unique cell/body center with >=0.8 line area inside, no invented character boxes',
    'consensus':'B/Vision/Rapid NFKC ignore whitespace exact case/punctuation/sequence agreement; requires known unique same-region geometry; no confidence-based verification',
    'risk':'any same-region disagreement, unassigned local glyphs, unverified B geometry or raw B content without geometry',
    'fallback_scope':'region source review but accurate request billed once per entire page; no whole-file closure or regional fractional API discount',
    'existing_A_eligibility':'actual successful main accurate receipt with canonical_sha256 identical to original source PNG only; transformed submitted input captured; no P2 as free original A',
    'missing_A':'request plan/drycost only, no API submission by this script; root coordinates budget',
    'reference_reads':False,'baseline_body_reads':False,'P2_read':False,'new_API_calls':0,
}

def key_for(q):
    identity={'input_sha256':q['input_sha256'],'endpoint':q['endpoint'],'params':{k:str(v) for k,v in q.get('params',{}).items()}}
    key=hashlib.sha256(json.dumps(identity,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return key,identity
def rect(poly):return [min(p[0] for p in poly),min(p[1] for p in poly),max(p[0] for p in poly),max(p[1] for p in poly)]

def freeze():
    files={str(Path(__file__).resolve()):sha(__file__),str(Path(__file__).with_name('raw_B_paid_regions.py')):sha(Path(__file__).with_name('raw_B_paid_regions.py')),
           str(CALIBRATION):sha(CALIBRATION),str(BASE/'paid_B_geometry_v2_raw_frame/candidate_freeze.json'):sha(BASE/'paid_B_geometry_v2_raw_frame/candidate_freeze.json')}
    for item in inputs():
        pid=item['source']['page_id']
        for p in [RAPID/f'{pid}.json',BASE/'paid_B_geometry_v2_raw_frame/ownership_audits'/f'{pid}.json',item['request_plan_path']]+[q['output_raw_part'] for q in item['B_requests']]:
            if str(p) not in files:files[str(p)]=sha(p)
    write(OUT/'protocol_before_source_gate.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'rules':RULES,'files_sha256':files,
          'A_response_text_not_read_before_routing':True,'quality_reports_not_read_by_router':True})

def run():
    protocol=read(OUT/'protocol_before_source_gate.json');assert protocol['rules']==RULES
    for p,v in protocol['files_sha256'].items():assert sha(p)==v,p
    ledger=read(ROOT/'test_run/collection/ledger.json')['requests'];pages=[];queue=[];existing={};missing=[];counts=Counter();Bunits={}
    for item in inputs():
        s=item['source'];pid=s['page_id'];regions,projection,rawB,Breq,Bindex=paid_regions(item)
        rapid=read(RAPID/f'{pid}.json');audit=read(BASE/'paid_B_geometry_v2_raw_frame/ownership_audits'/f'{pid}.json')
        byVision=defaultdict(list)
        for t in audit['tokens']:
            if t['owner_kind'] not in {'unowned','local_seal_partition'}:byVision[t['owner_id']].append(t)
        rawVision=read(BASE/'raw/pages'/f'{pid}.json');from paid_B_geometry import px
        line_boxes={i:px(l['bbox_normalized'],s['width_px'],s['height_px']) for i,l in enumerate(rawVision['lines'])}
        byRapid=defaultdict(list);unownedRapid=[]
        for i,line in enumerate(rapid['blocks']):
            box=rect(line['box'])
            sr=[r for r in projection['seals'] if r.get('bbox_original_px') and inside(box,r['bbox_original_px']) and fraction(box,r['bbox_original_px'])>=.8 and norm(line['txt']) and norm(line['txt']) in norm(r['text'])]
            if len(sr)==1:continue
            poss=[r for r in regions if r.get('bbox_original_px') and inside(box,r['bbox_original_px']) and fraction(box,r['bbox_original_px'])>=.8]
            cell=[r for r in poss if r['kind']=='cell'];poss=cell or poss
            line_record={'index':i,'text':line['txt'],'bbox_original_px':box,'polygon_original_px':line['box'],'confidence_uncalibrated':line['score']}
            if len(poss)==1:byRapid[poss[0]['owner_id']].append(line_record)
            else:unownedRapid.append(line_record)
        region_rows=[];reasons=[]
        for r in regions:
            vt=byVision.get(r['owner_id'],[]);rt=byRapid.get(r['owner_id'],[])
            vtext=render_tokens(vt,line_boxes);rtext='\n'.join(x['text'] for x in sorted(rt,key=lambda l:(l['bbox_original_px'][1],l['bbox_original_px'][0],l['index'])))
            observations={'paid_raw_B':r['B_text'],'fresh_Vision':vtext,'fresh_RapidOCR':rtext}
            agree=bool(r.get('bbox_original_px')) and len({norm(v) for v in observations.values()})==1
            rr={**r,'observed_texts':observations,'triple_literal_agreement':agree,
                'accepted_without_A':agree,'source_review_required':not agree,'Vision_token_ids':[t['token_id'] for t in vt],
                'Rapid_real_line_indices':[l['index'] for l in rt]}
            region_rows.append(rr)
        unownedVision=[t for t in audit['tokens'] if t['owner_kind']=='unowned']
        if any(not r['accepted_without_A'] for r in region_rows):reasons.append('same_region_disagreement_or_unknown_geometry')
        if unownedVision or unownedRapid:reasons.append('local_glyphs_without_unique_paid_B_region')
        if projection['geometry_transform_proofs']['transform_status']=='uncertain_no_geometry_assignment':reasons.append('raw_B_frame_uncertain')
        if projection['geometry_transform_proofs']['invalid_raw_rectangles_not_clipped']:reasons.append('raw_B_invalid_rectangles_preserved_unassigned')
        # Raw page text outside all positioned elements remains a provider gap,
        # not an invented position. Whole-page source review is still required.
        needed=bool(reasons)
        selected=None
        if needed:
            plans=read(item['request_plan_path'])['requests']
            candidates=[q for q in plans if q['endpoint']=='accurate' and q.get('kind')=='scheme_a_main' and q.get('page_id')==pid and q.get('canonical_sha256')==s['raster_sha256_actual']]
            candidates.sort(key=lambda q:('_orig_scheme_a_' not in q['request_id'],q['request_id']))
            for q in candidates:
                key,identity=key_for(q);lp=ledger.get(key);receipt=ROOT/'test_run/collection/responses'/f'{key}.json'
                if not lp or lp.get('status')!='success' or not receipt.exists():continue
                rc=read(receipt)
                if rc.get('identity')!=identity or rc.get('payload_sha256')!=lp.get('response_sha256'):continue
                selected={'physical_key':key,'request_id':q['request_id'],'endpoint':'accurate','fee_fen':lp['cost_fen'],
                          'input_path':q['image_path'],'input_sha256':q['input_sha256'],'canonical_sha256':q['canonical_sha256'],
                          'canonical_raw_output':q['canonical_raw_output'],'canonical_raw_sha256':sha(q['canonical_raw_output']),
                          'api_raw_output':q['api_raw_output'],'receipt_path':str(receipt),'receipt_sha256':sha(receipt),
                          'actual_success_verified':True,'request_coordinate_transform':q.get('scale_to_canonical'),
                          'request':q,'fee_scope':'full actual image request once, not per-region'}
                existing[key]=selected;break
            if selected is None:
                missing.append({'cohort':s['cohort'],'page_id':pid,'document_id':s['file_id'],'original_page_number':s.get('original_page_number',s['page_number']),
                                'canonical_image_path':s['raster_path_absolute'],'canonical_sha256':s['raster_sha256_actual'],
                                'width_px':s['width_px'],'height_px':s['height_px'],'endpoint':'accurate',
                                'params':{'language_type':'CHN_ENG','detect_direction':'true','probability':'true','vertexes_location':'true','recognize_granularity':'small','paragraph':'false'},
                                'drycost_fen':4,'status':'counterfactual_missing_actual_receipt_not_submitted',
                                'input_preparation_required':'source-only image encoding under existing 8192px/form-size compatibility contract; root budget dispatch'})
        for q in item['B_requests']:
            key,identity=key_for(q);lp=ledger.get(key);assert lp and lp['status']=='success'
            Bunits[key]={'physical_key':key,'request_id':q['request_id'],'endpoint':q['endpoint'],'fee_fen':lp['cost_fen'],'page_count':q['page_count'],
                         'input_sha256':q['input_sha256'],'receipt_path':str(ROOT/'test_run/collection/responses'/f'{key}.json')}
        page={'cohort':s['cohort'],'page_id':pid,'document_id':s['file_id'],'requires_paid_A_page':needed,'reasons':reasons,
              'regions':region_rows,'unowned_Vision_tokens':unownedVision,'unowned_Rapid_real_lines':unownedRapid,
              'existing_paid_A':selected,'missing_paid_A_receipt':needed and selected is None,
              'geometry_transform_proofs':[projection['geometry_transform_proofs']],
              'canonical_raster':{'path':s['raster_path_absolute'],'sha256':s['raster_sha256_actual']},
              'raw_B_page_ref':{'path':Breq['output_raw_part'],'sha256':sha(Breq['output_raw_part']),'page_array_index':Bindex}}
        pages.append(page)
        if needed:queue.append(page)
        counts.update({'pages':1,'regions':len(region_rows),'consensus_regions':sum(r['accepted_without_A'] for r in region_rows),
                       'risk_regions':sum(not r['accepted_without_A'] for r in region_rows),'risk_pages':needed,
                       'existing_paid_A_pages':selected is not None,'missing_paid_A_pages':needed and selected is None})
    write(OUT/'source_gate_pages.json',pages);write(OUT/'source_disagreement_queue.json',queue)
    write(OUT/'missing_original_A_request_plan_dry.json',{'requests':missing,'drycost_CNY':sum(x['drycost_fen'] for x in missing)/100,
          'new_API_calls':0,'root_dispatch_required':True,'not_actual_output_or_complete_candidate':True})
    dependencies=list(Bunits.values())+[{k:v for k,v in p.items() if k!='request'} for p in existing.values()]
    write(OUT/'actual_dependency_union.json',{'physical_requests':dependencies,'unique_physical_requests':len(dependencies),
          'B_CNY':sum(q['fee_fen'] for q in Bunits.values())/100,'existing_A_CNY':sum(q['fee_fen'] for q in existing.values())/100,
          'actual_existing_boundary_CNY':sum(q['fee_fen'] for q in dependencies)/100,'missing_receipt_pages':len(missing),
          'hypothetical_completion_new_A_CNY':sum(q['drycost_fen'] for q in missing)/100,
          'no_per_region_partial_billing':True,'actual_existing_boundary_is_not_complete_fallback_route':bool(missing)})
    write(OUT/'source_plan_freeze.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'counts':dict(counts),
          'source_gate_pages_sha256':sha(OUT/'source_gate_pages.json'),'source_queue_sha256':sha(OUT/'source_disagreement_queue.json'),
          'actual_dependency_union_sha256':sha(OUT/'actual_dependency_union.json'),'protocol_sha256':sha(OUT/'protocol_before_source_gate.json'),
          'A_text_read_for_routing':False,'reference_reads':False,'P2_read':False,'new_API_calls':0,'whole167_accuracy_established':False})
    for p,v in protocol['files_sha256'].items():assert sha(p)==v,p
    print(json.dumps(dict(counts)));print(read(OUT/'actual_dependency_union.json')['actual_existing_boundary_CNY'],len(missing))

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);a=p.parse_args()
    freeze() if a.action=='freeze' else run()
