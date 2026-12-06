# Same frozen glyph/ownership/topology algorithm as fuse_DS_B.py SHA 4b504acf8062ed33502267279bc74c835842848d150922b346b733f639803ff4; adds explicit DS normalized-to-source frame proof and scope-status metadata only.
"""Actual DeepSeek text/rich OCR plus explicitly paid raw-B geometry and seals.

Only DS visible glyphs enter body/table text. B is charged for geometry, images
and explicit seal text. Unknown DS regions remain in final source order. No A,
P2, old final text, reference text, API invocation or confidence fabrication.
"""
from collections import Counter
from datetime import datetime,timezone
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
import argparse,copy,json
from paid_B_geometry import BASE,ROOT,inputs,read,sha,write,norm,inside,fraction,area
from raw_B_geometry import project_item,CALIBRATION

OUT=BASE/'deepseek_B_fusion'
RULES={
    'version':'actual_DS_body_raw_B_geometry_seals_v1',
    'scope':'all167 in frozen source manifest; refuse missing/extra/duplicate DS pages',
    'body_and_table_text':'actual DS visible glyphs only; never fill absent DS characters from paid B or any A/P2',
    'DS_geometry':'actual 0..1000 rich boxes mapped directly to original source pixels; same four-rotation synthetic probe supports original orientation',
    'B_geometry':'actual raw metadata + calibrated quarter frame adapter; invalid/nonquarter positions unassigned, no clipping',
    'seal_partition':'only unique explicit paid-B seal containing >=0.8 of every DS box, with nonempty full DS visible text a normalized substring of actual B seal text; preserve DS seal glyphs separately',
    'body_ownership':'unique actual B cell priority then body region containing every DS box center and >=0.8 of each box; unknown remains final pending section',
    'table_binding':'exact one HTML table, unique actual B table bbox IoU>=0.5, exact row/column/rowspan/colspan topology. Use DS actual cell strings with B geometry and preserve outside-table visible glyphs.',
    'reading_order':'DS returned section order; within bound tables B row/column order, no post-hoc gold-guided sort',
    'unknown_or_unparsed':'full visible glyphs retained in final pending section at provider order; raw output remains referenced',
    'text_purpose':'no fabricated region/word/cell positions; flat DS text plus B seal, B table mapping explicitly unknown',
    'coverage':'finish stop and high/absent confidence do not establish text completeness; image regions without visible OCR flagged',
    'confidence':'DS independent OCR probabilities unavailable, confidence null; B/DS detections not calibrated correctness',
    'billing':'full167 actual paid B8.35 + actual DS purpose receipts (nominal0.2505 each); never free anchors or per-region discounts',
    'reference_reads':False,'P2_reads':False,'A_reads':False,'new_API_calls':0,
}

def glyphs(text):return Counter(c for c in text if not c.isspace())
def iou(a,b):
    common=area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])])
    return common/max(area(a)+area(b)-common,1e-10)
def union(boxes):return [min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes)]

class TableHTML(HTMLParser):
    """Visible data conservation plus explicit HTML cell/span topology."""
    def __init__(self):
        super().__init__(convert_charrefs=True);self.table_count=0;self.depth=0;self.row=-1;self.current=None
        self.cells=[];self.outside=[];self.invalid=[]
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=='table':
            self.table_count+=1;self.depth+=1
            if self.depth>1:self.invalid.append('nested_table')
        elif tag=='tr' and self.depth:self.row+=1
        elif tag in {'td','th'} and self.depth:
            if self.current is not None:self.invalid.append('nested_cell')
            try:rs,cs=int(attrs.get('rowspan','1')),int(attrs.get('colspan','1'))
            except ValueError:rs,cs=0,0
            if rs<1 or cs<1:self.invalid.append('invalid_span')
            self.current={'row_input':self.row,'rowspan':rs,'colspan':cs,'parts':[]}
        elif tag=='br':
            (self.current['parts'] if self.current is not None else self.outside).append('\n')
    def handle_endtag(self,tag):
        if tag in {'td','th'} and self.current is not None:
            self.current['text']=''.join(self.current.pop('parts'));self.cells.append(self.current);self.current=None
        elif tag=='table':self.depth-=1
    def handle_data(self,data):(self.current['parts'] if self.current is not None else self.outside).append(data)
    def topology(self):
        if self.current is not None:self.invalid.append('unclosed_cell')
        occupied={};result=[]
        for index,cell in enumerate(self.cells):
            row=cell['row_input'];col=0
            if row<0:self.invalid.append('cell_without_row');continue
            while (row,col) in occupied:col+=1
            for r in range(row,row+cell['rowspan']):
                for c in range(col,col+cell['colspan']):
                    if (r,c) in occupied:self.invalid.append('overlapping_spans')
                    occupied[r,c]=index
            result.append({'row':row,'col':col,'rowspan':cell['rowspan'],'colspan':cell['colspan'],'text':cell['text']})
        return result

