# Derived generic ownership renderer from original SHA 7ad3b8e5c385e336d3bf635531347a1fe2a3a16069703455628c29962231d0e4; actual raw frame adapter replaces legacy normalized geometry.
"""New paid-B geometry candidate, using only fresh Vision body/table glyphs.

B body/table text is projected away before assignment. Only explicit actual B
seal text may enter final seal output. Unknown/cross-cell tokens remain visible
in a pending-review section; every original Vision character is accounted for.
No baseline, P2, silver reference, or quality report is imported here.
"""
from collections import Counter, defaultdict
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import raw_B_geometry as RAW
import re
import unicodedata

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT/'test_run/v2_cost_round7/apple_vision/tiles_2048_overlap128_v1'
OUT = BASE/'paid_B_geometry_v2_raw_frame'
COHORTS = {
    'original': ('test_run/pipeline_contract.json', 'test_run/request_plan.json'),
    'external': ('test_run/v2_round2/new_materials/pipeline_contract.json', 'test_run/v2_round2/new_materials/request_plan.json'),
    'holdout': ('test_run/v2_round3/holdout/materials/pipeline_contract.json', 'test_run/v2_round3/holdout/materials/request_plan.json'),
}
RULES = {
    'version': 'paid_B_geometry_raw_frame_Vision_words_v2',
    'body_table_text_source': 'new full167 Vision raw only; B text projected away',
    'geometry': 'Actual raw B meta frame; provider-calibrated CCW quarter rotations to original PNG; nonquarter and invalid raw frames unassigned; real Vision substring boxes',
    'word_ownership': 'unique cell containing center and >=0.8 fraction of word bbox; otherwise unique body block with same criterion; cells have priority, overlap/cross-cell unresolved retained externally',
    'seal_partition': 'unique actual B seal containing center and >=0.8 word bbox; token normalized literal is a substring of that B seal text; B seal text used only in seal output',
    'gap_characters': 'keep every original UTF16 gap/punctuation/space; inherit adjacent word ownership only when adjacent owners agree, or sole boundary neighbor; else external pending review, never fake bbox',
    'within_region_order': 'group exact source-line tokens, preserve UTF16 order in each group, sort groups by original line top then left then source line index',
    'between_blocks_order': 'actual B normalized block reading_order, tie original B array index; table cells sorted row,col; no B body/table strings',
    'unknown_ownership': 'all unresolved tokens remain in an explicit unowned_pending_review final section after mapped B blocks',
    'image_semantics': 'actual B image bbox and asset metadata retained, no image/body OCR text borrowed',
    'character_conservation': 'exact reconstruction of every source line by UTF16 ranges; each token appears once in mapped body, table, pending, or separately preserved local seal partition; added formatting separators logged separately',
    'paid_B': 'full actual167 dependency, cold modeled API8.35 CNY; no free anchors or prorated text discounts',
    'new_API_calls': 0, 'network_calls': 0, 'workers': 1,
    'no_page_specific_rules': True, 'reference_text_used_by_candidate': False, 'P2_read': False,
    'development_disclosure': 'F12 directed source observation motivated generic cell-order route; not a new blind test; no page-ID or target-text exceptions',
}

def read(p): return json.loads(Path(p).read_text())
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p, v):
    p = Path(p); p.parent.mkdir(parents=True, exist_ok=True)
    with p.open('x', encoding='utf8') as f: json.dump(v, f, ensure_ascii=False, indent=2)
def norm(s): return ''.join(c for c in unicodedata.normalize('NFKC', s) if not c.isspace())
def area(b): return max(0,b[2]-b[0])*max(0,b[3]-b[1])
def fraction(a,b): return area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])])/max(area(a),1e-10)
def inside(a,b):
    x,y=(a[0]+a[2])/2,(a[1]+a[3])/2
    return b[0]<=x<=b[2] and b[1]<=y<=b[3]
def px(bb,w,h):
    x,y,a,b=bb
    return [x*w,(1-y-b)*h,(x+a)*w,(1-y)*h]

