"""No-B DeepSeek rich source handoff with actual HTML topology and unknowns.

The driver and generated reader use only the Python standard library. No B, A,
P2, local-model text, old final text or silver references are read or priced in.
"""
from collections import Counter
from datetime import datetime,timezone
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
import argparse,copy,hashlib,json

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'test_run/v2_cost_round7/apple_vision/deepseek_standalone'
COMMON=ROOT/'test_run/v2_cost_round7/source_input_manifest.json'
CALIBRATION=ROOT/'test_run/v2_cost_round7/apple_vision/deepseek_B_fusion/synthetic_rich_coordinate_calibration.json'
RULES={
    'version':'DS_rich_only_typed_source_handoff_v1','pages':'same full167, include all finish length pages; no successful-only filtering',
    'dependencies':'actual DS purpose receipts + original local sources/images only; no paid B/A/P2 or other recognizer text',
    'body':'actual DS visible returned text; preserve provider region order',
    'tables':'parse actual HTML row/col/span grid; no B topology; cell bbox and confidence null, table parent region boxes retained',
    'seals':'only literal nonempty regions with actual provider label seal/stamp; absence means unknown, no B seal or keyword inference',
    'images':'actual image-region boxes with original image/file references; no claim that empty image region has no text',
    'unparsed_or_partial':'all visible glyphs retained; raw provider string referenced; unsupported table grammar remains serialized/unknown',
    'geometry':'actual rich 0..1000 parent boxes directly map original source frame; no invented word/character/cell coordinates',
    'confidence':'null; provider exposes no independently calibrated recognition probability',
    'generation':'new experimental typed source-bound adapter, original-source pages distinct from final bid pages; physical source files remain referenced, not a portable archive claim',
    'price':'nominal full1670.2505 CNY =1.5 CNY/1000 pages OCR component only; actual receipt union must agree; quality not inferred from price',
    'reference_reads':False,'new_API_calls':0,'whole167_real_accuracy':None,
}
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x',encoding='utf8') as f:json.dump(v,f,ensure_ascii=False,indent=2)
def glyphs(s):return Counter(c for c in s if not c.isspace())

class HTMLGrid(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.tables=0;self.depth=0;self.row=-1;self.current=None;self.cells=[];self.outside=[];self.invalid=[]
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=='table':
            self.tables+=1;self.depth+=1
            if self.depth>1:self.invalid.append('nested_table')
        elif tag=='tr' and self.depth:self.row+=1
        elif tag in {'td','th'} and self.depth:
            if self.current is not None:self.invalid.append('nested_cell')
            try:rs,cs=int(attrs.get('rowspan','1')),int(attrs.get('colspan','1'))
            except ValueError:rs,cs=0,0
            if rs<1 or cs<1:self.invalid.append('invalid_span')
            self.current={'row':self.row,'rowspan':rs,'colspan':cs,'parts':[]}
        elif tag=='br':(self.current['parts'] if self.current is not None else self.outside).append('\n')
    def handle_endtag(self,tag):
        if tag in {'td','th'} and self.current is not None:
            self.current['text']=''.join(self.current.pop('parts'));self.cells.append(self.current);self.current=None
        elif tag=='table':self.depth-=1
    def handle_data(self,data):(self.current['parts'] if self.current is not None else self.outside).append(data)
    def grid(self):
        occupied={};cells=[]
        if self.current is not None:self.invalid.append('unclosed_cell')
        for index,cell in enumerate(self.cells):
            row=cell['row'];col=0
            if row<0:self.invalid.append('cell_without_row');continue
            while (row,col) in occupied:col+=1
            for r in range(row,row+cell['rowspan']):
                for c in range(col,col+cell['colspan']):
                    if (r,c) in occupied:self.invalid.append('overlapping_cells')
                    occupied[r,c]=index
            cells.append({**cell,'col':col,'bbox':None,'confidence':None,'cell_geometry_status':'not_exposed_by_provider',
                          'recognition_confidence_status':'unavailable_not_calibrated','source':'actual_DS_HTML_cell'})
        return cells

READER='''"""Experimental DS source-bound stdlib generation adapter; no OCR/network."""
from pathlib import Path
import copy,hashlib,json
def _sha(p):
 h=hashlib.sha256()
 with Path(p).open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def iter_pages(index_path,verify_hashes=True):
 index_path=Path(index_path).resolve();root=index_path.parent;index=json.loads(index_path.read_text());seen=set();checked={}
 if index['schema_version']!='DS-source-recognition-index:1.0.0':raise ValueError('Unknown DS source contract')
 for entry in index['pages']:
  path=(root/entry['path']).resolve()
  if not path.is_relative_to(root):raise ValueError('Page reference leaves index root')
  if verify_hashes and _sha(path)!=entry['sha256']:raise ValueError('DS page hash mismatch')
  core=json.loads(path.read_text());record=core['generation_record'];pid=record['page_id']
  if pid in seen:raise ValueError('Duplicate DS page identity')
  seen.add(pid)
  if verify_hashes:
   for ref in core['handoff']['source_refs']:
    if not isinstance(ref,dict) or not ref.get('path') or not ref.get('sha256'):continue
    p=Path(ref['path']);key=str(p.resolve())
    if key not in checked:checked[key]=_sha(p)
    if checked[key]!=ref['sha256']:raise ValueError('DS raw/source reference changed')
  yield copy.deepcopy(record)
 if len(seen)!=index['page_count']:raise ValueError('DS page coverage mismatch')
'''

def freeze():
    write(OUT/'rules_before_candidate.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'rules':RULES,
          'implementation_sha256':sha(__file__),'source_manifest_sha256':sha(COMMON),
          'DS_synthetic_coordinate_calibration_sha256':sha(CALIBRATION),'real_material_quality_scores_read':False})

