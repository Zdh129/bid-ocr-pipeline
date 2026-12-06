#!/usr/bin/env python3
"""Verify exact models actually loaded by ORT, native Vision, and synthetic OCR."""
from __future__ import annotations
import argparse
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
from common import ENVIRONMENT, RELEASE, checked_asset, load, pins, sha, verify_vendored, write


@contextmanager
def offline():
    old = socket.socket.connect, socket.create_connection
    def denied(*args, **kwargs):
        raise RuntimeError('Doctor/local OCR forbids network access')
    socket.socket.connect = denied
    socket.create_connection = denied
    try:
        yield
    finally:
        socket.socket.connect, socket.create_connection = old


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--runtime-config', '--runtime-paths', type=Path, default=ENVIRONMENT / 'runtime_paths.json')
    p.add_argument('--smoke', action='store_true', help='Run local OCR on a generated non-document test image')
    p.add_argument('--no-vision', action='store_true', help='Check Python/Rapid only; full route is explicitly not ready')
    p.add_argument('--require-office', action='store_true', help='Require system LibreOffice for .doc/.docx inputs')
    p.add_argument('--allow-environment-drift', action='store_true', help='Developer diagnosis only; full route readiness remains false')
    p.add_argument('--output', type=Path)
    args = p.parse_args()
    cfg = load(args.runtime_config)
    output = args.output or Path(cfg['state_directory']) / 'doctor_report.json'
    write(output, {'schema':'bid-ocr-environment-doctor:1.0','status':'checking_not_passed',
        'local_environment_ready':False,'created_UTC':datetime.now(timezone.utc).isoformat(),
        'doctor_source_sha256':sha(__file__),'new_paid_API_calls':0})
    frozen, filecount = verify_vendored()
    assert Path(cfg['dependency_path']).resolve() == ENVIRONMENT / 'vendor', 'Run bootstrap after extracting or moving the package'
    assert Path(cfg['release_root']).resolve() == RELEASE, 'Run bootstrap after moving the package'
    assert sha(cfg['model_protocol']) == cfg['model_protocol_sha256']
    assert sha(cfg['frozen_environment']) == cfg['frozen_environment_sha256'] == sha(ENVIRONMENT / 'frozen_environment.json')
    sys.path.insert(0, cfg['dependency_path'])
    version_checks, differences = [], []
    for name, wanted in [('rapidocr',frozen['rapidocr_version'])] + pins():
        try:
            actual = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            actual = None
        row = {'distribution':name,'expected':wanted,'actual':actual,'match':actual == wanted}
        version_checks.append(row)
        if not row['match']:
            differences.append(row)
    if sys.version_info[:2] != (3, 12):
        differences.append({'python_expected':'3.12','actual':platform.python_version()})
    if differences and not args.allow_environment_drift:
        raise SystemExit('Pinned dependency mismatch; run bootstrap. ' + json.dumps(differences))
    import onnxruntime
    onnxruntime.disable_telemetry_events()
    from rapidocr import RapidOCR
    import rapidocr
    assert Path(rapidocr.__file__).resolve().parent == ENVIRONMENT / 'vendor/rapidocr'
    assert sha(Path(rapidocr.__file__).parent / 'config.yaml') == frozen['rapid_default_config']['sha256']
    actual_models = []
    with offline():
        engine = RapidOCR(params=frozen['rapid_params'])
        assert Path(engine.cfg.Global.model_root_dir).resolve() == ENVIRONMENT / 'vendor/rapidocr/models'
        for model in frozen['models']:
            obj = getattr(engine, '_load_' + model['task'] + '_model')()
            session = obj.session.session
            path = Path(session._model_path).resolve()
            assert path == checked_asset(model) and sha(path) == model['sha256'], 'Actual ORT model differs'
            options = session.get_session_options()
            assert options.intra_op_num_threads == 4 and options.inter_op_num_threads == 1
            assert session.get_providers() == ['CPUExecutionProvider'], 'Frozen route is CPU only'
            actual_models.append({'task':model['task'],'path':str(path),'sha256':sha(path),
                'providers':session.get_providers(),'intra_threads':options.intra_op_num_threads,'inter_threads':options.inter_op_num_threads})
    vision = {'checked':False, 'full_route_component_ready':False}
    if not args.no_vision:
        if platform.system() != 'Darwin' or platform.machine() != 'arm64' or not cfg['vision_executable']:
            raise SystemExit('Full route requires Apple Silicon macOS plus the compiled shipped Vision helper')
        assert sha(cfg['vision_executable']) == cfg['vision_executable_sha256']
        assert sha(cfg['vision_configuration']) == cfg['vision_configuration_sha256'] == frozen['vision_configuration']['sha256']
        assert sha(cfg['vision_source']) == cfg['vision_source_sha256'] == frozen['vision_source']['sha256']
        cap = json.loads(subprocess.check_output([cfg['vision_executable'], '--capability'], text=True))
        supported = [r for r in cap['supported_revisions_and_languages'] if r['revision'] == 3 and r['level'] == 'accurate']
        assert any({'zh-Hans','en-US'} <= set(r.get('supported_languages',[])) for r in supported), 'Vision accurate revision3/languages unavailable'
        vision = {'checked':True,'full_route_component_ready':True,'capability':cap,
            'model_bit_identity_guaranteed_across_OS':False,'source_compilation_sha256':sha(cfg['vision_source'])}
    office = shutil.which('soffice')
    if not office:
        candidate = Path('/Applications/LibreOffice.app/Contents/MacOS/soffice')
        office = str(candidate) if candidate.is_file() else None
    if args.require_office and not office:
        raise SystemExit('Office inputs require LibreOffice (soffice). PDF/image inputs do not.')
    smoke = None
    if args.smoke:
        from PIL import Image, ImageDraw, ImageFont
        import numpy as np
        state = Path(cfg['state_directory'])
        state.mkdir(parents=True, exist_ok=True)
        # Keep generated inputs/raw outputs so OS-service errors are inspectable.
        with nullcontext(tempfile.mkdtemp(prefix='synthetic_doctor_', dir=state)) as tmp:
            tmp = Path(tmp)
            im = Image.new('RGB', (1200,300),'white')
            fontpath = Path('/System/Library/Fonts/Supplemental/Arial.ttf')
            font = ImageFont.truetype(str(fontpath),70) if fontpath.is_file() else ImageFont.load_default(size=70)
            ImageDraw.Draw(im).text((50,80),'OCR REPRO 12345',fill='black',font=font)
            inputpath = tmp / 'synthetic.png'
            im.save(inputpath)
            with offline():
                rapid = engine(np.asarray(im)[:,:,::-1])
            blocks = rapid.to_json() or []
            rapid_text = '\n'.join(b['txt'] for b in blocks)
            write(tmp/'Rapid_observation.json', {'text':rapid_text,'blocks':blocks})
            assert blocks and '12345' in rapid_text, 'Synthetic Rapid recognition failed'
            smoke = {'source':'generated Latin test image; no tender material','source_sha256':sha(inputpath),
                'rapid_success':True,'rapid_text':rapid_text,'vision_success':False,'new_cloud_API_calls':0,
                'retained_artifacts_directory':str(tmp)}
            if not args.no_vision:
                manifest = tmp / 'input.json'
                write(manifest, [{'page_id':'SYNTHETIC_001','cohort':'synthetic','raster_path_absolute':str(inputpath), 'raster_sha256_actual':sha(inputpath)}])
                with (tmp/'Vision_process.log').open('w',encoding='utf-8') as log:
                    process = subprocess.run([cfg['vision_executable'],str(manifest),str(tmp/'vision'),cfg['vision_configuration']],stdout=log,stderr=subprocess.STDOUT)
                if process.returncode:
                    write(state/'doctor_failure.json',{'schema':'bid-ocr-doctor-failure:1.0',
                        'local_environment_ready':False,'stage':'Vision_process','returncode':process.returncode,
                        'retained_artifacts_directory':str(tmp),'new_paid_API_calls':0})
                    raise SystemExit('Vision helper failed; see retained artifacts: ' + str(tmp))
                observed = load(tmp/'vision/SYNTHETIC_001.json')
                if observed['status'] != 'success' or '12345' not in observed['page_text']:
                    detail = {k:observed.get(k) for k in ['status','error','error_domain','error_code','page_text']}
                    write(state/'doctor_failure.json',{'schema':'bid-ocr-doctor-failure:1.0',
                        'local_environment_ready':False,'stage':'Vision_synthetic','actual_response':detail,
                        'retained_artifacts_directory':str(tmp),'raw_output_sha256':sha(tmp/'vision/SYNTHETIC_001.json'),
                        'new_paid_API_calls':0})
                    raise SystemExit('Vision synthetic OCR failed: ' + json.dumps(detail,ensure_ascii=False) + '; retained artifacts: ' + str(tmp))
                smoke.update(vision_success=True,vision_text=observed['page_text'])
    ready = not differences and not args.no_vision and bool(vision['full_route_component_ready'])
    report = {'schema':'bid-ocr-environment-doctor:1.0','created_UTC':datetime.now(timezone.utc).isoformat(),
        'status':'passed' if ready else 'partial_or_environment_drift',
        'doctor_source_sha256':sha(__file__),
        'local_environment_ready':ready,'full_route_cloud_credentials_or_results_validated':False,
        'platform':{'system':platform.system(),'machine':platform.machine(),'python':platform.python_version(),'macOS':platform.mac_ver()[0]},
        'vendor_files_verified':filecount,'dependency_versions':version_checks,'environment_differences':differences,
        'actual_loaded_models':actual_models,'vision':vision,'office_converter':office,
        'office_inputs_supported':bool(office),'smoke':smoke,'new_paid_API_calls':0,
        'credential_values_read_or_recorded':False,'requires_new_quality_validation_for_different_OS':True}
    write(output,report)
    print(json.dumps({'local_environment_ready':ready,'vendor_files_verified':filecount,'models_actually_loaded':len(actual_models),
        'synthetic_smoke_ran':bool(smoke),'output':str(output),'new_paid_API_calls':0},ensure_ascii=False))
    if not ready:
        print('Full R7 route readiness is false (explicit partial-platform or environment-drift diagnosis).')


if __name__ == '__main__':
    main()