def inputs():
    rows = []
    manifest = read(BASE/'input_manifest.json')
    for cohort,(cp,rp) in COHORTS.items():
        segments={s['tag']:s for s in read(ROOT/cp)['segments']}
        requests=read(ROOT/rp)['requests']
        for source in manifest:
            if source['cohort'] != cohort: continue
            sg=segments[source['file_id']]
            b_requests=[q for q in requests if q['endpoint']=='docparser_standard' and source['page_id'] in q['page_map'].values()]
            assert b_requests, source['page_id']
            rows.append({'source':source,'B_normalized_path':sg['orig_b_doc'],
                         'B_requests':b_requests,'contract_path':str(ROOT/cp),'request_plan_path':str(ROOT/rp)})
    assert len(rows)==167
    return rows

def freeze():
    if (OUT/'protocol_before_candidate.json').exists(): raise ValueError('fresh freeze required')
    hashes={str(Path(__file__).resolve()):sha(__file__),str(BASE/'input_manifest.json'):sha(BASE/'input_manifest.json'),
            str(BASE/'observations_freeze.json'):sha(BASE/'observations_freeze.json')}
    for dep in [Path(RAW.__file__),Path(RAW.__file__).with_name('raw_B_geometry_stats.py'),Path(RAW.__file__).with_name('calibrate_raw_B.py'),Path(RAW.__file__).with_name('paid_B_geometry.py'),RAW.CALIBRATION]:
        hashes[str(dep)]=sha(dep)
    inp=inputs()
    request_units={}
    for row in inp:
        src=row['source']
        paths=[row['B_normalized_path'],row['contract_path'],row['request_plan_path'],src['raster_path_absolute'],
               BASE/'merged_raw/pages'/f'{src["page_id"]}.json']
        for q in row['B_requests']:
            paths.extend([q['output_raw_part'],q['pdf_path']])
            assert sha(q['pdf_path'])==q['input_sha256']
            request_units[(src['cohort'],q['request_id'])]={'cohort':src['cohort'],'request_id':q['request_id'],
                'endpoint':q['endpoint'],'input_sha256':q['input_sha256'],'page_count':q['page_count'],
                'page_map':q['page_map'],'raw_path':q['output_raw_part'],'raw_sha256':sha(q['output_raw_part'])}
        for p in paths:
            if str(p) not in hashes: hashes[str(p)]=sha(p)
    write(OUT/'protocol_before_candidate.json', {'frozen_utc':datetime.now(timezone.utc).isoformat(),
          'rules':RULES,'files_sha256':hashes,'input_page_count':167,'file_count':48,
          'B_physical_dependencies':list(request_units.values()),'B_page_units':sum(r['page_count'] for r in request_units.values()),
          'B_cold_modeled_API_CNY':8.35,'Vision_new_inference_calls':0,'new_cloud_calls':0,
          'B_actual_outputs_already_collected':True,'freeze_before_candidate_scoring':True})
    print('paid_B_geometry_v1 global protocol frozen')

def projected_regions(doc,q,w,h):
    page=next(p for p in doc['pages'] if p['page_number']==q)
    sx,sy=w/page['width'],h/page['height']
    def bb(a): return [a[0]*sx,a[1]*sy,a[2]*sx,a[3]*sy]
    blocks=[];cells=[];body=[];seals=[];images=[]
    for index,b in enumerate(doc['blocks']):
        if b['page']!=q: continue
        p={k:copy.deepcopy(b[k]) for k in ('id','type','bbox','bbox_unit','reading_order') if k in b}
        p['block_index']=index
        p['bbox_original_px']=bb(b['bbox']) if b.get('bbox') else None
        if b['type']=='table' and b.get('table'):
            t=b['table'];p['table']={k:copy.deepcopy(t[k]) for k in ('n_rows','n_cols') if k in t};p['table']['cells']=[]
            for index_c,c in enumerate(t.get('cells',[])):
                r={k:copy.deepcopy(c[k]) for k in ('row','col','rowspan','colspan','bbox') if k in c}
                r.update({'owner_id':f'{b["id"]}/cell{index_c}','source_B_table_id':b['id'],'kind':'cell',
                          'bbox_original_px':bb(c['bbox']) if c.get('bbox') else None})
                p['table']['cells'].append(r);cells.append(r)
        elif b['type']=='seal':
            # The sole source of allowed B text in this candidate.
            p['text']=b.get('text','');p['owner_id']=b['id'];p['kind']='seal';seals.append(p)
        elif b['type']=='image':
            # Keep image/asset metadata, explicitly exclude any OCR text.
            for key in ('image','asset_id','image_ref','asset_ref','path'):
                if key in b:p[key]=copy.deepcopy(b[key])
            images.append(p)
        else:
            p['owner_id']=b['id'];p['kind']='body';body.append(p)
        blocks.append(p)
    return {'page':page,'blocks':blocks,'cells':cells,'body':body,'seals':seals,'images':images,
            'assets':copy.deepcopy(doc.get('assets',[])),'geometry_scale':[sx,sy]}

