"""Reproducible local evidence/asset/generation audit experiment, no API calls."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import sqlite3
import time

from ocr_suite.evidence import api

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "test_run/consolidation_20261125/export/evidence_run"


def write(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    source_protocol = ROOT / "test_run/v2_round3/evidence/tasks_protocol_frozen.json"
    (OUT / "tasks_protocol_frozen.json").write_bytes(source_protocol.read_bytes())
    protocol = api.load(OUT / "tasks_protocol_frozen.json")
    assert all(api.file_sha(r["path"]) == r["sha256"] for r in protocol["input_indexes"])
    indexes = [r["path"] for r in protocol["input_indexes"]]
    store = OUT / "store_v2"
    if (store / "evidence.sqlite").exists():
        raise ValueError("Experiment artifacts exist; do not overwrite a frozen run")
    checks = []
    def check(name, condition):
        if not condition:
            raise AssertionError(name)
        checks.append({"name": name, "passed": True})
    def raises(name, fn):
        try:
            fn()
        except ValueError:
            checks.append({"name": name, "passed": True})
        else:
            raise AssertionError(name)
    cold = api.build_evidence_store(indexes, store)
    check("full155_pages36_sources_indexed", cold["pages"] == 155 and cold["assets_built"] == 36)
    warm = api.build_evidence_store(indexes, store)
    check("identical_hot_import_reuses_all_assets_without_node_duplication", warm["assets_reused"] == 36 and warm["assets_built"] == warm["nodes_inserted"] == 0 and warm["total_nodes"] == cold["total_nodes"])
    write("cold_build.json", cold)
    write("warm_build.json", warm)
    new_manifest = api.load(ROOT / "test_run/v2_round2/new_materials/page_manifest.json")
    js_hashes = {r["source_sha256"] for r in new_manifest}
    api.bind_project(store, "fixture_JS_test_only", js_hashes, "frozen fixture exact hashes, not business approval", test_only=True)
    old_hashes = set()
    db = api._db(store)
    try:
        old_hashes = {row[0] for row in db.execute("SELECT DISTINCT source_sha FROM assets")} - js_hashes
    finally:
        db.close()
    api.bind_project(store, "fixture_old_test_only", old_hashes, "different frozen source corpus fixture", test_only=True)
    tasks = protocol["tasks"]
    started = time.perf_counter()
    result = api.query_tasks(store, tasks)
    query_seconds = time.perf_counter() - started
    write("query_results.json", result)
    positives = [r for r in result["tasks"] if r["status"] == "observed_candidate"]
    check("four_real_source_tasks_return_candidates", len(positives) == 4)
    check("missing_field_is_explicit_gap", result["tasks"][-1]["status"] == "gap")
    check("candidates_keep_unreviewed_status", all(r["human_review_status"] == "unreviewed" and not r["independent_model_or_human_confirmation"] for r in positives))
    wrong = copy.deepcopy(tasks[0]);wrong["project_key"] = "fixture_old_test_only"
    check("cross_project_source_rejected", api.query_tasks(store, [wrong])["tasks"][0]["gap_reason"] == "project_source_mismatch")
    wrong["project_key"] = "never_bound"
    check("unbound_project_rejected", api.query_tasks(store, [wrong])["tasks"][0]["gap_reason"] == "project_unbound")
    wrong = copy.deepcopy(tasks[1]);wrong["source_page_number"] = 999
    check("wrong_original_source_page_rejected", api.query_tasks(store, [wrong])["tasks"][0]["status"] == "gap")
    raises("silent_project_rebinding_rejected", lambda: api.bind_project(store,"fixture_JS_test_only",old_hashes,"changed"))
    attachments = [api.attachment_reference(store,t) for t in tasks[:4]]
    check("original_page2_is_not_internal_page1", attachments[1]["original_page_number"] == 2 and attachments[1]["execution_page_number"] == 1)
    check("attachments_do_not_invent_final_bid_pages", all(a["final_bid_page_number"] is None for a in attachments))
    write("attachment_references.json", attachments)
    generated = [{k: copy.deepcopy(t[k]) for k in ("task_id", "project_key", "source_sha256", "source_page_number", "value", "evidence_ids")} for t in positives]
    resolved = {"tasks": positives}
    check("actual_value_and_evidence_consumer_fixture_passes", api.audit_generated_values(store,resolved,generated)["valid"])
    findings = {}
    for name, field, replacement, expected_code in [
        ("wrong_value", "value", "unsupported_changed_value", "wrong_value"),
        ("wrong_project", "project_key", "fixture_old_test_only", "wrong_project"),
        ("wrong_source", "source_sha256", "0"*64, "wrong_source"),
        ("wrong_original_page", "source_page_number", 999, "wrong_source_page"),
        ("unknown_evidence", "evidence_ids", ["does_not_exist"], "unknown_evidence")]:
        bad=copy.deepcopy(generated);bad[0][field]=replacement
        audit=api.audit_generated_values(store,resolved,bad);findings[name]=audit
        check("generated_"+name+"_caught", expected_code in {f["code"] for f in audit["findings"]})
    bad=copy.deepcopy(generated);bad[1]["evidence_ids"]=bad[1]["evidence_ids"][:1]
    a=api.audit_generated_values(store,resolved,bad);findings["partial_cell_citation"]=a
    check("partial_table_cell_citation_is_not_full_row_evidence", "incomplete_value_evidence" in {f["code"] for f in a["findings"]})
    db=api._db(store)
    try:
        other=db.execute("SELECT node_id FROM nodes WHERE source_sha=? AND original_page=? AND kind='source_table_cell' AND node_id NOT IN (?,?,?,?) LIMIT 1", (generated[1]["source_sha256"],generated[1]["source_page_number"],*generated[1]["evidence_ids"])).fetchone()[0]
    finally:db.close()
    bad=copy.deepcopy(generated);bad[1]["evidence_ids"]=[other]
    a=api.audit_generated_values(store,resolved,bad);findings["wrong_real_cell"]=a
    check("wrong_real_cell_same_page_caught", "evidence_not_bound_to_task" in {f["code"] for f in a["findings"]})
    check("missing_generated_required_value_caught", not api.audit_generated_values(store,resolved,generated[1:])["valid"])
    a=api.audit_generated_values(store,result,generated)
    check("required_source_gap_prevents_complete_book_acceptance", "required_evidence_gap" in {f["code"] for f in a["findings"]})
    bad=copy.deepcopy(generated)+[{"task_id":tasks[-1]["task_id"],"value":"invented"}]
    a=api.audit_generated_values(store,result,bad);findings["gap_filled_without_source"]=a
    check("invented_gap_value_caught", "unresolved_value_written" in {f["code"] for f in a["findings"]})
    write("generated_fixture.json",generated)
    write("generated_negative_audits.json",findings)
    node_id=positives[0]["evidence_ids"][0]
    db=api._db(store)
    try:before=db.execute("SELECT text FROM nodes WHERE node_id=?",(node_id,)).fetchone()[0]
    finally:db.close()
    text_sha=lambda t: __import__('hashlib').sha256(t.encode()).hexdigest()
    first=api.apply_operation(store,node_id,before+"  ","test-only presentation whitespace",text_sha(before))
    second=api.apply_operation(store,node_id,"【测试展示折叠】","test-only display fold, not source deletion",text_sha(before+"  "))
    check("display_fold_cannot_remove_source_field_from_queries", api.query_tasks(store,tasks[:1])["tasks"][0]["value"] == positives[0]["value"])
    raises("non_head_rollback_rejected",lambda:api.rollback_operation(store,first["op_id"]))
    api.rollback_operation(store,second["op_id"]);undo=api.rollback_operation(store,first["op_id"])
    check("stack_rollback_exactly_restores_text",undo["restored_text"]==before)
    raises("edit_wrong_precondition_rejected",lambda:api.apply_operation(store,node_id,"bad","test","0"*64))
    db=api._db(store)
    try:check("source_text_never_overwritten",db.execute("SELECT text FROM nodes WHERE node_id=?",(node_id,)).fetchone()[0]==before)
    finally:db.close()
    write("reversible_operations.json",{"proposals":[first,second],"rollback":undo,"query_uses_immutable_source":True})
    # Real incremental import test uses two different source documents. It
    # measures indexing misses only, never fabricated new OCR savings.
    small=OUT/'incremental_store_v2'
    qms=tasks[0]['source_sha256'];other_sha=next(r['source_sha256'] for r in new_manifest if r['source_selection_id']=='E10')
    one=api.build_evidence_store(indexes,small,source_sha256s=[qms]);two=api.build_evidence_store(indexes,small,source_sha256s=[other_sha])
    check("new_source_SHA_builds_new_asset_instead_of_hitting_old",one['assets_built']==two['assets_built']==1 and two['assets_reused']==0 and two['total_asset_versions']==2)
    changed=api.build_evidence_store(indexes,small,source_sha256s=[qms],processing_profile={"recognition_version":"R2_integrated_fixed_V2","processing_version":api.VERSION,"configuration":"explicit_changed_test_profile"})
    check("changed_config_creates_new_asset_version",changed['assets_built']==1 and changed['assets_reused']==0 and changed['total_asset_versions']==3)
    api.bind_project(small,"fixture_JS_test_only",[qms,other_sha],"test-only exact source hashes")
    check("multiple_versions_require_explicit_selection",api.query_tasks(small,tasks[:1])['tasks'][0]['gap_reason']=='multiple_asset_versions_require_selection')
    db=api._db(small)
    try:
        key=db.execute('SELECT asset_key FROM assets WHERE source_sha=? ORDER BY profile_sha LIMIT 1',(qms,)).fetchone()[0]
    finally:db.close()
    versioned=copy.deepcopy(tasks[0]);versioned['asset_key']=key
    check("explicit_asset_version_is_queryable",api.query_tasks(small,[versioned])['tasks'][0]['status']=='observed_candidate')
    db=api._db(small)
    try:
        row=db.execute('SELECT node_id,payload FROM nodes LIMIT 1').fetchone();broken=json.loads(row['payload']);broken['text']='corrupted cache text';db.execute('UPDATE nodes SET payload=? WHERE node_id=?',(api.canonical(broken),row['node_id']));db.commit()
    finally:db.close()
    raises("tampered_cache_payload_rejected",lambda:api.build_evidence_store(indexes,small,source_sha256s=[qms]))
    write('incremental_cache_checks.json',{'first_source':one,'different_source':two,'different_configuration':changed,'tampered_cache_was_separate_test_store':True})
    # Preserve billing scope: union the exact full-flow request keys underlying
    # these indexed handoffs. Warm retrieval is not first-run OCR reduction.
    schedules=[api.load(ROOT/p) for p in ['test_run/v2_round2/integration_combined/request_schedule.json','test_run/v2_round2/new_materials/integration_combined/request_schedule.json']]
    keys=set(k for s in schedules for k in s['request_key_sha256s'])
    ledger=api.load(ROOT/'test_run/collection/ledger.json')['requests']
    check('all_full_basis_keys_are_real_successful_receipts',all(ledger[k]['status']=='success' for k in keys))
    cost={'full_text_input_basis':{'pages':155,'unique_selected_request_keys':len(keys),'list_price_cny':sum(ledger[k]['cost_fen'] for k in keys)/100,'scope':'Counterfactual full cold production of indexed evidence at frozen prices; no quota/package offsets; all existing receipts already collected'},
          'this_experiment_new_API_calls':0,'this_experiment_new_API_list_price_cny':0,
          'cold_indexing':cold,'hot_indexing':warm,'query_seconds':query_seconds,
          'full_text_vs_field_task_comparison':'No first-run on-demand savings claim. Retrieval is measured only after full155-page basis exists.',
          'CPU_energy_hardware_maintenance_and_human_cost_cny':None,'invoice_queried':False}
    write('cost_scope.json',cost)
    report={'status':'passed','tests':len(checks),'checks':checks,'store':str(store.resolve()),
            'pages':155,'source_files':36,'nodes':cold['total_nodes'],'edges':cold['total_edges'],
            'real_tasks_with_observed_candidates':4,'explicit_gap_tasks':1,
            'cold_assets_built':36,'hot_assets_reused':36,'hot_nodes_rebuilt':0,
            'source_fields_retrieved_despite_R2_display_omission':['QMS_valid_until'],
            'human_gold':False,'new_API_calls':0,'generation_fixture_only':True,'V8_whole_book_accepted':False,
            'implementation_sha256':api.file_sha(Path(api.__file__)),'task_protocol_sha256':api.file_sha(OUT/'tasks_protocol_frozen.json')}
    write('experiment_report.json',report)
    print(json.dumps({k:v for k,v in report.items() if k!='checks'},ensure_ascii=False))


if __name__=='__main__':run()
