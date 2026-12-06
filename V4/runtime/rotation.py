"""New-source adapter for the unchanged R7 fragmentation/literal rescue rules."""
from __future__ import annotations
import copy
import json
from pathlib import Path
import subprocess
import sys

from runtime.support import HERE,WORKSPACE,configure,load,write,sha,ref,module


def raw_sections(raw):
    """Same provider array/matrix order as the original raw_b_control adapter."""
    sections=[];tables=[];used=set()
    images={r['layout_id']:r for r in raw.get('images') or []}
    tablemap={r['layout_id']:r for r in raw.get('tables') or []}
    def text(value,owner,kind='body'):
        if value:sections.append({'section':kind,'text':value,'actual_raw_B_owner_id':owner})
    def image(value):
        for i,child in enumerate(value.get('content_layouts') or []):
            text(child.get('text',''),child.get('layout_id',value['layout_id']+'/image_text'+str(i)))
    def table(value):
        cells=value.get('cells') or [];order=[]
        for row in value.get('matrix') or []:
            for i in row:
                if isinstance(i,int) and 0<=i<len(cells) and i not in order:order.append(i)
        order += [i for i in range(len(cells)) if i not in order]
        text('\n'.join(cells[i].get('text','') for i in order),value['layout_id'],'table')
        tables.append(value)
    for layout in raw.get('layouts') or []:
        rid=layout['layout_id'];kind=layout.get('type');used.add(rid)
        if kind=='seal':continue
        if kind=='image':image(images.get(rid,{'layout_id':rid}))
        elif kind=='table':table(tablemap.get(rid,{'layout_id':rid}))
        else:text(layout.get('text',''),rid)
    for rid,value in images.items():
        if rid not in used:image(value)
    for rid,value in tablemap.items():
        if rid not in used:table(value)
    return sections,tables


