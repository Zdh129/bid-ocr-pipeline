"""Fresh CPU local review against an explicitly paid-P2 derived source view.

This optional sidecar never alters recognition output or requests cloud OCR.
All historical original raw directories and cloud receipt payloads are denied.
"""
from __future__ import annotations
import argparse
import copy
import datetime
import importlib.metadata
import math
from pathlib import Path
import time
import uuid

from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.local import recognize_local,export_evidence,disagreement_queue
from .shared import deny_original_raw

PROTOCOL={'name':'fresh_local_review_against_derived_paid_P2:1.0',
          'comparison':'derived_paid_P2','comparison_scope':'main_only_same_as_prior_local_review',
          'comparison_frame':'actual paid P2 main mapped through common PDF points to the original source raster frame',
          'independent_original_API_observations':0,'derived_P2_is_second_independent_vote':False,
          'local_inference':'fresh CPU RapidOCR invocation for every configured manifest page; no old local observation reuse',
          'confidence':'raw recognizer line scores are uncalibrated; missing/nonfinite scores separate; final confidence remains null',
          'source_cloud_layout':'only already-paid actual B normalized geometry, no B text borrowed into local evidence',
          'forbidden':'all old original raw paths and all cloud receipt payload files',
          'main_output_replaced':False,'automatic_correction':None,'new_cloud_API_calls':0}


def ref(path):
    path=Path(path).resolve()
    return {'path':str(path),'sha256':E.sha(path)}


def score_state(value):
    if type(value) in (int,float) and math.isfinite(value):
        return {'recognizer_line_score':value,'score_status':'uncalibrated_observed_numeric',
                'probability_of_business_correctness':None,'final_fused_confidence':None}
    return {'recognizer_line_score':None,'score_status':'unknown_missing_or_nonfinite',
            'raw_score_repr':repr(value),'probability_of_business_correctness':None,'final_fused_confidence':None}


