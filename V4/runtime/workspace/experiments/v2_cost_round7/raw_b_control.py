"""Paid full-B control retaining actual image-contained OCR and raw table cells.

No A/P2, legacy final text, reference text or page-specific rules enter outputs.
Raw provider frames remain explicit. No signed asset URLs are copied.
"""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'experiments/v2_cost_round7/apple_vision'))
from paid_B_geometry import inputs
from raw_B_geometry_stats import raw_page
from raw_B_geometry import project_item

OUT=ROOT/'test_run/v2_cost_round7/raw_B_control_v2'


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x')as f:json.dump(value,f,ensure_ascii=False,indent=2)


def run():
    items=inputs();cache={}
    common={p['page_id']:p for p in json.loads((ROOT/'test_run/v2_cost_round7/source_input_manifest.json').read_text())['pages']}
    image_children=0
    frozen={'protocol':'raw_B_actual_layout_plus_image_OCR_v1',
            'created_at':datetime.now(timezone.utc).isoformat(),'code_sha256':sha(__file__),
            'pages':len(items),'source_selection':'all same167, before new candidate scoring',
            'rule':'actual provider layout order; image content_layouts in actual array order; unique matrix indices row-major; preserve unplaced cells',
            'B_body_image_text_dependency':'actual paid B full167 8.35 CNY, not a free anchor',
            'new_API_calls':0,'uses_legacy_final_or_A_P2_or_reference':False,
            'development_disclosure':'F22 rotated image-contained body observation motivated a generic route; this is not a new blind test',
            'geometry_adapter_sha256':sha(ROOT/'experiments/v2_cost_round7/apple_vision/raw_B_geometry.py')}
    write(OUT/'protocol_before_candidate.json',frozen)
    result=[]
    for item in items:
        src=item['source'];raw,request,index=raw_page(item,cache)
        image_children+=sum(bool(c.get('text'))for image in raw.get('images')or[] for c in image.get('content_layouts')or[])
        projection=project_item(item,src['width_px'],src['height_px'])
        regions={r['owner_id']:r for r in projection['blocks']}
        image_map={r['layout_id']:r for r in raw.get('images')or[]}
        table_map={r['layout_id']:r for r in raw.get('tables')or[]}
        sections=[];tables=[];used=set();warnings=[]
        def text_section(text,owner,kind='body'):
            if text:sections.append({'section':kind,'text':text,'actual_raw_B_owner_id':owner})
        def image_text(image):
            for ci,child in enumerate(image.get('content_layouts')or[]):
                text_section(child.get('text',''),child.get('layout_id',image['layout_id']+f'/image_text{ci}'))
        def table_text(table):
            cells=table.get('cells')or[];matrix=table.get('matrix')or[];order=[]
            for row in matrix:
                for ci in row:
                    if isinstance(ci,int)and 0<=ci<len(cells)and ci not in order:order.append(ci)
            missing=[ci for ci in range(len(cells))if ci not in order]
            if missing:warnings.append('Unplaced raw table cells preserved after matrix-owned cells.')
            order+=missing
            text_section('\n'.join(cells[ci].get('text','')for ci in order),table['layout_id'],'table')
            tables.append({'actual_raw_B_layout_id':table['layout_id'],'raw_matrix':matrix,
                           'cells':[{'index':ci,'text':cell.get('text',''),
                                     'raw_position':cell.get('position')}for ci,cell in enumerate(cells)],
                           'geometry':regions.get(table['layout_id']),
                           'association_human_verified':False})
        for layout in raw.get('layouts')or[]:
            rid=layout['layout_id'];kind=layout.get('type');used.add(rid)
            if kind=='seal':continue
            if kind=='image':image_text(image_map.get(rid,{'layout_id':rid}))
            elif kind=='table':table_text(table_map.get(rid,{'layout_id':rid}))
            else:text_section(layout.get('text',''),rid)
        for rid,image in image_map.items():
            if rid not in used:image_text(image);warnings.append('Image OCR lacked parent layout; content preserved.')
        for rid,table in table_map.items():
            if rid not in used:table_text(table);warnings.append('Table lacked parent layout; content preserved.')
        raw_ref={'path':request['output_raw_part'],'sha256':sha(request['output_raw_part']),
                 'request_id':request['request_id'],'physical_input_sha256':request['input_sha256'],
                 'actual_page_array_index':index,'actual_page_num':raw['page_num']}
        seals=[{'text':r['text'],'region_id':r['owner_id'],'bbox_original_px':r.get('bbox_original_px'),
                'geometry_status':r['geometry_status']}for r in projection['seals']]
        evidence_path=OUT/'evidence'/(src['page_id']+'.json')
        write(evidence_path,{'page_id':src['page_id'],'raw_ref':raw_ref,'sections':sections,
                            'tables':tables,'seals':seals,'projection':projection})
        result.append({'cohort':src['cohort'],'page_id':src['page_id'],
                       'document_id':src['file_id'],'page_number':common[src['page_id']]['original_page_number'],
                       'route':'raw_paid_B_layout_image_content_control',
                       'text':'\n'.join(s['text']for s in sections),'sections':sections,
                       'seal':'\n'.join(s['text']for s in seals),'seals':seals,
                       'tables':tables,'fields':None,'regions':projection['blocks'],
                       'capabilities':{'structure':'unknown','tables':'unknown','seals':'supported',
                                       'fields':'unsupported','source_provenance':'supported'},
                       'source_refs':[raw_ref,{'path':src['raster_path_absolute'],'sha256':src['raster_sha256_actual']},
                                      {'path':str(evidence_path),'sha256':sha(evidence_path)}],
                       'api_request_ids':[q['request_id']for q in item['B_requests']],
                       'handoff_page_ref':None,'source_coordinate_basis_dpi':src.get('raster_dpi',200),
                       'source_coordinate_unit':'px','source_coordinate_origin':'top-left',
                       'geometry_transform_proofs':projection['geometry_transform_proofs'],
                       'local_latency_ms':0,'warnings':warnings+projection['geometry_warnings']})
    path=OUT/'candidate.jsonl'
    with path.open('x')as f:
        for row in result:f.write(json.dumps(row,ensure_ascii=False)+'\n')
    write(OUT/'summary.json',{'pages':len(result),'candidate_sha256':sha(path),
                              'model_API_CNY':'8.35','new_API_calls':0,
                              'image_OCR_child_sections':image_children,
                              'production_admitted':False,'formal_handoff_complete':False})
    print(json.dumps({'pages':len(result),'candidate':str(path),'new_API_calls':0}))


if __name__=='__main__':run()