def tokens_for_lines(raw):
    tokens=[];line_bboxes={}
    w,h=raw['analysis_width_px'],raw['analysis_height_px']
    for li,line in enumerate(raw['lines']):
        encoded=line['text'].encode('utf-16-le');words=sorted(line['words'],key=lambda x:x['utf16_location'])
        line_bboxes[li]=px(line['bbox_normalized'],w,h)
        cursor=0;line_tokens=[]
        def add(start,end,word=None):
            text=encoded[start*2:end*2].decode('utf-16-le')
            t={'token_id':f'{line["line_id"]}:{start}:{end}', 'source_line_index':li,
               'source_line_id':line['line_id'],'utf16_start':start,'utf16_end':end,'text':text,
               'candidate_confidence_uncalibrated':line['candidate_confidence'],
               'bbox_original_px':px(word['bbox_normalized'],w,h) if word and word.get('bbox_normalized') else None,
               'bbox_source':'actual_Vision_substring_API' if word and word.get('bbox_normalized') else None,
               'kind':'word' if word else 'gap_character', 'owner_id':None,'owner_kind':'unowned',
               'ownership_status':'pending_review'}
            line_tokens.append(t)
        for word in words:
            start,end=word['utf16_location'],word['utf16_location']+word['utf16_length']
            assert start>=cursor and end*2<=len(encoded)
            if start>cursor:add(cursor,start)
            assert encoded[start*2:end*2].decode('utf-16-le')==word['text']
            add(start,end,word);cursor=end
        if cursor*2<len(encoded):add(cursor,len(encoded)//2)
        assert ''.join(t['text'] for t in line_tokens)==line['text']
        tokens.extend(line_tokens)
    assert len({t['token_id'] for t in tokens})==len(tokens)
    return tokens,line_bboxes

def assign(tokens,projection):
    def candidates(token,regions):
        bb=token['bbox_original_px']
        return [r for r in regions if r.get('bbox_original_px') and inside(bb,r['bbox_original_px']) and fraction(bb,r['bbox_original_px'])>=.8]
    for token in tokens:
        if token['kind']!='word' or token['bbox_original_px'] is None:continue
        sr=[s for s in candidates(token,projection['seals']) if norm(token['text']) and norm(token['text']) in norm(s['text'])]
        if len(sr)==1:
            token.update(owner_id=sr[0]['owner_id'],owner_kind='local_seal_partition',ownership_status='geometry_and_actual_B_seal_literal');continue
        if len(sr)>1:
            token['ownership_status']='ambiguous_overlapping_B_seals';continue
        cr=candidates(token,projection['cells'])
        if len(cr)==1:
            token.update(owner_id=cr[0]['owner_id'],owner_kind='cell',ownership_status='unique_cell_geometry');continue
        if len(cr)>1:
            token['ownership_status']='multiple_cell_owners';continue
        if any(c.get('bbox_original_px') and fraction(token['bbox_original_px'],c['bbox_original_px'])>.2 for c in projection['cells']):
            token['ownership_status']='cross_cell_or_insufficient_cell_overlap';continue
        br=candidates(token,projection['body'])
        if len(br)==1:token.update(owner_id=br[0]['owner_id'],owner_kind='body',ownership_status='unique_body_geometry')
        elif len(br)>1:token['ownership_status']='multiple_body_owners'
        else:token['ownership_status']='no_unique_B_owner'
    byline=defaultdict(list)
    for token in tokens:byline[token['source_line_index']].append(token)
    for line in byline.values():
        for i,token in enumerate(line):
            if token['kind']!='gap_character':continue
            left=next((t for t in reversed(line[:i]) if t['kind']=='word'),None)
            right=next((t for t in line[i+1:] if t['kind']=='word'),None)
            neighbors=[t for t in (left,right) if t is not None]
            owners={(t['owner_kind'],t['owner_id']) for t in neighbors}
            if len(owners)==1 and neighbors and neighbors[0]['owner_id'] is not None:
                token.update(owner_id=neighbors[0]['owner_id'],owner_kind=neighbors[0]['owner_kind'],ownership_status='adjacent_word_owner_inference_no_box')
            else:token['ownership_status']='gap_between_different_or_unknown_owners'

def render_tokens(tokens,line_bboxes):
    byline=defaultdict(list)
    for t in tokens:byline[t['source_line_index']].append(t)
    line_ids=sorted(byline,key=lambda li:(line_bboxes[li][1],line_bboxes[li][0],li))
    return '\n'.join(''.join(t['text'] for t in sorted(byline[li],key=lambda t:t['utf16_start'])) for li in line_ids)

def run():
    protocol=read(OUT/'protocol_before_candidate.json')
    assert protocol['rules']==RULES
    for p,v in protocol['files_sha256'].items(): assert sha(p)==v,p
    records=[];audits=[];totals=Counter()
    source_hash_cache={}
    for item in inputs():
        src=item['source'];pid=src['page_id'];q=src['page_number'];cohort=src['cohort']
        raw_path=BASE/'merged_raw/pages'/f'{pid}.json';raw=read(raw_path)
        projected=RAW.project_item(item,raw['analysis_width_px'],raw['analysis_height_px'])
        tokens,line_bboxes=tokens_for_lines(raw);assign(tokens,projected)
        owners=defaultdict(list)
        for t in tokens:owners[t['owner_id'] if t['owner_kind']!='unowned' else None].append(t)
        sections=[];tables=[]
        for block in sorted(projected['blocks'],key=lambda b:(b.get('reading_order',b['block_index']),b['block_index'])):
            if block['type'] in {'image','seal'}:continue
            if block['type']=='table' and 'table' in block:
                table={'source_B_table_id':block['id'],'bbox':block.get('bbox'),'bbox_original_px':block.get('bbox_original_px'),
                       'n_rows':block['table'].get('n_rows'),'n_cols':block['table'].get('n_cols'),'cells':[],'text_source':'fresh_Vision_only'}
                for cell in sorted(block['table']['cells'],key=lambda c:(c['row'],c['col'])):
                    owned=owners.get(cell['owner_id'],[]);text=render_tokens(owned,line_bboxes)
                    table['cells'].append({**cell,'text':text,'token_ids':[t['token_id'] for t in owned],
                                           'status':'local_observation_unreviewed' if owned else 'no_local_text_observed_not_verified_empty'})
                table_text='\n'.join(c['text'] for c in table['cells'])
                sections.append({'section':'table','text':table_text,'source_B_block_id':block['id'],'text_source':'fresh_Vision_only'})
                tables.append(table)
            else:
                owned=owners.get(block.get('owner_id'),[])
                if owned:sections.append({'section':'body','text':render_tokens(owned,line_bboxes),'source_B_block_id':block['id'],
                                          'text_source':'fresh_Vision_only','token_ids':[t['token_id'] for t in owned]})
        pending=owners.get(None,[])
        if pending:sections.append({'section':'unowned_pending_review','text':render_tokens(pending,line_bboxes),
                                    'text_source':'fresh_Vision_only','token_ids':[t['token_id'] for t in pending],
                                    'warning':'Unknown/cross-cell words remain visible and require source review.'})
        local_seal=[t for t in tokens if t['owner_kind']=='local_seal_partition']
        seal='\n'.join(b['text'] for b in projected['seals'])
        original=''.join(line['text'] for line in raw['lines'])
        reconstructed=''.join(t['text'] for t in tokens)
        assert original==reconstructed
        body_tokens=[t for t in tokens if t['owner_kind']!='local_seal_partition']
        assert Counter(original)==Counter(''.join(t['text'] for t in body_tokens+local_seal))
        expected_ids=Counter(t['token_id'] for t in body_tokens)
        emitted=[]
        for section in sections:
            if section['section']=='table':
                table=next(t for t in tables if t['source_B_table_id']==section['source_B_block_id'])
                emitted += [i for c in table['cells'] for i in c['token_ids']]
            else:emitted+=section.get('token_ids',[])
        assert Counter(emitted)==expected_ids
        body='\n'.join(s['text'] for s in sections)
        audit={'cohort':cohort,'page_id':pid,'tokens':tokens,'source_line_count':len(raw['lines']),
               'source_line_text_chars':len(original),'source_page_newline_separators':max(0,len(raw['lines'])-1),
               'reconstructed_source_lines_sha256':hashlib.sha256(reconstructed.encode()).hexdigest(),
               'original_source_lines_sha256':hashlib.sha256(original.encode()).hexdigest(),
               'every_original_UTF16_range_reconstructed':True,'each_token_owned_exactly_once':True,
               'glyph_multiset_conserved_including_separate_local_seal':True,
               'mapped_body_table_glyph_chars':sum(len(t['text']) for t in tokens if t['owner_kind'] in {'body','cell'}),
               'pending_glyph_chars':sum(len(t['text']) for t in pending),
               'local_seal_partition_glyph_chars':sum(len(t['text']) for t in local_seal),
               'local_seal_partition_text':render_tokens(local_seal,line_bboxes),
               'local_seal_text_replaced_only_by_explicit_paid_B_seal_output':True,
               'B_body_table_text_borrowed':False,'added_body_formatting_separators':len(body)-sum(len(t['text']) for t in body_tokens),
               'pending_requires_source_review':bool(pending),'source_review_status':'unreviewed'}
        audit_path=OUT/'ownership_audits'/f'{pid}.json';write(audit_path,audit)
        source_path=Path(src['source_path'])
        if not source_path.is_absolute():source_path=Path(src['manifest_path']).parent/source_path
        source_path=source_path.resolve()
        if str(source_path) not in source_hash_cache:source_hash_cache[str(source_path)]=sha(source_path)
        b_refs=[]
        for r in item['B_requests']:
            b_refs.append({'kind':'actual_paid_B_raw','path':r['output_raw_part'],'sha256':sha(r['output_raw_part']),
                           'request_id':r['request_id'],'endpoint':'docparser_standard','input_sha256':r['input_sha256']})
        source_refs=[{'kind':'original_source','path':str(source_path),'sha256':source_hash_cache[str(source_path)],
                      'original_page_number':src.get('original_page_number',q)},
                     {'kind':'original_raster','path':src['raster_path_absolute'],'sha256':src['raster_sha256_actual']},
                     {'kind':'fresh_local_Vision','path':str(raw_path),'sha256':sha(raw_path)},
                     {'kind':'raw_B_rotation_calibration','path':str(RAW.CALIBRATION),'sha256':sha(RAW.CALIBRATION)},
                     {'kind':'word_ownership_and_glyph_conservation','path':str(audit_path),'sha256':sha(audit_path)}]+b_refs
        handoff={'source':{'path':str(source_path),'sha256':source_hash_cache[str(source_path)]},
                 'source_page':{'execution_page_number':q,'original_page_number':src.get('original_page_number',q),
                                'cohort':cohort,'page_id':pid,'source_selection_id':src.get('source_selection_id')},
                 'canonical_image':{'path':src['raster_path_absolute'],'sha256':src['raster_sha256_actual'],
                                    'width_px':src['width_px'],'height_px':src['height_px'],'coordinate_basis_dpi':src['raster_dpi'],'intrinsic_image_dpi':'unknown'},
                 'tables':tables,'seals':projected['seals'],'images':projected['images'],'assets':projected['assets'],
                 'final_output':{'text':body,'sections':sections,'seal_text':seal},
                 'local_seal_partition':{'text':audit['local_seal_partition_text'],'tokens':[t['token_id'] for t in local_seal]},
                 'ownership_audit_ref':{'path':str(audit_path),'sha256':sha(audit_path)},'source_refs':source_refs,
                 'geometry_transform_proofs':[projected['geometry_transform_proofs']],
                 'verification_status':'experimental_requires_independent_source_structure_review'}
        hp=OUT/'handoff_pages'/f'{pid}.json';write(hp,{'schema_version':'experimental_paid_B_geometry_handoff:1.0.0','handoff':handoff})
        row={'cohort':cohort,'page_id':pid,'document_id':src['file_id'],'page_number':src.get('original_page_number',q),
             'execution_page_number':q,'text':body,'sections':sections,'tables':tables,'seal':seal,'seals':projected['seals'],
             'images':projected['images'],'fields':None,'regions':projected['blocks'],
             'capabilities':{'structure':'supported','tables':'supported','seals':'supported','fields':'unsupported','source_provenance':'supported'},
             'route':'Vision_tiled_words_raw_B_geometry_v2','source_refs':source_refs,'api_request_ids':[r['request_id'] for r in item['B_requests']],
             'local_latency_ms':raw['elapsed_sec']*1000,'new_API_calls':0,'cold_modeled_full167_B_CNY':8.35,
             'body_table_text_source':'fresh_Vision_only','B_body_or_table_text_borrowed':False,'B_seal_text_used':True,
             'local_seal_partition_text':audit['local_seal_partition_text'],'pending_review_text':render_tokens(pending,line_bboxes),
             'handoff_page_ref':{'path':str(hp),'sha256':sha(hp)},'glyph_conservation_audit':{k:v for k,v in audit.items() if k!='tokens'},
             'geometry_transform_proofs':[projected['geometry_transform_proofs']],
             'geometry_warnings':projected['geometry_warnings'],
             'warnings':['B geometry and seal text are actual paid observations, not human truth.',
                         'Unknown/cross-cell tokens remain in final pending-review section.',
                         'Local glyph conservation does not prove correct recognition, table ownership or complete source coverage.',
                         'New candidate after directed F12 development observation; no new blind accuracy claim.']}
        records.append(row);audits.append({k:v for k,v in audit.items() if k!='tokens'})
        totals.update({'pages':1,'tables':len(tables),'tokens':len(tokens),'pending_tokens':len(pending),'local_seal_tokens':len(local_seal),
                       'pending_glyph_chars':audit['pending_glyph_chars'],'source_line_text_chars':len(original),
                       'pages_with_pending':bool(pending),'local_seal_partition_glyph_chars':audit['local_seal_partition_glyph_chars']})
    assert len(records)==167
    cp=OUT/'candidate.jsonl'
    with cp.open('x',encoding='utf8') as f:
        for r in records:f.write(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n')
    write(OUT/'all_page_conservation.json',audits)
    for p,v in protocol['files_sha256'].items():assert sha(p)==v,p
    write(OUT/'candidate_freeze.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'candidate_sha256':sha(cp),
          'rules_sha256':sha(OUT/'protocol_before_candidate.json'),'implementation_sha256':sha(__file__),
          'totals':dict(totals),'all_page_character_conservation':True,
          'B_cold_modeled_API_CNY':8.35,'new_API_calls':0,'P2_read':False,'reference_reads_by_candidate':False,
          'raw_Vision_outputs_unchanged':True,'inputs_unchanged':True,'human_gold_pages':0,
          'notes':'Unknown glyphs are in final body pending section. Explicit local seal glyphs are retained separately; final seal comes solely from actual B.'})
    print(json.dumps(dict(totals),ensure_ascii=False))

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);a=p.parse_args()
    freeze() if a.action=='freeze' else run()