def run(config):
    E.install_offline_guard()
    out=Path(config['out']).resolve()
    if out.exists():raise ValueError('Fresh local review requires a new output directory')
    out.mkdir(parents=True)
    E.write_json(out/'config.json',config)
    run_id=str(uuid.uuid4());started=datetime.datetime.now(datetime.timezone.utc).isoformat()
    E.write_json(out/'protocol_before_inference.json',{**PROTOCOL,'run_id':run_id,'started_UTC':started})
    rows=E.read_json(config['manifest']);contract=E.contract(config['execution_contract'])
    segments={sg['tag']:sg for sg in contract['segments']}
    requested={r['page_id'] for r in rows};configured={pid for sg in contract['segments'] for pid in sg['page_map'].values()}
    if requested!=configured or len(rows)!=len(requested):raise ValueError('Local manifest differs from configured recognition page scope')
    runtime={k:v for k,v in config['local_runtime'].items() if k!='variant'}
    variant=config['local_runtime'].get('variant','default_cpu')
    protocol_path=Path(runtime['model_protocol']);model_protocol=E.read_json(protocol_path)
    if E.sha(protocol_path)!=runtime['model_protocol_sha256']:raise ValueError('Frozen local model protocol changed')
    for path,digest in model_protocol['models_sha256'].items():
        if E.sha(path)!=digest:raise ValueError('Frozen local model bytes changed')
    default_config=Path(config['model_default_config'])
    if E.sha(default_config)!=model_protocol['source_default_config_sha256']:raise ValueError('Frozen RapidOCR default configuration changed')
    ledger=Path(config['state_dir'])/'ledger.json';ledger_before=E.sha(ledger)
    protected={str(Path(p).resolve()):E.sha(p) for p in config['protected_recognition_files']}
    known={r['request_id']:r for name in ('request_plan','supplemental_plan','u_plan','coverage_plan','vertical_plan')
           for r in G.load_request_plan(config[name])}
    scheduled=E.read_json(config['request_schedule'])['request_ids'];paid_keys={G.identity(known[rid])[0] for rid in scheduled}
    source_files={str(Path(config['manifest']).resolve()):E.sha(config['manifest']),
                  str(Path(config['execution_contract']).resolve()):E.sha(config['execution_contract']),
                  str(protocol_path.resolve()):E.sha(protocol_path),str(default_config.resolve()):E.sha(default_config)}
    source_files.update(model_protocol['models_sha256'])
    source_files[str(Path(__file__).resolve())]=E.sha(__file__)
    import ocr_suite.local as local_module
    source_files[str(Path(local_module.__file__).resolve())]=E.sha(local_module.__file__)
    declarations=[]
    for row in rows:
        sg=segments[row['file_id']];q=int(row['page_number']);folder=Path(sg['orig_scheme_a'])
        summary=E.read_json(folder/'call_summary.json');pg=next(p for p in summary['pages'] if int(p['page'])==q)
        shared=pg.get('shared_observation')
        if not shared or pg.get('actual_recovery') or pg.get('observation_policy')=='actual_original_API_after_risk_gate':
            raise ValueError('Local comparison must be a derived paid-P2 view, never a historical/independent original observation')
        rid=shared['actual_main_request_id'];key=shared['actual_main_request_key_sha256']
        if key not in paid_keys or G.identity(known[rid])[0]!=key or '_p2_scheme_a_' not in rid:
            raise ValueError('Local P2 comparison lacks actual paid source identity')
        if shared['independent_observation_count']!=1:raise ValueError('Derived P2 is not an independent second observation')
        image=Path(row['raster_path']);source=Path(row['source_path'])
        if E.sha(image)!=row['raster_sha256'] or E.sha(pg['image_ref'])!=row['raster_sha256']:
            raise ValueError('Local input and derived comparison source frames differ')
        if row.get('source_sha256') and E.sha(source)!=row['source_sha256']:raise ValueError('Original source file changed')
        main=folder/'raw'/f'p{q:02d}_main_{pg["route"]["api"]}.json'
        raw=E.read_json(main)
        if raw.get('_shared_P2_observation')!=shared:raise ValueError('Derived P2 raw provenance differs from execution summary')
        physical_p2=shared['actual_P2_raw_file']
        if E.sha(physical_p2['path'])!=physical_p2['sha256']:raise ValueError('Actual P2 source materialization changed')
        B=[r for r in known.values() if r['endpoint']=='docparser_standard' and r.get('file_id',r.get('segment'))==sg['tag']]
        if not B or any(G.identity(r)[0] not in paid_keys for r in B):raise ValueError('Local B geometry is not in actual paid closure')
        for path in (image,source,main,folder/'call_summary.json',Path(sg['orig_b_doc']),Path(physical_p2['path'])):
            source_files[str(path.resolve())]=E.sha(path)
        declarations.append({'page_id':row['page_id'],'file_id':sg['tag'],'page':q,
              'source_image':ref(image),'source_file':ref(source),'comparison':'derived_paid_P2',
              'comparison_scope':'main_only','comparison_materialization':ref(main),
              'actual_paid_P2_request_id':rid,'actual_paid_P2_request_key_sha256':key,
              'actual_paid_P2_materialization':physical_p2,
              'P2_canonical_to_original_canonical':shared['P2_canonical_to_original_canonical'],
              'independent_original_API_observations':0,'independent_P2_observation_count':1,
              'B_normalized_document':ref(sg['orig_b_doc']),
              'actual_paid_B_request_keys':sorted({G.identity(r)[0] for r in B})})
    E.write_json(out/'source_declarations_before_inference.json',{'protocol':PROTOCOL,'pages':declarations})
    E.write_json(out/'input_code_model_freeze.json',{'files':source_files,'ledger_sha256_before':ledger_before,'protected_recognition_files':protected})
    forbidden=list(config['all_original_raw_prefixes'])+[str(Path(config['state_dir'])/'responses')]
    observations=[];extras={};all_disagreements={};unknown={};start=time.monotonic();fresh_calls=0
    with deny_original_raw(forbidden) as rejected:
        # Negative boundary probe is rejected before any filesystem read.
        probe=Path(config['state_dir'])/'responses'/'__forbidden_local_review_probe__.json'
        try:probe.read_text();raise AssertionError('Cloud receipt exclusion was not active')
        except RuntimeError:pass
        for row,declaration in zip(rows,declarations):
            sg=segments[row['file_id']];q=int(row['page_number']);image=Path(row['raster_path'])
            observed=recognize_local(image,variant,expected_sha256=row['raster_sha256'],runtime=runtime);fresh_calls+=1
            observed.update(page_id=row['page_id'],fresh_CPU_inference=True,fresh_inference_run_id=run_id)
            observations.append(observed);E.write_json(out/'raw_local'/f'{row["page_id"]}.json',observed)
            # Unknown scores remain null and never become a calibrated confidence.
            usable=copy.deepcopy(observed);states=[]
            for block in usable['blocks']:
                state=score_state(block.get('score'));states.append(state);block['score']=state['recognizer_line_score']
            unknown[row['page_id']]=[{'local_block_index':i,**state} for i,state in enumerate(states) if state['score_status'].startswith('unknown')]
            envelope=export_evidence(usable,source_id=row['file_id'],page_number=q,image_path=image,
                        source_file_sha256=declaration['source_file']['sha256'],original_page_number=row.get('original_page_number',q),
                        B_doc=E.read_json(sg['orig_b_doc']),B_doc_sha256=E.sha(sg['orig_b_doc']))
            comparison=E.read_json(declaration['comparison_materialization']['path'])
            disagreement=disagreement_queue(usable,comparison,audit_rate=float(config.get('audit_rate',.1)))
            disagreement.update(comparison='derived_paid_P2',comparison_scope='main_only',
                                independent_original_API_observations=0,automatic_correction=None)
            all_disagreements[row['page_id']]=disagreement
            extras[row['page_id']]={'source_sha256':declaration['source_file']['sha256'],
                    'role':'auxiliary_index_and_review_only','evidence':envelope,'disagreement_review':disagreement,
                    'comparison':'derived_paid_P2','comparison_provenance':declaration,
                    'score_states':states,'unknown_confidence_observations':unknown[row['page_id']],
                    'automatic_correction':None,'human_review_status':'unreviewed'}
    if fresh_calls!=len(rows):raise ValueError('Local review did not freshly infer every configured page')
    if E.sha(ledger)!=ledger_before:raise ValueError('Cloud collection ledger changed during local review')
    if any(E.sha(path)!=sha for path,sha in protected.items()):raise ValueError('Local sidecar altered main recognition')
    if any(E.sha(path)!=sha for path,sha in source_files.items()):raise ValueError('Frozen local source/model/code changed')
    if importlib.metadata.version('onnxruntime')!=model_protocol['runtime_version']:raise ValueError('Frozen ONNXRuntime version differs')
    E.write_json(out/'observations.json',observations);E.write_json(out/'auxiliary_reviews.json',extras);E.write_json(out/'extras.json',extras)
    E.write_json(out/'disagreement_review.json',all_disagreements);E.write_json(out/'unknown_confidence.json',unknown)
    E.write_json(out/'source_provenance.json',{'protocol':PROTOCOL,'pages':declarations,'forbidden_read_rejections':rejected,
                   'successful_cloud_receipt_reads':0,'successful_old_original_raw_reads':0,
                   'ledger_before_sha256':ledger_before,'ledger_after_sha256':E.sha(ledger),
                   'protected_recognition_files_before_and_after':protected})
    report={'status':'fresh_local_review_complete','pages':len(rows),'fresh_CPU_inference_calls':fresh_calls,'run_id':run_id,
            'variant':variant,'comparison':'derived_paid_P2','comparison_scope':'main_only',
            'independent_original_API_observations':0,'elapsed_seconds':time.monotonic()-start,
            'uncalibrated_numeric_score_lines':sum(len(o['blocks'])-len(unknown[o['page_id']]) for o in observations),
            'unknown_confidence_lines':sum(len(v) for v in unknown.values()),
            'review_regions':sum(len(v['review_regions']) for v in all_disagreements.values()),
            'main_output_replaced':False,'automatic_correction':None,'network_calls':0,'new_cloud_API_calls':0,
            'compute_cost_CNY':None,'human_review_cost_CNY':None,'cloud_ledger_unchanged':True,
            'observations_sha256':E.sha(out/'observations.json'),'model_protocol_sha256':E.sha(protocol_path),
            'local_package_version':importlib.metadata.version('rapidocr'),'runtime_version':importlib.metadata.version('onnxruntime')}
    E.write_json(out/'report.json',report);print(report)
    return extras,report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['run']);p.add_argument('--config',required=True)
    args=p.parse_args();run(E.read_json(args.config))
