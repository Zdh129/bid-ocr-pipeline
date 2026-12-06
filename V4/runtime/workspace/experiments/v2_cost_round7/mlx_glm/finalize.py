"""Summarize complete actual inference; no references or scores read here."""
import hashlib,json,statistics,time
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    b=ROOT/'test_run/v2_cost_round7/mlx_glm';o=b/'full_v3';s=read(o/'summary.json');integrity=read(o/'independent_integrity_report.json')
    assert s['pages']==167 and integrity['status']=='passed'
    rows=[json.loads(l) for l in (o/'candidate_observation_contract_v1.jsonl').read_text().splitlines()];assert len(rows)==167
    raw=[read(o/'raw'/f'{r["page_id"]}.json') for r in rows];times=sorted(r['local_latency_ms']/1000 for r in rows)
    sharing=ROOT/'test_run/v2_cost_round7/apple_vision/fresh_flash_support_v1/completion_stop_and_frozen_observation_comparison.json'
    report={'status':'complete_actual167_local_inference','completed_at':time.time(),'scope':{'pages':167,'source_files':48,'order':'frozen source_input_manifest array','all_pages_reported_including_error_empty_length':True},
            'model_and_static_protocol':read(b/'static_and_smoke_report.json'),'actual_full_run':s,
            'actual_runtime':read(o/'loaded_runtime.json'),'integrity_report_ref':{'path':str(o/'independent_integrity_report.json'),'sha256':sha(o/'independent_integrity_report.json')},
            'standard_observation_contract':read(o/'observation_contract_check.json'),
            'latency_seconds':{'sum_pages':sum(times),'median':statistics.median(times),'p95_nearest_rank':times[158],'min':times[0],'max':times[-1],'whole_stage':s['whole_stage_wall_seconds']},
            'resources':{'hardware':read(b/'hardware_readonly.json'),'maximum_MLX_page_peak_allocated_bytes':max(r['MLX_peak_allocated_bytes'] for r in raw),'process_RSS_peak_bytes':s['process_max_RSS_bytes'],
                         'MLX_and_RSS_different_scopes_not_machine_total':True,'simultaneous_MLX_inference_processes':1},
            'actual_finish_reasons':dict(Counter(r['finish_reason'] for r in raw)),
            'cost':{'new_vendor_API_CNY':0,'source_uploads':0,'local_compute_electricity_hardware_and_labor_CNY':None,'not_total_system_cost':True},
            'quality':{'scores_reported_elsewhere':'independent frozen official acceptance only after full completion','human_gold_pages':0,'full167_true_accuracy':None,
                       'flat_generated_text_body_table_scope_mismatch':True,'seals_tables_fields_geometry_not_established':True,'successful_stop_not_full_recall':True},
            'latency_limits':['New full process follows functional smoke, so OS file caches were not flushed.','A fresh Vision/Rapid stage overlapped a bounded interval; this is observed shared-hardware time, not isolated hardware throughput.','No complete production D/GLM replacement cold latency is established.'],
            'overlapping_Vision_stage':read(sharing) if sharing.exists() else None,
            'implementation_failures_retained':[{'path':str(b/'smoke_live.log'),'kind':'dotted package import shadowed by public generate function; fixed with importlib'},
                                                 {'path':str(b/'smoke_live_v2.log'),'kind':'actual SDK tensor JSON serialization; fixed using tolist without OCR parameter changes'}],
            'production_changed':False,'paid_API_calls':0,'external_network_attempts_during_inference':s['blocked_network_attempts']}
    # The initial static report was a live-stage report; the final status is here.
    with (b/'final_report.json').open('x',encoding='utf8') as f:json.dump(report,f,ensure_ascii=False,indent=2)
    print(json.dumps({'status':report['status'],'pages':167,'success':s['success'],'empty_text_pages':s['empty_text_pages'],'length_limited_pages':s['length_limited_pages'],'whole_stage_wall_seconds':s['whole_stage_wall_seconds'],'API_CNY':0},ensure_ascii=False))
if __name__=='__main__':main()
