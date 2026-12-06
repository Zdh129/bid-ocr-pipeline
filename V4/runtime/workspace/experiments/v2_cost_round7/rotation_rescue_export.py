"""Formal, isolated handoff for the already frozen fragmentation rescue.

Retain all paid pipeline observations, unchanged seals and exact source identity.
New body text/geometry is linked to actual paid B children and calibrated frame.
"""
from __future__ import annotations
import copy
import json
from pathlib import Path
from jsonschema import Draft202012Validator
from ocr_suite.export import base as H
from .rotation_rescue import ROOT,RUNTIME,OUT,read,sha,write


def ref(path):return {'path':str(Path(path).resolve()),'sha256':sha(path)}


def main():
    plan=read(OUT/'selection_before_scoring.json');selected=set(plan['selected_page_ids'])
    rows=[json.loads(s)for s in (OUT/'candidate_prototype.jsonl').read_text().splitlines()]
    schema=read(H.SCHEMA_DIR/'recognition_handoff.schema.json')
    schema['properties']['handoff']['properties']['table_lineage']=read(ROOT/'ocr_suite/export/table_lineage.schema.json')
    validators=[Draft202012Validator(schema),Draft202012Validator(read(H.SCHEMA_DIR/'intermediate.schema.json'))]
    prediction={'route':'runtime_D_plus_frozen_rotation_fragmentation_rescue',
                'pages':{r['page_id']:{'text':r['text'],'sections':r['sections'],'seal':r['seal']}
                         for r in rows if r['page_id']in selected}}
    prediction_path=OUT/'formal_prediction.json'
    if prediction_path.exists():
        if read(prediction_path)!=prediction:raise ValueError('Prepared rescue prediction changed')
    else:write(prediction_path,prediction)
    audits=[]
    for row in rows:
        pid=row['page_id']
        if pid not in selected:continue
        core_path=RUNTIME/f'fallback_bundle/{row["cohort"]}/handoff/pages/{pid}.json'
        core=read(core_path);h=core['handoff'];original=copy.deepcopy(h)
        source_ref=next(r for r in row['source_refs']if Path(r.get('path','')).name==pid+'.json' and 'raw_B_control_v2/evidence' in r.get('path',''))
        evidence=read(source_ref['path']);regions={r['owner_id']:r for r in evidence['projection']['blocks']}
        frame=evidence['projection']['geometry_transform_proofs']['target_frame'];page=core['pages'][0]
        scale_x=page['width']/frame['width'];scale_y=page['height']/frame['height']
        sections=[]
        for index,section in enumerate(row['sections'],1):
            owner=section['actual_raw_B_owner_id'];region=regions[owner]
            bbox=region['bbox_original_px']
            if not bbox:raise ValueError('Selected final body has an unproven source region')
            sections.append({'id':f'{pid}:rescue_section:{index:03d}','section':section['section'],
                # The existing shared contract reserves fused bbox for null.
                # Keep real source geometry in its explicit metadata extension,
                # without silently changing that consumer-facing schema.
                'text':section['text'],'bbox':None,
                'confidence':None,'geometry_alignment_status':'not_available_in_fused_output',
                'table_structure_ref':None,'source_section_metadata':{
                    'actual_raw_B_owner_id':owner,'raw_B_observation':evidence['raw_ref'],
                    'source_pixel_bbox':bbox,'source_pixel_polygon':region.get('polygon_original_px'),
                    'source_bbox_pt':[bbox[0]*scale_x,bbox[1]*scale_y,bbox[2]*scale_x,bbox[3]*scale_y],
                    'source_geometry_status':'actual_paid_B_raw_child_calibrated_to_source_page',
                    'source_geometry_frame':frame,'final_bbox_unit':'pt',
                    'source_pixel_to_PDF_point_scale':[scale_x,scale_y],
                    'point_scale_basis':'actual PDF page extents / exact canonical raster pixel dimensions; raster rounding retained',
                    'recognition_confidence_exposed':False,
                    'geometry_transform_proof':evidence['projection']['geometry_transform_proofs']}})
        if row['tables']or h['final_output']['tables']:raise ValueError('This rescue does not rewrite tables')
        h['final_output'].update(text=row['text'],text_sha256=H.text_sha256(row['text']),sections=sections,
                                 confidence=None,human_review_status='unreviewed')
        h['producer']['route']='paid_pipeline_D_plus_raw_B_rotation_fragmentation_rescue_v1'
        h['producer']['prediction_file']=ref(prediction_path)
        h['structured_stage_evidence'].append({'source_stage':'source_B_children_fragmentation_rescue_with_calibrated_geometry',
                                               'document_file':ref(source_ref['path'])})
        h['structured_stage_evidence'].append({'source_stage':'frozen_reference_free_rotation_fragmentation_gate',
                                               'document_file':ref(OUT/'selection_before_scoring.json')})
        h['needs_review']=True
        h['review_reasons'].append('Source-derived rotated paragraph rescue; no human transcription verification.')
        h['limitations'].append('Body was recovered from actual paid raw B image-contained OCR after a frozen generic fragmentation gate. All earlier API fees and observations remain. Directed development evidence, not a new blind test.')
        for key in ('source','source_page','canonical_image','project_binding','source_binding_policy',
                    'generation_pagination','downstream_rules','ocr_observations','supplemental_evidence','table_lineage'):
            if h[key]!=original[key]:raise ValueError('Required source/paid evidence invariant changed:'+key)
        if h['final_output']['seal_text']!=original['final_output']['seal_text']:raise ValueError('Seal changed')
        for validator in validators:validator.validate(core)
        dest=OUT/'formal_pages'/f'{pid}.json';write(dest,core)
        row['handoff_page_ref']=ref(dest);row['sections']=sections
        row['source_refs'].append(ref(dest));row['route']='D_plus_formal_paid_raw_B_fragmentation_rescue'
        row['warnings']=[w for w in row['warnings']if 'formal export pending'not in w]
        audits.append({'page_id':pid,'core_ref':ref(dest),'new_sections':len(sections),
                       'exact_source_and_paid_evidence_invariants_passed':True,'formal_schemas_passed':True,
                       'seal_unchanged':True,'no_table_rewrite':True,'human_reviewed':False})
    target=OUT/'candidate_formal.jsonl'
    with target.open('x')as f:
        for row in rows:f.write(json.dumps(row,ensure_ascii=False)+'\n')
    write(OUT/'formal_export_audit.json',{'pages':len(rows),'changed_pages':audits,
        'candidate_ref':ref(target),'API_dependencies_removed':0,'cold_API_model_CNY':'19.85',
        'production_changed':False,'new_API_calls':0})
    print(json.dumps({'candidate':str(target),'formal_changed_pages':len(audits),'all_pages':len(rows)}))


if __name__=='__main__':main()