def apply_rotation(config,predictions):
    configure()
    from ocr_suite import local as L
    original=module(WORKSPACE/'experiments/v2_cost_round7/rotation_rescue.py','_public_rotation_rules')
    geom_dir=WORKSPACE/'experiments/v2_cost_round7/apple_vision'
    sys.path.insert(0,str(geom_dir))
    import raw_B_geometry as geometry
    from raw_B_geometry_stats import raw_page
    runtime=load(config['runtime_config']);manifest=load(config['manifest'])
    base=load(config['base_plan'])['requests'];work=Path(config['work'])/'rotation';work.mkdir()
    geometry.BASE=work/'Vision';geometry.CALIBRATION=HERE/'calibration/frozen_angle_convention.json';geometry.CACHE={}
    plans=[];decisions=[];cache={}
    for p in manifest:
        pid=p['page_id'];value=predictions[pid]
        src={'page_id':pid,'cohort':'new_materials','file_id':p['file_id'],
            'raster_path_absolute':p['raster_path'],'raster_sha256_actual':p['raster_sha256'],
            'width_px':p['width_px'],'height_px':p['height_px']}
        item={'source':src,'B_requests':[r for r in base if r['endpoint']=='docparser_standard' and pid in r['page_map'].values()]}
        raw,request,index=raw_page(item,cache)
        meta=raw.get('meta') or {};angle=meta.get('page_angle',raw.get('page_angle'))
        lines=[original.norm(t) for t in '\n'.join(s['text'] for s in value['sections']).splitlines() if original.norm(t)]
        fraction=sum(len(t)<=original.RULES['short_line_chars_max'] for t in lines)/max(1,len(lines))
        tables=raw.get('tables') or []
        children=[c for image in raw.get('images') or [] for c in image.get('content_layouts') or [] if original.norm(c.get('text',''))]
        selected=angle in original.RULES['nonzero_quarter_angle'] and len(lines)>=original.RULES['paid_pipeline_nonempty_lines_min'] and fraction>=original.RULES['short_line_fraction_min'] and not tables and len(children)>=original.RULES['B_raw_image_nonempty_children_min'] and sum(len(original.norm(c['text'])) for c in children)>=original.RULES['B_raw_image_body_chars_min']
        sections=[]
        missing_id=any(not r.get('layout_id') for kind in ['layouts','images','tables'] for r in raw.get(kind) or [])
        if selected and missing_id:
            selected=False
        if selected:
            sections,_=raw_sections(raw)
        decision={'page_id':pid,'selected_for_fresh_dual_local':selected,'use_raw_B_body':False,
            'angle':angle,'pipeline_lines':len(lines),'short_line_fraction':fraction,
            'raw_page_ref':{**ref(request['output_raw_part']),'actual_page_array_index':index},
            'source_raster_ref':ref(p['raster_path']),
            'raw_identity_status':'unknown_missing_provider_layout_id' if missing_id else 'provider_layout_ids_retained'}
        decisions.append(decision)
        if selected:plans.append((p,item,raw,sections,decision))
    write(work/'preselection_before_local.json',{'rules':original.RULES,'decisions':decisions,
        'source_page_whitelist':False,'calibration':ref(geometry.CALIBRATION),
        'calibration_scope':'Published historical synthetic calibration convention, not a new provider probe or new-material quality proof'})
    if plans:
        vision_manifest=[]
        for p,item,raw,sections,decision in plans:
            obs=L.recognize_local(p['raster_path'],'default_cpu',expected_sha256=p['raster_sha256'],runtime=runtime)
            write(work/'Rapid'/(p['page_id']+'.json'),obs)
            vision_manifest.append(item['source'])
        vp=work/'Vision_manifest.json';write(vp,vision_manifest)
        subprocess.run([runtime['vision_executable'],str(vp),str(work/'Vision/raw/pages'),runtime['vision_configuration']],check=True)
        for p,item,raw,sections,decision in plans:
            pid=p['page_id'];projection=geometry.project_item(item,p['width_px'],p['height_px'])
            write(work/'geometry'/(pid+'.json'),projection)
            R=load(work/'Rapid'/(pid+'.json'));V=load(work/'Vision/raw/pages'/(pid+'.json'))
            if V.get('status')!='success':
                decision['reason']='Vision_source_not_successful';continue
            rapid='\n'.join(b['txt'] for b in R['blocks']);vision=V.get('text',V.get('page_text',''))
            raw_text='\n'.join(s['text'] for s in sections);wanted=original.critical(raw_text)
            missingR=wanted-original.critical(rapid);missingV=wanted-original.critical(vision)
            proof=projection['geometry_transform_proofs']
            okay=proof['transform_status']==original.RULES['geometry_status_required'] and not proof['invalid_raw_rectangles_not_clipped'] and not missingR and not missingV
            decision.update(use_raw_B_body=okay,missing_critical_in_Rapid=dict(missingR),missing_critical_in_Vision=dict(missingV),
                actual_raw_projection_ref=ref(work/'geometry'/(pid+'.json')),fresh_Rapid_ref=ref(work/'Rapid'/(pid+'.json')),
                fresh_Vision_ref=ref(work/'Vision/raw/pages'/(pid+'.json')),reason='source_shape_and_dual_literal_support' if okay else 'unproven_geometry_or_critical_literal_gap')
            if okay:
                old=copy.deepcopy(predictions[pid]);predictions[pid]={**old,'text':raw_text,'sections':sections,
                    'route':'new_material_R7_dual_local_supported_raw_B_rotation_rescue',
                    'prior_route':old.get('route'),'rotation_evidence_ref':ref(work/'geometry'/(pid+'.json'))}
    write(work/'decisions.json',{'rules':original.RULES,'decisions':decisions,'all_paid_dependencies_retained':True,
        'reference_reads':0,'selected_for_replacement':[r['page_id'] for r in decisions if r['use_raw_B_body']]})
    return predictions,{'preselected_pages':len(plans),'rescued_pages':sum(r['use_raw_B_body'] for r in decisions),
        'decision_ref':ref(work/'decisions.json'),'new_material_quality_admitted':False}
