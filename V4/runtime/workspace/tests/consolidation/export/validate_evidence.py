"""Validate finalized evidence API/schema/graph/conflict/edit behavior locally."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from ocr_suite.evidence import api

ROOT = Path(__file__).resolve().parents[3]


def validate(directory):
    out=Path(directory);store=out/'store_v2';protocol=api.load(out/'tasks_protocol_frozen.json')
    checks=[]
    def ok(name,condition=True):
        if not condition:raise AssertionError(name)
        checks.append({'name':name,'passed':True})
    def rejects(name,fn):
        try:fn()
        except ValueError:ok(name)
        else:raise AssertionError(name)
    query=api.query_tasks(store,protocol['tasks']);schema=Path(api.__file__).parent
    Draft202012Validator(api.load(schema/'query_result.schema.json')).validate(query)
    validator=Draft202012Validator(api.load(schema/'evidence_node.schema.json'))
    db=api._db(store);count=0;kinds={}
    for row in db.execute('SELECT payload FROM nodes'):
        node=json.loads(row[0]);validator.validate(node);count+=1;kinds[node['kind']]=kinds.get(node['kind'],0)+1
    db.close();ok('all_real_nodes_and_tasks_schema_valid')
    task=protocol['tasks'][0];ids=query['tasks'][0]['evidence_ids']
    nodes=api.read_evidence(store,task['project_key'],ids)
    ok('source_citations_resolve_original_frames_and_probabilities',all(n['source_sha256']==task['source_sha256'] for n in nodes))
    rejects('unbound_citation_read_rejected',lambda:api.read_evidence(store,'never_bound',ids))
    rejects('cross_project_citation_read_rejected',lambda:api.read_evidence(store,'fixture_old_test_only',ids))
    rejects('unknown_citation_rejected',lambda:api.read_evidence(store,task['project_key'],['invalid']))
    graph=api.page_graph(store,protocol['tasks'][1]);relations={e['relation'] for e in graph['edges']}
    ok('actual_parameter_graph_has_grid_and_observed_order_relations',{'source_table_has_cell','next_source_cell_in_row','next_API_observed_word'}<=relations)
    ok('final_seals_images_and_original_B_blocks_preserved',kinds['final_seal']==kinds['canonical_page_image']==155 and kinds['raw_B_block']>0)
    # Only the proposed presentation changes; source/query facts do not.
    node_id=ids[0];before=nodes[0]['text'];text_sha=lambda x:hashlib.sha256(x.encode()).hexdigest()
    op=api.apply_operation(store,node_id,before+' ','journal integrity test',text_sha(before))
    db=api._db(store);db.execute('UPDATE operations SET before_text=? WHERE op_id=?',('tampered',op['op_id']));db.commit();db.close()
    rejects('corrupt_operation_journal_rejected',lambda:api.rollback_operation(store,op['op_id']))
    db=api._db(store);db.execute('UPDATE operations SET before_text=? WHERE op_id=?',(before,op['op_id']));db.commit();db.close()
    ok('journal_restores_original_text',api.rollback_operation(store,op['op_id'])['restored_text']==before)
    unique={k:copy.deepcopy(v) for k,v in task.items() if k not in ['source_sha256','source_page_number']}
    unique.update(task_id='ambiguous_date_negative_probe',entity_id='certificate_fixture_entity',label_pattern='生效日期|有效期至',
                  scopes=[{'source_sha256':task['source_sha256'],'source_page_number':task['source_page_number']}])
    conflict=api.query_unique_field(store,unique)
    ok('incompatible_real_date_candidates_return_conflict',conflict['status']=='conflict' and conflict['distinct_candidate_values']>=2)
    mixed=copy.deepcopy(unique);mixed['scopes'][0]['semantic_role']='tender_recommended_brand'
    rejects('mixed_semantic_roles_rejected',lambda:api.query_unique_field(store,mixed))
    mixed=copy.deepcopy(unique);mixed['scopes'][0]['entity_id']='another-device'
    rejects('mixed_entities_rejected',lambda:api.query_unique_field(store,mixed))
    audit=api.audit_generated_values(store,{'tasks':[conflict]},[{'task_id':conflict['task_id'],'value':'invented'}])
    ok('conflict_is_not_silently_filled',not audit['valid'] and any(f['code']=='unresolved_value_written' for f in audit['findings']))
    unique['label_pattern']=task['label_pattern'];unique['task_id']='unique_validity_positive_probe';scoped=api.query_unique_field(store,unique)
    cand=scoped['candidates'][0];generated={'task_id':scoped['task_id'],'project_key':scoped['project_key'],
       'source_sha256':cand['source_sha256'],'source_page_number':cand['source_page_number'],'value':scoped['value'],'evidence_ids':cand['evidence_ids']}
    ok('one_complete_source_citation_can_support_consistent_scoped_value',api.audit_generated_values(store,{'tasks':[scoped]},[generated])['valid'])
    original=copy.deepcopy(query['tasks'][0]);fake=copy.deepcopy(original);fake['value']='invented expected answer'
    supplied={k:copy.deepcopy(fake[k]) for k in ['task_id','project_key','source_sha256','source_page_number','value','evidence_ids']}
    audit=api.audit_generated_values(store,{'tasks':[fake]},[supplied])
    ok('generated_audit_requeries_source_not_mutated_expected_text',not audit['valid'] and any(f['code']=='query_result_differs_from_current_source_evidence' for f in audit['findings']))
    # Extra complete/display views are real R2 stage outputs. Providers differ
    # explicitly: text is recovered P2-A; document geometry is standard B.
    local_index=ROOT/'test_run/v2_round2/new_material_handoff/integrated_index.json'
    cpath=ROOT/'test_run/v2_round2/new_materials/integration_combined/intermediate/F107/baseline_c.json'
    predpath=ROOT/'test_run/v2_round2/new_materials/integration_combined/prediction.json'
    c=api.load(cpath);display=api.load(predpath)['pages']['F107_P001']['text'];complete='\n'.join(x['text'] for x in c['1']['sections'])
    extra={'source_sha256':task['source_sha256'],'complete_text':complete,'display_text':display,
       'layout_text_provenance':{'provider':'B_standard_document_parser','role':'raw_layout_document_text'},
       'layout_geometry_provenance':{'provider':'B_standard_document_parser','role':'raw_layout_document_geometry'},
       'complete_text_provenance':{'provider':'R2_baseline_C_P2_A_recovery','source_file':str(cpath),'sha256':api.file_sha(cpath)},
       'display_text_provenance':{'provider':'R2_final_postprocessing','source_file':str(predpath),'sha256':api.file_sha(predpath)},
       'operations':[{'before_text':complete,'after_text':display,'status':'recorded_existing_R2_change_not_reexecuted',
                      'before_source':{'path':str(cpath),'sha256':api.file_sha(cpath)},'after_source':{'path':str(predpath),'sha256':api.file_sha(predpath)}}]}
    extra_store=out/'actual_source_extra_views_store';extra_report=api.build_evidence_store([local_index],extra_store,source_sha256s=[task['source_sha256']],extras_by_page={'F107_P001':extra})
    db=api._db(extra_store);extra_nodes=[json.loads(r[0]) for r in db.execute("SELECT payload FROM nodes WHERE kind IN ('quality_complete_text','quality_display_text','imported_operation','source_table_cell','raw_B_block')")];db.close()
    ok('separate_real_complete_and_display_views_preserved',any(n['kind']=='quality_complete_text' and n['text']==complete for n in extra_nodes) and any(n['kind']=='quality_display_text' and n['text']==display for n in extra_nodes))
    ok('imported_operations_are_recorded_not_executed',any(n['kind']=='imported_operation' and n['execution_status']=='recorded_only_not_reexecuted' for n in extra_nodes))
    ok('complete_text_source_and_layout_geometry_do_not_conflate',all(n['layout_geometry_provenance']['provider']=='B_standard_document_parser' for n in extra_nodes) and all(n['text_provenance']['provider']=='R2_baseline_C_P2_A_recovery' for n in extra_nodes if n['kind']=='quality_complete_text'))
    report=api.load(out/'experiment_report.json');report['checks'].extend(checks);report['tests']+=len(checks);report['implementation_sha256']=api.file_sha(api.__file__);report['schema_node_kind_counts']=kinds
    (out/'experiment_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    detail={'status':'passed','checks':checks,'nodes_schema_checked':count,'explicit_conflict':conflict,'extra_views_build':extra_report,'new_API_calls':0}
    (out/'schema_graph_conflict_validation.json').write_text(json.dumps(detail,ensure_ascii=False,indent=2))
    print(json.dumps({'status':'passed','tests':report['tests'],'nodes':count,'api_sha256':report['implementation_sha256'],'store':str(store.resolve())},ensure_ascii=False))
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run-dir',default=str(ROOT/'test_run/consolidation_20261125/export/evidence_run'));args=p.parse_args();validate(args.run_dir)
