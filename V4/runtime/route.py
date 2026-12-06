"""Complete parameterized source ingestion, budgeted OCR, frozen V2 rules and R7 D gating."""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
from decimal import Decimal
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from runtime.support import ROOT, WORKSPACE, configure, load, write, sha, ref, verify_sources, job, partition_doc_requests, materialize_receipts, runtime_config


def prepare(input_path,out,soffice=None):
    from cloud.materials import ingest
    out=Path(out).expanduser().resolve()
    if out.exists():raise ValueError('Use a fresh run directory; existing runs are immutable')
    out.mkdir(parents=True)
    try:
        manifest=ingest(input_path,out/'materials',dpi=200,soffice=soffice)
        config={'manifest':str(manifest),'cache_dir':str(out/'work/cache'),'work':str(out/'work'),
            'contract':str(out/'work/pipeline_contract.json'),'base_plan':str(out/'work/base_plan.json'),
            'state_dir':str(out/'collection'),'runtime_config':None,'d_result':str(out/'work/D_result.json'),
            'fallback_contract':str(out/'work/fallback_contract.json'),
            'supplemental_dir':str(out/'work/supplemental'),
            'supplemental_api_plan':str(out/'work/supplemental/api/request_plan.json'),
            'u_plan':str(out/'work/U_requests.json'),'fallback_predictions':str(out/'work/fallback_predictions.json')}
        path=out/'run_config.json';write(path,config)
        job('prepare',path)
        original=load(out/'work/request_plan.json')
        original['requests']=partition_doc_requests(original['requests'],out/'work')
        write(config['base_plan'],original)
        write(out/'prepared.json',{'release_version':'V4','source_manifest':ref(manifest),'base_plan':ref(config['base_plan']),
            'vendored_source_files_verified':verify_sources(),'API_calls':0,'credentials_read':False,
            'only_source_transforms_and_request_planning':True})
        return path
    except Exception as exc:
        write(out/'failure.json',{'stage':'prepare','error_type':type(exc).__name__,'paid_requests_submitted':False})
        raise


