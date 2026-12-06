"""Offline stages. Network is isolated in the caller's budgeted transport."""
from __future__ import annotations
import argparse
import copy
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime.support import WORKSPACE, configure, load, write, sha, ref, module


def prepare(config):
    configure()
    from prepare_pipeline_cache import main
    sys.argv = ['prepare_pipeline_cache', '--manifest', config['manifest'], '--out', config['cache_dir']]
    main()


def docs(config):
    configure()
    from ocr_suite.core import engine as E
    E.install_offline_guard()
    E.prepare_modules(WORKSPACE / 'repo_fixed')
    import v1_v2_runner as V
    V.build_cached_docs(E.contract(config['contract']))


def supplemental(config):
    configure()
    from ocr_suite.core import engine as E
    E.install_offline_guard()
    E.prepare_modules(WORKSPACE / 'repo_fixed')
    import v1_v2_runner as V
    V.plan_supplemental(E.contract(config['fallback_contract']), config['supplemental_dir'])
    import supplemental_adapter as A
    A.prepare(Path(config['supplemental_dir']) / 'supplemental_plan.json', Path(config['supplemental_dir']) / 'api')


def ingest_supplemental(config):
    configure()
    from ocr_suite.core import engine as E
    E.install_offline_guard()
    E.prepare_modules(WORKSPACE / 'repo_fixed')
    import v1_v2_runner as V
    import supplemental_adapter as A
    plan, responses = A.verified_canonical_responses(config['supplemental_api_plan'], config['state_dir'])
    response_path = Path(config['supplemental_dir']) / 'verified_response_index.json'
    write(response_path, responses)
    V.ingest_supplemental(E.contract(config['fallback_contract']), plan['source_plan'], response_path)
    A.prepare_s6_inputs(config['fallback_contract'])
    value = load(config['fallback_contract'])
    for segment in value['segments']:
        segment['supplemental_complete'] = True
    write(config['fallback_contract'], value)


def u_gate(config):
    configure()
    from ocr_suite.core import engine as E, u_gate as G
    E.install_offline_guard()
    selected = E.prepare_modules(WORKSPACE / 'repo_fixed')
    c = E.contract(config['fallback_contract'])
    requests = G.load_request_plan(config['base_plan'])
    chosen = []
    decisions = {}
    for sg in c['segments']:
        gate, tasks = G.plan_segment(sg, selected, requests, Path(config['work']) / 'U_gate' / sg['tag'])
        decisions[sg['tag']] = gate
        chosen += tasks
    write(config['u_plan'], {'requests': chosen, 'gate_decisions': decisions, 'source_only_before_target': True})


def core(config):
    configure()
    from ocr_suite.core import engine as E, u_gate as G
    from ocr_suite.rules.quality import quality_guards
    E.install_offline_guard()
    selected = E.prepare_modules(WORKSPACE / 'repo_fixed')
    import ocr_suite.optimized.source_constraints as constraints
    c = E.contract(config['fallback_contract'])
    gated = load(config['u_plan'])
    output, details = {}, []
    for sg in c['segments']:
        tasks = [r for r in gated['requests'] if r.get('file_id', r.get('segment')) == sg['tag']]
        G.assemble_selected_u(sg, tasks, config['state_dir'], sg['p2_u_raw'])
        problems = E.validate_segment(sg)
        if problems:
            raise ValueError(str(problems))
        work = Path(config['work']) / 'recognition' / sg['tag']
        work.mkdir(parents=True)
        gate = gated['gate_decisions'][sg['tag']]
        paid = {pid for task in tasks for pid in task['page_map'].values()}
        local = {int(q) for q,pid in sg['page_map'].items() if pid in paid}
        with G.scheduled_fill(gate, local):
            baseline, log = E.make_scheme_e(sg, selected, work)
        # These are unchanged production rule guards, not label-driven fixes.
        with quality_guards(work / 'quality', certificate=True, table=True, page_map=sg['page_map']):
            with constraints.header_guard(sg, work):
                pages, rules = E.run_v2(baseline, sg, selected, work)
            pages, boundaries = constraints.identifier_boundaries(pages, sg, work)
        for q,pid in sg['page_map'].items():
            output[pid] = {**pages[q], 'text': '\n'.join(s.get('text') or '' for s in pages[q]['sections']),
                           'route': 'new_material_D_reject_frozen_V2_single_request_fallback'}
        write(work / 'prediction.json', pages)
        details.append({'file_id': sg['tag'], 'rules': rules, 'base': log, 'source_boundaries': boundaries})
    write(config['fallback_predictions'], {'pages': output, 'segments': details, 'network_calls': 0,
        'new_material_quality_admitted': False, 'exact_historical_1_2_pack_schedule': False})


