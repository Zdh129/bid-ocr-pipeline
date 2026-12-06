"""Fresh local R7 execution against explicitly supplied private benchmark data."""
from __future__ import annotations
import json
import os
from pathlib import Path
import sys

from runtime.support import ROOT,WORKSPACE,configure,load,write,sha,ref,verify_sources,runtime_config


def run_reproduction(benchmark_workspace,out,runtime_path):
    data=Path(benchmark_workspace).resolve();out=Path(out).resolve()
    if out.exists():raise ValueError('Fresh reproduction output required')
    needed=['test_materials/page_manifest.json','test_run/pipeline_contract.json',
        'test_run/collection/ledger.json','test_run/v2_cost_round7/source_input_manifest.json',
        'test_run/v2_cost_round7/acceptance/physical_requests.json',
        'test_run/v2_cost_round7/raw_B_control_v2/candidate.jsonl',
        'test_run/v2_cost_round6/promotion_draft/public_cli_full167_v1/recognition_configs/original.json']
    missing=[name for name in needed if not (data/name).exists()]
    if missing:raise ValueError('Complete private benchmark inputs required; missing: '+', '.join(missing))
    paths=runtime_config(runtime_path)
    verify_sources()
    out.mkdir(parents=True)
    # Original desktop/WeChat attachments may have moved. Only an exact SHA
    # match in the already delivered portable source archive is an admissible
    # replacement; filenames or company names never choose a source.
    external={}
    source_rows=load(data/'test_run/v2_cost_round7/source_input_manifest.json')['pages']
    portable=data/'test_run/v2_cost_round7/rapid_hybrid/rescue_driver_e2e_v2/overlay/portable_bundle/artifacts'
    for row in source_rows:
        source=Path(row['source_path'])
        if source.is_file():continue
        options=list(portable.glob(row['source_sha256']+'.*'))
        matches=[p for p in options if p.is_file() and sha(p)==row['source_sha256']]
        if len(matches)!=1:raise ValueError('Missing source bytes with exact SHA: '+str(source))
        external[str(source)]=str(matches[0].relative_to(data))
    overlay=out/'original_source_overlay.json';write(overlay,{'external_paths':external,'matching':'exact original source SHA only'})
    mapping=data/'replay_source_map.json'
    if mapping.exists():
        original=load(mapping)['original_workspace_root']
    else:
        # Existing private studies contain the original root in this source row.
        sample=load(data/'test_run/v2_cost_round7/source_input_manifest.json')['pages'][0]
        cp=Path(sample['manifest_path'])
        original=str(cp.parent.parent) if cp.parent.name=='test_materials' else str(data)
    os.environ.update(OCR_REPRO_BENCHMARK=str(data),OCR_REPRO_ORIGINAL_ROOT=original,
        OCR_REPRO_LOCAL_RUNTIME=str(Path(runtime_path).resolve()),OCR_REPRO_OUTPUT=str(out),
        OCR_REPRO_EXTERNAL_MAP=str(overlay),
        PYTHONDONTWRITEBYTECODE='1')
    configure()
    import runtime_relocation_hook
    runtime_relocation_hook.install()
    # All imported recognition modules are vendored. The private data root is
    # never added to sys.path and cannot supply missing executable code.
    from experiments.v2_cost_round7.rapid_hybrid import runtime_driver,rescue_driver
    runtime_driver.run(out/'D')
    rescue_driver.run(out/'D',out/'D_rotation')
    report=load(out/'D_rotation/fresh_rescue_driver_complete.json')
    write(out/'reproduction_report.json',{'status':'historical_benchmark_fresh_local_cached_API_reproduction_complete',
        'benchmark_data_root':str(data),'all_executable_sources_from_release':True,
        'vendored_source_files':verify_sources(),'new_API_calls':0,'live_cold_cloud_reexecution':False,
        'report':report,'known_original_workspace_root':original,
        'local_parameters':'frozen Rapid defaultCPU and Apple Vision accurate revision3; no language correction',
        'quality_scope':'Existing167 benchmark; no new human gold/new-material quality claim'})
    print(json.dumps({'status':'historical_reproduction_complete','report':str(out/'reproduction_report.json')},ensure_ascii=False))
