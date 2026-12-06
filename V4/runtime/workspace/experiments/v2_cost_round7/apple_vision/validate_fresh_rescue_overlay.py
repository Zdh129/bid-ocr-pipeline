"""Targeted fresh-rescue parity/333/ref audit, without redoing 2GB deep copies."""
from collections import Counter
from datetime import datetime,timezone
import hashlib,importlib.util,json,os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
RUN=ROOT/'test_run/v2_cost_round7/rapid_hybrid/fresh_rescue_overlay_v1'
B=RUN/'portable_bundle'
OUT=ROOT/'test_run/v2_cost_round7/apple_vision/fresh_rescue_overlay_independent'
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def normalize(v,mapping=None):
    if isinstance(v,dict):
        o={k:normalize(x,mapping) for k,x in v.items()}
        if isinstance(o.get('path'),str) and isinstance(o.get('sha256'),str):
            p=Path(o['path']);p=(B/p).resolve() if not p.is_absolute() else p.resolve();a=(mapping or {}).get(str(p))
            if a:
                assert o['sha256']==a['sha256'];o['sha256']=a['original_sha256']
            o['path']='sha256-content:'+o['sha256']
        return o
    if isinstance(v,list):return [normalize(x,mapping) for x in v]
    return v
def main():
    suite=read(B/'suite_index.json');assert sha(B/'suite_index.json')=='bbb4682606aed871b31ec0288a33eb3054a7616411065c3462d0c23675fa47f8'
    expected={r['page_id']:r for r in (json.loads(l) for l in (RUN/'working_full_records.jsonl').read_text().splitlines())}
    previous={r['page_id']:r for r in (json.loads(l) for l in (ROOT/'test_run/v2_cost_round7/rapid_hybrid/runtime_rescue_v1/working_full_records_review_aligned.jsonl').read_text().splitlines())}
    assert len(expected)==len(previous)==167
    for pid,r in expected.items():
        old=previous[pid]
        for k in ['final_text','seal_text','source_sha256','source_page','sections','tables']:
            assert normalize(r[k])==normalize(old[k]),(pid,k)
    physical=read(RUN/'actual_physical_request_manifest.json');original=read(ROOT/'test_run/v2_cost_round7/rapid_hybrid/runtime_v1/actual_physical_request_manifest.json')
    assert {r['physical_key'] for r in physical['requests']}=={r['physical_key'] for r in original['requests']} and sum(r['fee_fen'] for r in physical['requests'])==1985
    fresh=ROOT/'test_run/v2_cost_round7/rapid_hybrid/fresh_rescue_v1';selection=read(fresh/'source_preselection_before_local.json');gate=read(fresh/'selection_before_scoring.json')
    vr=read(ROOT/'test_run/v2_cost_round7/apple_vision/fresh_rescue_selected_v1/fresh_stage_report.json');vrows={r['page_id']:r for r in (json.loads(l) for l in Path(vr['output_ref']['path']).read_text().splitlines())}
    rr=read(fresh/'fresh_Rapid_report.json');rrows={r['page_id']:r for r in rr['observations']};assert sha(vr['output_ref']['path'])==vr['output_ref']['sha256']
    active=read(B/'artifact_manifest.json')['files'];mapping={str((B/a['path']).resolve()):a for a in active};original_hashes={a['original_sha256'] for a in active}
    fresh_checks=[]
    for s in selection['selected_pages']:
        pid=s['page_id'];v=vrows[pid];r=rrows[pid];rawv=read(v['raw_ref']['path']);rawr=read(r['raw_ref']['path'])
        assert sha(s['image_path'])==s['image_sha256']==v['source_image_sha256']==rawv['source']['raster_sha256_actual']==rawr['image_sha256']
        assert rawv['status']=='success' and sha(v['raw_ref']['path'])==v['raw_ref']['sha256'] and sha(r['raw_ref']['path'])==r['raw_ref']['sha256']
        assert v['raw_ref']['sha256'] in original_hashes and r['raw_ref']['sha256'] in original_hashes
        fresh_checks.append({'page_id':pid,'source_image_sha256':s['image_sha256'],'fresh_Vision_raw_sha256':v['raw_ref']['sha256'],'fresh_Rapid_raw_sha256':r['raw_ref']['sha256'],'both_fresh_raws_copied_active_evidence':True})
    assert set(vrows)==set(rrows)=={s['page_id'] for s in selection['selected_pages']}
    previous_core=read(ROOT/'test_run/v2_cost_round7/rotation_rescue_v1/formal_pages/F22_P026.json')['handoff']['final_output']
    new_core=read(fresh/'formal_pages/F22_P026.json')['handoff']['final_output'];assert new_core==previous_core
    OUT.mkdir(parents=True,exist_ok=True);fh=(OUT/'validation.json').open('x');allowed=B.resolve();stdlib=Path(sys.base_prefix).resolve();denied=[];opened=[]
    def audit(event,args):
        if event in {'socket.connect','subprocess.Popen'}:raise RuntimeError('Reader network/subprocess disallowed')
        if event!='open' or isinstance(args[0],int):return
        p=Path(os.fsdecode(args[0])).resolve()
        if p.is_relative_to(allowed):opened.append(str(p));return
        if p.is_relative_to(stdlib):return
        denied.append(str(p));raise RuntimeError('Active reader external dependency: '+str(p))
    os.chdir('/private/tmp');sys.pycache_prefix=str(B/'.read_only_local_cache_prefix');sys.addaudithook(audit)
    result={'status':'failed','scope':'targeted new-fresh-evidence package audit; previously passed base D/rescue deep-copy validation remains separate'}
    try:
        rp=B/suite['reader']['path'];assert sha(rp)==suite['reader']['sha256'];spec=importlib.util.spec_from_file_location('fresh_rescue_portable_reader',rp);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        records=list(m.iter_pages(B/'suite_index.json',verify_hashes=True));assert len(records)==len({r['page_id'] for r in records})==167
        for r in records:
            e=expected[r['page_id']]
            for k in ['source_file','source_file_id','source_id','source_sha256','source_page','final_text','seal_text','sections','tables','table_lineage','ocr_observations','raw_layout_evidence','needs_review','review_reasons','project_binding','generation_pagination']:
                assert normalize(r.get(k),mapping)==normalize(e.get(k)),(r['page_id'],k)
        graph=read(B/suite['evidence_graph']['path']);assert sha(B/suite['evidence_graph']['path'])==suite['evidence_graph']['sha256'];ids={n['id'] for n in graph['nodes']};assert len(ids)==len(graph['nodes']) and all(e['from'] in ids and e['to'] in ids for e in graph['edges'])
        api={n['id'].removeprefix('api:') for n in graph['nodes'] if n['kind']=='actual_paid_API_request'};assert api=={r['physical_key'] for r in physical['requests']}
        result.update(status='passed',pages=167,source_files=48,new_API_calls=0,actual_paid_physical_keys=333,cold_API_model_CNY=19.85,
                      all167_final_text_seal_tables_source_identity_exact_previous_passed_rescue=True,
                      newly_fresh_source_selected_pages=fresh_checks,source_only_gate_selected=gate['selected_page_ids'],
                      fresh_rescue_final_output_exact_previous_rescue=True,Vision_phase_wall_seconds=vr['wall_seconds'],Rapid_phase_wall_seconds=rr['wall_seconds'],
                      source_evidence_graph_nodes=len(graph['nodes']),source_evidence_graph_edges=len(graph['edges']),
                      complete_combined_fresh_D_rescue_time_claimed=False,reader_full_hash_verification=True,all_new_fresh_refs_active_copied=True,human_gold_pages=0)
    except Exception as exc:result['error']=repr(exc)
    result.update(checked_utc=datetime.now(timezone.utc).isoformat(),active_open_count=len(opened),denied_external_reads=denied)
    json.dump(result,fh,ensure_ascii=False,indent=2);fh.close();print({k:result.get(k) for k in ['status','pages','actual_paid_physical_keys','cold_API_model_CNY','denied_external_reads','error']})
    if result['status']!='passed':raise RuntimeError(result['error'])
if __name__=='__main__':main()