def d_gate(config):
    configure()
    from ocr_suite import local as L
    from ocr_suite.core import engine as E
    E.install_offline_guard()
    M = module(WORKSPACE / 'experiments/v2_cost_round7/rapid_hybrid/run.py', '_published_R7_local')
    P = module(WORKSPACE / 'experiments/v2_cost_round7/rapid_hybrid/paid_support.py', '_published_R7_paid_support')
    frame = module(WORKSPACE / 'experiments/v2_cost_round7/rapid_hybrid/source_frame_guard.py', '_published_R7_frame')
    runtime = load(config['runtime_config'])
    manifest = load(config['manifest'])
    contract = E.contract(config['contract'])
    base = load(config['base_plan'])['requests']
    rows_by_file = {}
    for p in manifest:
        rows_by_file.setdefault(p['file_id'], []).append(p)
    decisions, accepted = [], {}
    segments = {sg['tag']: sg for sg in contract['segments']}
    for fid, pages in rows_by_file.items():
        failed, current = False, []
        sg = segments[fid]
        for p in sorted(pages, key=lambda r:r['page_number']):
            if failed:
                continue
            pid, q = p['page_id'], p['page_number']
            page_dir = Path(config['work']) / 'D' / pid
            page_dir.mkdir(parents=True)
            image, source = Path(p['raster_path']), Path(p['source_path'])
            doc = load(sg['orig_b_doc'])
            info = {'source_path': str(source), 'source_sha256': sha(source), 'raster_path': str(image),
                'raster_sha256': p['raster_sha256'], 'original_page_number': p.get('original_page_number',q),
                'execution_page_number': q, 'B_normalized_path': sg['orig_b_doc'], 'B_normalized_sha256': sha(sg['orig_b_doc'])}
            obs = L.recognize_local(image, 'default_cpu', expected_sha256=p['raster_sha256'], runtime=runtime)
            obs.update(page_id=pid, source_original=info, fresh_inference=True, inference_reused=False)
            write(page_dir / 'raw' / (pid+'.json'), obs)
            B = [b for b in doc['blocks'] if b['page']==q]
            ev = L.export_evidence(obs, source_id=fid, page_number=q, image_path=str(image),
                source_file_sha256=sha(source), original_page_number=info['original_page_number'], B_doc=doc, B_doc_sha256=sha(sg['orig_b_doc']))
            pred = ev['hybrid_rendered_view']
            pred['seal'] = '\n'.join(b.get('text','') for b in B if b['type']=='seal')
            write(page_dir / 'hybrid_evidence' / (pid+'.json'),ev)
            row = {'cohort':'new_materials','page_id':pid,'document_id':fid, 'page_number':info['original_page_number'],
                'text':pred['text'],'sections':pred['sections'],'seal':pred['seal'],'tables':ev['tables'],
                'seals':[b for b in B if b['type']=='seal'],'regions':ev['text_blocks'],'fields':None,
                'source_refs':[ref(source),ref(image),ref(sg['orig_b_doc']),ref(page_dir/'raw'/(pid+'.json'))],
                'hybrid_ownership_audit':ev['hybrid_ownership_audit'],
                'api_request_ids':[r['request_id'] for r in base if r['endpoint']=='docparser_standard' and pid in r['page_map'].values()]}
            (page_dir/'candidate_B.jsonl').write_text(json.dumps(row,ensure_ascii=False)+'\n')
            write(page_dir/'protocol_before_inference.json',{'inputs':[{'page_id':pid,**info}]})
            risk = M.risk_gate(obs,{**p,'_raster_path':str(image)},B)
            write(page_dir/'fallback_plan_before_scoring.json',{'gate_pages':[{'page_id':pid,**risk}]})
            P.OUT=page_dir
            P.freeze()
            P.run()
            decision=load(page_dir/'paid_B_literal_fallback_plan_before_scoring.json')['gate_pages'][0]
            guard=frame.page_guard(doc,q,obs['width_px'],obs['height_px'])
            decision['source_frame_hard_guard']=guard
            if not guard['pass']:
                decision['candidate_allow_without_1_2_fallback']=False
                decision['reasons'] += guard['reasons']
            write(page_dir/'decision.json',decision)
            current.append((pid,{**pred,'route':'R7_D_fresh_local_paid_B_source_accepted','D_evidence_ref':ref(page_dir/'decision.json')}))
            if not decision['candidate_allow_without_1_2_fallback']:
                failed=True
        if not failed:
            accepted.update(current)
        decisions.append({'file_id':fid,'fallback':failed,'configured_pages':[p['page_id'] for p in pages],
            'tested_pages':[pid for pid,_ in current],'all_pages_tested_for_acceptance':not failed and len(current)==len(pages)})
    write(config['d_result'],{'accepted_pages':accepted,'source_decisions':decisions,'fresh_local_inference':True,
        'gate_versions':[M.GATE,P.RULES],'front_stage_no_A_or_U_collected':True,
        'legacy_page_reports_fixed_benchmark_prices_are_not_run_costs':True})


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['prepare','docs','supplemental','ingest_supplemental','u_gate','core','d_gate'])
    parser.add_argument('--config',required=True)
    args=parser.parse_args()
    globals()[args.action](load(args.config))