def freeze():
    deps=[Path(__file__).resolve(),Path(__file__).with_name('raw_B_geometry.py'),Path(__file__).with_name('raw_B_geometry_stats.py'),
          CALIBRATION,OUT/'synthetic_rich_coordinate_calibration.json',BASE/'input_manifest.json']
    write(OUT/'fusion_rules_before_real_candidate_scores_with_DS_frame.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'rules':RULES,
          'files_sha256':{str(p):sha(p) for p in deps},'real_DS_score_results_read':False,'new_API_calls':0})

def owner_for(boxes,projection):
    if not boxes:return None
    def matched(regions):return [r for r in regions if r.get('bbox_original_px') and all(inside(b,r['bbox_original_px']) and fraction(b,r['bbox_original_px'])>=.8 for b in boxes)]
    cells=matched(projection['cells'])
    if len(cells)==1:return cells[0]
    if cells:return None
    body=matched(projection['body']);return body[0] if len(body)==1 else None

def run(candidate,purpose,output):
    protocol=read(OUT/'fusion_rules_before_real_candidate_scores_with_DS_frame.json');assert protocol['rules']==RULES
    for p,v in protocol['files_sha256'].items():assert sha(p)==v,p
    candidate=Path(candidate).resolve();output=Path(output).resolve()
    dsrows={}
    for line in candidate.read_text().splitlines():
        r=json.loads(line);assert r['page_id'] not in dsrows;dsrows[r['page_id']]=r
        assert r['route'].endswith(purpose)
    items=inputs();assert set(dsrows)=={i['source']['page_id'] for i in items} and len(dsrows)==167
    # Freeze complete actual observations before parsing their page contents.
    write(output/'input_candidate_freeze.json',{'created_utc':datetime.now(timezone.utc).isoformat(),'DS_candidate_path':str(candidate),
          'DS_candidate_sha256':sha(candidate),'purpose':purpose,'rules_ref':{'path':str(OUT/'fusion_rules_before_real_candidate_scores_with_DS_frame.json'),'sha256':sha(OUT/'fusion_rules_before_real_candidate_scores_with_DS_frame.json')},
          'paid_B_raw_files_sha256':{q['output_raw_part']:sha(q['output_raw_part']) for i in items for q in i['B_requests']}})
    records=[];counts=Counter();DSreceipts={}
    for item in items:
        s=item['source'];pid=s['page_id'];ds=dsrows[pid];projection=project_item(item,s['width_px'],s['height_px'])
        DSproofs=[]
        if purpose=='rich_layout_recognition':
            DSproofs=[{'provider':'DeepSeek official rich OCR','source_frame':{'width':1000,'height':1000,'unit':'actual_provider_normalized_0_1000','rotation':0},
                       'target_frame':{'width':s['width_px'],'height':s['height_px'],'unit':'px','origin':'top-left'},
                       'affine_3x3':[[s['width_px']/1000,0,0],[0,s['height_px']/1000,0],[0,0,1]],'applied_rotation':0,'rotation_direction':'counterclockwise',
                       'area_scale':s['width_px']*s['height_px']/1000000,'four_corner_roundtrip_max_error':0,
                       'source_raster_ref':{'path':s['raster_path_absolute'],'sha256':s['raster_sha256_actual']},
                       'empirical_calibration_ref':{'path':str(OUT/'synthetic_rich_coordinate_calibration.json'),'sha256':sha(OUT/'synthetic_rich_coordinate_calibration.json')},
                       'source_content_or_true_text_coverage_verified':False}]
        regmap={r['region_id']:r for r in ds.get('regions') or []};sections=[];tables=[];partition=[];audit=[]
        for si,section in enumerate(ds['sections']):
            text=section['text'];rid=section.get('source_region_id');reg=regmap.get(rid)
            boxes=reg.get('boxes_original_px') if reg else None
            invalid=boxes and any(b[0]<0 or b[1]<0 or b[2]>s['width_px'] or b[3]>s['height_px'] or b[0]>b[2] or b[1]>b[3] for b in boxes)
            if invalid:boxes=None
            seals=[b for b in projection['seals'] if boxes and b.get('bbox_original_px') and all(inside(a,b['bbox_original_px']) and fraction(a,b['bbox_original_px'])>=.8 for a in boxes)
                   and norm(text) and norm(text) in norm(b['text'])]
            if len(seals)==1:
                partition.append(text);audit.append({'DS_section_index':si,'region_id':rid,'status':'separate_DS_seal_glyphs_preserved','paid_B_seal_owner':seals[0]['owner_id']});continue
            mapped=False
            if reg and reg['provider_label'].strip().lower()=='table' and '<table' in reg['raw_content'].lower() and boxes:
                parser=TableHTML();parser.feed(reg['raw_content']);cells=parser.topology();outside=''.join(parser.outside)
                candidates=[b for b in projection['blocks'] if b['type']=='table' and b.get('table') and b.get('bbox_original_px') and iou(union(boxes),b['bbox_original_px'])>=.5]
                topology=lambda cc:sorted((c['row'],c['col'],c['rowspan'],c['colspan']) for c in cc)
                if parser.table_count==1 and not parser.invalid and len(candidates)==1 and topology(cells)==topology(candidates[0]['table']['cells']):
                    table=candidates[0];bykey={(c['row'],c['col'],c['rowspan'],c['colspan']):c for c in table['table']['cells']}
                    bound=[]
                    for cell in sorted(cells,key=lambda c:(c['row'],c['col'])):
                        b=bykey[(cell['row'],cell['col'],cell['rowspan'],cell['colspan'])]
                        bound.append({**copy.deepcopy(b),'text':cell['text'],'text_source':'actual_DS_HTML_cell','confidence':None,
                                      'geometry_source':'actual_paid_B_raw_cell','DS_independent_word_geometry':None,'pairing_human_reviewed':False})
                    tabletext='\n'.join(c['text'] for c in bound)
                    if glyphs(text)==glyphs(tabletext+outside):
                        if outside:sections.append({'section':'unowned_pending_review','text':outside,'DS_region_id':rid,'note':'Visible noncell HTML content preserved.'})
                        sections.append({'section':'table','text':tabletext,'DS_region_id':rid,'actual_B_table_id':table['id']})
                        tables.append({'source_B_table_id':table['id'],'DS_region_id':rid,'bbox':table.get('bbox'),'bbox_unit':'px',
                                       'n_rows':table['table']['n_rows'],'n_cols':table['table']['n_cols'],'cells':bound,
                                       'alignment_class':'model_topology_equal_unreviewed_not_true_cell_probability'})
                        audit.append({'DS_section_index':si,'region_id':rid,'status':'unique_B_table_exact_HTML_grid_topology_glyph_conserved','actual_B_table_id':table['id']})
                        mapped=True
            if mapped:continue
            owner=owner_for(boxes,projection)
            sections.append({'section':'body' if owner and owner['kind']=='body' else 'unowned_pending_review','text':text,
                             'DS_region_id':rid,'source_B_owner_id':owner['owner_id'] if owner else None,
                             'DS_original_boxes':boxes,'word_geometry':None})
            audit.append({'DS_section_index':si,'region_id':rid,'status':'unique_B_body_owner' if owner and owner['kind']=='body' else 'unowned_or_unparsed_preserved_in_final',
                          'raw_geometry_invalid':bool(invalid),'provider_label':reg['provider_label'] if reg else None})
        original=''.join(x['text'] for x in ds['sections']);body='\n'.join(x['text'] for x in sections)
        assert glyphs(original)==glyphs(body+''.join(partition))
        seal='\n'.join(b['text'] for b in projection['seals'])
        image_gaps=[r['region_id'] for r in regmap.values() if r['provider_label'].strip().lower()=='image' and not r['text'].strip()]
        ap=output/'page_audits'/f'{pid}.json'
        write(ap,{'page_id':pid,'section_assignments':audit,'DS_local_seal_text_partition':partition,
                  'DS_visible_nonspace_glyphs':sum(glyphs(original).values()),'all_DS_visible_glyphs_conserved':True,
                  'image_regions_without_visible_OCR_text':image_gaps,'provider_finish_reason':ds['provider_finish_reason'],
                  'complete_source_text_coverage_proven':False,'B_body_table_glyphs_borrowed':False,'word_bbox_fabricated':False})
        refs=copy.deepcopy(ds['source_refs'])+[{'path':str(ap),'sha256':sha(ap)}]
        ids=list(ds['api_request_ids'])
        for q in item['B_requests']:
            refs.append({'path':q['output_raw_part'],'sha256':sha(q['output_raw_part']),'request_id':q['request_id'],'role':'actual_paid_B_full_page_geometry_seals'})
            ids.append(q['request_id'])
        for ref in ds['source_refs']:
            if ref.get('physical_key') and 'cold_modeled_API_CNY' in ref:DSreceipts[ref['physical_key']]=ref
        hp=output/'handoff_pages'/f'{pid}.json'
        source_path=Path(s['source_path']);source_path=source_path if source_path.is_absolute() else Path(s['manifest_path']).parent/source_path
        handoff={'source':{'path':str(source_path.resolve()),'sha256':sha(source_path)},
                 'source_page':{'page_id':pid,'original_page_number':s.get('original_page_number',s['page_number']),'execution_page_number':s['page_number']},
                 'canonical_image':{'path':s['raster_path_absolute'],'sha256':s['raster_sha256_actual'],'width_px':s['width_px'],'height_px':s['height_px'],
                                    'coordinate_basis_dpi':200,'intrinsic_image_dpi':'unknown'},
                 'final_output':{'text':body,'sections':sections,'seal_text':seal},'tables':tables,'seals':projection['seals'],'images':projection['images'],
                 'unmapped_paid_B_table_geometry':[b for b in projection['blocks'] if b['type']=='table' and b['id'] not in {t['source_B_table_id'] for t in tables}],
                 'DS_seal_glyph_partition':partition,'source_refs':refs,'geometry_transform_proofs':[projection['geometry_transform_proofs']]+DSproofs,
                 'verification_status':'experimental_DS_body_B_structure_partial_source_review_required'}
        write(hp,{'handoff':handoff})
        records.append({'cohort':s['cohort'],'page_id':pid,'document_id':s['file_id'],'page_number':s.get('original_page_number',s['page_number']),
                        'text':body,'sections':sections,'seal':seal,'tables':tables,'seals':projection['seals'],'regions':copy.deepcopy(ds.get('regions')),'fields':None,
                        'capabilities':{'structure':'unknown','tables':'unknown','seals':'supported','fields':'unsupported','source_provenance':'supported'},
                        'route':'DS_'+purpose+'_literal_body_paid_raw_B_geometry_seals_v1','source_refs':refs,'api_request_ids':ids,
                        'handoff_page_ref':{'path':str(hp),'sha256':sha(hp)},'geometry_transform_proofs':[projection['geometry_transform_proofs']]+DSproofs,
                        'scope_partition_status':'B_seal_geometry_and_literal_only_unreviewed' if purpose=='rich_layout_recognition' else 'unestablished_flat_DS_text_with_added_paid_B_seal',
                        'combined_text_contract':'DS visible OCR glyphs preserved; text purpose has no independently established body/seal division.',
                        'local_DS_seal_partition':partition,'provider_finish_reason':ds['provider_finish_reason'],'new_API_calls':0,
                        'warnings':['DS body/table text uses actual returned glyphs only; actual B geometry/seal is paid8.35, not truth.',
                                    'Unmapped/truncated/image-only observations do not establish full source coverage.',
                                    'Matching HTML grid topology is model-derived association, not human cell verification.']})
        counts.update({'pages':1,'DS_regions':len(regmap),'mapped_tables':len(tables),'unknown_final_sections':sum(x['section']=='unowned_pending_review' for x in sections),
                       'DS_local_seal_partitions':len(partition),'image_only_regions':len(image_gaps),'nonstop_pages':ds['provider_finish_reason']!='stop','empty_DS_body_pages':not bool(body.strip())})
    cp=output/'candidate.jsonl'
    with cp.open('x',encoding='utf8') as f:
        for r in records:f.write(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n')
    cost=sum((Decimal(r['cold_modeled_API_CNY']) for r in DSreceipts.values()),Decimal(0))
    assert sha(candidate)==read(output/'input_candidate_freeze.json')['DS_candidate_sha256']
    write(output/'candidate_freeze.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'candidate_sha256':sha(cp),'counts':dict(counts),
          'DS_unique_actual_receipts':list(DSreceipts.values()),'DS_actual_modeled_API_CNY':str(cost),'full_B_modeled_API_CNY':'8.35',
          'full_route_modeled_API_CNY':str(cost+Decimal('8.35')),'no_A_or_P2_dependency':True,'no_B_body_table_text_filled':True,
          'all_DS_visible_glyphs_conserved_including_separate_seal_partition':True,'human_gold_pages':0,'new_blind_test':False,'new_API_calls':0})
    print(json.dumps({'counts':dict(counts),'full_route_API_CNY':str(cost+Decimal('8.35'))}))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);p.add_argument('--candidate');p.add_argument('--purpose',choices=['text_recognition','rich_layout_recognition']);p.add_argument('--output');a=p.parse_args()
    freeze() if a.action=='freeze' else run(a.candidate,a.purpose,a.output)