def run(args):
    runtime=runtime_config(Path(args.runtime_config).resolve())
    for name in ['vision_executable','vision_configuration']:
        if not Path(runtime[name]).is_file():raise ValueError('Bootstrap local runtime first: '+name)
    verify_sources()
    path=prepare(args.input,args.out,args.soffice)
    out=path.parent;config=load(path);runtime_path=out/'runtime_paths_for_run.json';write(runtime_path,runtime)
    config['runtime_config']=str(runtime_path);write(path,config)
    from cloud.live_transport import collect_plan
    def collect(plan):
        if args.transport_fixture:
            from cloud.mock_transport import collect_plan_fixture
            value=collect_plan_fixture(plan,config['state_dir'],args.max_cost_cny,args.transport_fixture)
        else:
            value=collect_plan(plan,config['state_dir'],args.max_cost_cny,args.allow_source_upload)
        materialize_receipts(plan,config['state_dir'])
        return value
    try:
        base=load(config['base_plan'])
        bplan=out/'work/B_only_plan.json';write(bplan,{'requests':[r for r in base['requests'] if r['endpoint']=='docparser_standard']})
        collect(bplan)
        job('docs',path)
        job('d_gate',path)
        decision=load(config['d_result']);accepted=decision['accepted_pages']
        rejected={r['file_id'] for r in decision['source_decisions'] if r['fallback']}
        contract=load(config['contract']);contract['segments']=[sg for sg in contract['segments'] if sg['tag'] in rejected]
        write(config['fallback_contract'],contract)
        predictions=dict(accepted)
        if rejected:
            targets=out/'work/fallback_A_plan.json'
            write(targets,{'requests':[r for r in base['requests'] if r['kind']=='scheme_a_main' and r['file_id'] in rejected]})
            collect(targets)
            job('supplemental',path)
            collect(config['supplemental_api_plan'])
            job('ingest_supplemental',path)
            job('u_gate',path)
            collect(config['u_plan'])
            job('core',path)
            predictions.update(load(config['fallback_predictions'])['pages'])
        write(out/'work/predictions_before_rotation.json',{'pages':predictions})
        from runtime.rotation import apply_rotation
        predictions,rotation=apply_rotation(config,predictions)
        ledger=load(Path(config['state_dir'])/'ledger.json')
        records=list(ledger['requests'].values())
        cost={'schema':'actual_run_API_cost:1.0','simulated_transport':bool(args.transport_fixture),
            'successful_physical_requests':sum(r['status']=='success' for r in records),
            'committed_CNY':str(Decimal(sum(r.get('committed_fen',0) for r in records))/100),
            'reserved_CNY':str(Decimal(sum(r.get('reserved_fen',0) for r in records))/100),
            'cap_CNY':str(Decimal(ledger['cap_fen'])/100),'invoice_verified':False,'local_compute_CNY':None,
            'human_review_CNY':None,'historical333_or19_85_claimed_for_this_run':False}
        write(out/'cost_report.json',cost)
        manifest=load(config['manifest'])
        if set(predictions)!={p['page_id'] for p in manifest}:raise ValueError('Source-page coverage differs')
        report={'schema':'new-material-D-first-V2-rulechain:1.0','release_version':'V4','created_UTC':datetime.now(timezone.utc).isoformat(),
            'status':'completed_execution_not_independent_quality_acceptance','pages':len(predictions),
            'D_accepted_sources':len(decision['source_decisions'])-len(rejected),'fallback_sources':len(rejected),
            'source_manifest':ref(config['manifest']),'D_decisions':ref(config['d_result']),
            'rotation_rescue':rotation,'quality_admitted':False,'human_gold_pages':0,
            'fallback_mode':'unmodified_V2_rules_conservative_single_request_adapter',
            'exact_historical_1_2_pack_schedule':False,'new_material_benchmark_accuracy_claimed':False,
            'all_parent_attempts_retained_in_cost':True,'simulated_transport':bool(args.transport_fixture),
            'rules_and_gate_sources_verified':verify_sources()}
        write(out/'run_report.json',report)
        write(out/'predictions.json',{'pages':predictions})
        from runtime.handoff import build
        index=build(out,config,predictions)
        print(json.dumps({'status':report['status'],'index':str(index),'API_cost':cost},ensure_ascii=False))
        return index
    except Exception as exc:
        write(out/'failure.json',{'stage':'run','error_type':type(exc).__name__,
            'all_inputs_attempts_and_ledger_retained':True,'automatic_resubmit':False})
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version',action='version',version='百度OCR识别策略 V4（收尾）')
    sub=parser.add_subparsers(dest='action',required=True)
    for name in ['prepare','run']:
        p=sub.add_parser(name)
        p.add_argument('--input',required=True);p.add_argument('--out',required=True);p.add_argument('--soffice')
        if name=='run':
            p.add_argument('--runtime-config',default=str(ROOT/'environment/runtime_paths.json'))
            p.add_argument('--max-cost-cny',required=True)
            p.add_argument('--allow-source-upload',action='store_true',help='Send actual plan inputs to official Baidu API within the explicit run budget')
            p.add_argument('--transport-fixture',help='Explicit simulated transport; no network; results/cost marked simulated')
    p=sub.add_parser('validate');p.add_argument('--index',required=True)
    p=sub.add_parser('reproduce');p.add_argument('--benchmark-workspace',required=True);p.add_argument('--out',required=True)
    p.add_argument('--runtime-config',default=str(ROOT/'environment/runtime_paths.json'))
    args=parser.parse_args()
    if args.action=='prepare':print(prepare(args.input,args.out,args.soffice))
    elif args.action=='run':run(args)
    elif args.action=='validate':
        from runtime.handoff import iter_pages
        rows=list(iter_pages(args.index));print(json.dumps({'valid':True,'pages':len(rows),'quality_admitted':False}))
    else:
        from runtime.reproduce import run_reproduction
        run_reproduction(args.benchmark_workspace,args.out,args.runtime_config)


if __name__=='__main__':main()