def run(candidate,output):
    frozen=read(OUT/'rules_before_candidate.json');assert frozen['rules']==RULES and frozen['implementation_sha256']==sha(__file__)
    assert frozen['source_manifest_sha256']==sha(COMMON)
    source={p['page_id']:p for p in read(COMMON)['pages']};candidate=Path(candidate).resolve();output=Path(output).resolve()
    input_sha=sha(candidate);rows={}
    for l in candidate.read_text().splitlines():
        r=json.loads(l);assert r['page_id'] not in rows;rows[r['page_id']]=r
        assert r['route'].endswith('rich_layout_recognition')
    assert set(rows)==set(source) and len(rows)==167
    write(output/'input_freeze.json',{'actual_DS_candidate':{'path':str(candidate),'sha256':input_sha},
          'rule_freeze_ref':{'path':str(OUT/'rules_before_candidate.json'),'sha256':sha(OUT/'rules_before_candidate.json')},
          'source_manifest_ref':{'path':str(COMMON),'sha256':sha(COMMON)},'B_A_P2_dependencies':False})
    index=[];result=[];counts=Counter();receipts={};verified_sources={}
    for pid,s in source.items():
        ds=rows[pid];regmap={r['region_id']:r for r in ds.get('regions') or []};sections=[];tables=[];seals=[];images=[];audit=[]
        for si,section in enumerate(ds['sections']):
            text=section['text'];rid=section.get('source_region_id');reg=regmap.get(rid);label=reg['provider_label'].strip().lower() if reg else None
            if label in {'seal','stamp'}:
                seals.append({'region_id':rid,'text':text,'provider_label':reg['provider_label'],'boxes_original_px':reg.get('boxes_original_px'),
                              'confidence':None,'source':'actual_DS_explicit_seal_label','human_reviewed':False});continue
            if label=='image':
                images.append({'region_id':rid,'source_image':{'path':s['image_path'],'sha256':s['image_sha256']},
                               'boxes_original_px':reg.get('boxes_original_px'),'visible_OCR_text':text,
                               'text_coverage_status':'unknown_image_region_not_empty_source_proof'})
            bound=False
            if reg and label=='table' and '<table' in reg['raw_content'].lower():
                parser=HTMLGrid();parser.feed(reg['raw_content']);cells=parser.grid();outside=''.join(parser.outside)
                tabletext='\n'.join(c['text'] for c in sorted(cells,key=lambda c:(c['row'],c['col'])))
                if parser.tables==1 and not parser.invalid and glyphs(text)==glyphs(tabletext+outside):
                    if outside:sections.append({'section':'unclassified','text':outside,'source_region_id':rid})
                    sections.append({'section':'table','text':tabletext,'source_region_id':rid})
                    tables.append({'table_id':pid+':'+rid,'provider_label':reg['provider_label'],
                                   'parent_region_boxes_original_px':reg.get('boxes_original_px'),'cell_bbox':None,
                                   'n_rows':max((c['row']+c['rowspan'] for c in cells),default=0),'n_cols':max((c['col']+c['colspan'] for c in cells),default=0),
                                   'cells':cells,'raw_HTML':reg['raw_content'],'confidence':None,
                                   'source_alignment':'actual_HTML_model_topology_only_no_independent_cell_geometry_or_human_check'})
                    audit.append({'region_id':rid,'status':'actual_HTML_grid_parsed_visible_glyphs_conserved'});bound=True
            if not bound:
                sections.append({'section':'body' if reg and label not in {'table','image'} else 'unclassified','text':text,
                                 'source_region_id':rid,'boxes_original_px':reg.get('boxes_original_px') if reg else None,
                                 'word_bbox':None,'confidence':None})
                audit.append({'region_id':rid,'status':'visible_glyphs_preserved_unparsed_table' if label=='table' else 'literal_DS_source_region'})
        original=''.join(x['text'] for x in ds['sections']);text='\n'.join(x['text'] for x in sections);seal_text='\n'.join(x['text'] for x in seals) if any(x['text'].strip() for x in seals) else None
        assert glyphs(original)==glyphs(text+''.join(x['text'] for x in seals))
        for p,expected in [(s['source_path'],s['source_sha256']),(s['image_path'],s['image_sha256'])]:
            if p not in verified_sources:verified_sources[p]=sha(p)
            assert verified_sources[p]==expected
        source_refs=copy.deepcopy(ds['source_refs'])
        for ref in source_refs:
            if ref.get('physical_key') and 'cold_modeled_API_CNY' in ref:receipts[ref['physical_key']]=ref
        w,h=s['original_manifest_row']['width_px'],s['original_manifest_row']['height_px']
        proof={'provider':'DeepSeek rich','source_frame':{'width':1000,'height':1000,'unit':'provider_normalized_0_1000','rotation':0},
               'target_frame':{'width':w,'height':h,'unit':'px'},'affine_3x3':[[w/1000,0,0],[0,h/1000,0],[0,0,1]],
               'applied_rotation':0,'rotation_direction':'counterclockwise','area_scale':w*h/1000000,
               'empirical_calibration_ref':{'path':str(CALIBRATION),'sha256':sha(CALIBRATION)},'real_page_alignment_independently_verified':False}
        source_page={'page_id':pid,'original_page_number':s['original_page_number'],'execution_page_number':s['page_number'],
                     'page_basis':s['original_manifest_row'].get('source_page_basis','configured_manifest_page'),'original_manifest_row':s['original_manifest_row']}
        image={'path':s['image_path'],'sha256':s['image_sha256'],'width_px':w,'height_px':h,'coordinate_basis_dpi':200,'intrinsic_image_dpi':'unknown'}
        coverage={'provider_finish_reason':ds['provider_finish_reason'],'truncated':ds['provider_finish_reason']!='stop',
                  'empty_visible_body':not bool(text.strip()),'image_only_regions_without_text':sum(not bool(x['visible_OCR_text'].strip()) for x in images),
                  'text_seal_table_completeness_proven':False,'real_human_reviewed':False}
        record={'contract_version':'DS-source-generation-record:1.0.0','page_id':pid,'cohort':s['cohort'],'source_file_id':s['file_id'],
                'source_sha256':s['source_sha256'],'source_file':s['source_path'],'source_page':source_page,'canonical_image':image,
                'final_text':text,'final_text_sha256':hashlib.sha256(text.encode()).hexdigest(),'sections':sections,'tables':tables,'seal_text':seal_text,
                'seal_observations':seals if seals else None,'source_regions':ds.get('regions'),'image_observations':images,
                'generation_pagination':{'status':'not_generated','final_bid_page_number':None},'needs_review':True,'coverage':coverage,
                'confidence':None,'source_refs':source_refs,'geometry_transform_proofs':[proof]}
        core={'schema_version':'DS-source-handoff:1.0.0','handoff':{'source':{'original_file':{'path':s['source_path'],'sha256':s['source_sha256']},'file_id':s['file_id']},
               'source_page':source_page,'canonical_image':image,'source_regions':ds.get('regions'),'tables':tables,'images':images,
               'seal_observations':seals if seals else None,'final_output':{'text':text,'sections':sections,'seal_text':seal_text},
               'source_refs':source_refs,'geometry_transform_proofs':[proof],'coverage':coverage,'review_status':'unreviewed'},'generation_record':record}
        page=output/'pages'/f'{pid}.json';write(page,core);index.append({'page_id':pid,'path':str(page.relative_to(output)),'sha256':sha(page)})
        ap=output/'glyph_audits'/f'{pid}.json';write(ap,{'page_id':pid,'assignments':audit,'all_visible_DS_glyphs_conserved':True,'DS_visible_nonspace_chars':sum(glyphs(original).values()),
                                                     'no_B_or_other_recognizer_characters_added':True,'coverage':coverage})
        result.append({'cohort':s['cohort'],'page_id':pid,'document_id':s['file_id'],'page_number':s['original_page_number'],
                       'route':'DS_rich_only_typed_source_handoff_v1','text':text,'sections':sections,'tables':tables,'seal':seal_text,'seals':seals if seals else None,
                       'regions':ds.get('regions'),'images':images,'fields':None,
                       'capabilities':{'structure':'supported','tables':'supported' if tables else 'unknown','seals':'supported' if seal_text else 'unknown','fields':'unsupported','source_provenance':'supported'},
                       'source_refs':source_refs+[{'path':str(ap),'sha256':sha(ap)}],'api_request_ids':ds['api_request_ids'],
                       'handoff_page_ref':{'path':str(page),'sha256':sha(page)},'geometry_transform_proofs':[proof],'provider_finish_reason':ds['provider_finish_reason'],
                       'warnings':['New DS-only source-bound structure; no paid B/A/P2 or local OCR text.',
                                   'No per-cell/word geometry or calibrated probability is exposed. Missing seal observations remain unknown.',
                                   'Finish stop and empty image regions do not establish complete source text.'], 'new_API_calls':0})
        counts.update({'pages':1,'parsed_HTML_tables':len(tables),'actual_HTML_cells':sum(len(t['cells']) for t in tables),'explicit_DS_seal_regions':len(seals),
                       'pages_without_known_DS_seal_text':seal_text is None,'nonstop_pages':coverage['truncated'],'empty_visible_body_pages':coverage['empty_visible_body'],
                       'image_only_regions':coverage['image_only_regions_without_text']})
    reader=output/'DS_source_reader.py'
    with reader.open('x') as f:f.write(READER)
    write(output/'source_index.json',{'schema_version':'DS-source-recognition-index:1.0.0','page_count':167,'pages':index,
          'reader':{'path':reader.name,'sha256':sha(reader)},'source_bound':True,'self_contained_portable_archive':False,
          'human_review_status':'unreviewed','final_bid_pagination':'not_generated'})
    cp=output/'candidate.jsonl'
    with cp.open('x',encoding='utf8') as f:
        for r in result:f.write(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n')
    cost=sum((Decimal(r['cold_modeled_API_CNY']) for r in receipts.values()),Decimal(0))
    assert sha(candidate)==input_sha
    write(output/'candidate_freeze.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'candidate_sha256':sha(cp),'counts':dict(counts),
          'DS_actual_receipt_union':list(receipts.values()),'OCR_component_API_CNY_same167':str(cost),'OCR_component_API_CNY_per1000':str(cost/Decimal(167)*1000),
          'paid_B_A_P2_cost_or_dependency':False,'local_compute_human_cost_unknown':True,'all_DS_visible_glyphs_conserved':True,
          'new_API_calls':0,'human_gold_pages':0,'new_blind_test':False,'whole167_true_accuracy':None})
    print(json.dumps({'counts':dict(counts),'OCR_component_same167_CNY':str(cost),'OCR_component_CNY_per1000':str(cost/Decimal(167)*1000)}))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);p.add_argument('--candidate');p.add_argument('--output');a=p.parse_args()
    freeze() if a.action=='freeze' else run(a.candidate,a.output)
