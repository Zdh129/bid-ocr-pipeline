#!/usr/bin/env python3
"""Install pinned dependencies in a new venv and compile the shipped Vision source."""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from common import ENVIRONMENT, RELEASE, checked_asset, sha, verify_vendored, write
from fetch_vendor import ensure_models


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--venv', type=Path, default=RELEASE / '.venv')
    parser.add_argument('--state-dir', type=Path, default=RELEASE / '.runtime')
    parser.add_argument('--runtime-config', type=Path, default=ENVIRONMENT / 'runtime_paths.json')
    parser.add_argument('--wheelhouse', type=Path, help='Offline directory containing all pinned dependency wheels')
    parser.add_argument('--skip-install', action='store_true', help='Use an already populated venv; doctor still checks exact versions')
    parser.add_argument('--skip-vision', action='store_true', help='Dependency-only setup; cannot reproduce full R7 route')
    args = parser.parse_args()
    ensure_models(download=True)
    frozen, count = verify_vendored()
    if sys.version_info[:2] != (3, 12):
        raise SystemExit('Run with CPython 3.12, for example python3.12 environment/bootstrap.py')
    if platform.system() != 'Darwin' or platform.machine() != 'arm64':
        raise SystemExit('The frozen full route targets macOS Apple Silicon. Use replay/metadata mode on other platforms.')
    if int(platform.mac_ver()[0].split('.')[0]) < 15:
        raise SystemExit('Frozen OpenCV wheel requires macOS15+ on ARM64. Do not silently substitute another version.')
    envdir, state, runtime_config = args.venv.resolve(), args.state_dir.resolve(), args.runtime_config.resolve()
    if not envdir.exists():
        subprocess.run([sys.executable, '-m', 'venv', str(envdir)], check=True)
    py = envdir / 'bin/python'
    subprocess.run([str(py), '-c', 'import sys; assert sys.version_info[:2] == (3,12)'], check=True)
    if not args.skip_install:
        cmd = [str(py), '-m', 'pip', 'install', '--disable-pip-version-check', '--only-binary=:all:']
        if args.wheelhouse:
            cmd += ['--no-index', '--find-links', str(args.wheelhouse.resolve())]
        cmd += ['-r', str(ENVIRONMENT / 'requirements-macos-arm64-py312.lock')]
        subprocess.run(cmd, check=True)
    state.mkdir(parents=True, exist_ok=True)
    protocol = state / 'rapid_model_protocol.json'
    write(protocol, {'schema':'relocated-frozen-RapidOCR:1.0', 'package_version':frozen['rapidocr_version'],
        'models_sha256':{str(checked_asset(m)):m['sha256'] for m in frozen['models']},
        'source_default_config_sha256':frozen['rapid_default_config']['sha256'],
        'variant':'default_cpu', 'network_API_calls':0, 'absolute_paths_generated_on_this_machine':True})
    binary = state / 'bin/recognize'
    if not args.skip_vision:
        compiler = shutil.which('xcrun')
        if not compiler:
            raise SystemExit('Xcode Command Line Tools required. Install with xcode-select --install, then rerun.')
        binary.parent.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        cache = state / 'clang-module-cache'
        cache.mkdir(exist_ok=True)
        env['CLANG_MODULE_CACHE_PATH'] = str(cache)
        subprocess.run([compiler, 'swiftc', '-O', str(checked_asset(frozen['vision_source'])), '-o', str(binary)], env=env, check=True)
        subprocess.run([str(binary), '--capability'], stdout=subprocess.DEVNULL, check=True)
    config = {'schema':'bid-ocr-release-runtime:1.0', 'release_root':str(RELEASE), 'python_executable':str(py),
        'dependency_path':str(ENVIRONMENT / 'vendor'), 'model_protocol':str(protocol), 'model_protocol_sha256':sha(protocol),
        'frozen_environment':str(ENVIRONMENT / 'frozen_environment.json'),
        'frozen_environment_sha256':sha(ENVIRONMENT / 'frozen_environment.json'),
        'vision_executable':str(binary) if not args.skip_vision else None,
        'vision_executable_sha256':sha(binary) if not args.skip_vision else None,
        'vision_configuration':str(checked_asset(frozen['vision_configuration'])),
        'vision_configuration_sha256':frozen['vision_configuration']['sha256'],
        'vision_source':str(checked_asset(frozen['vision_source'])), 'vision_source_sha256':frozen['vision_source']['sha256'],
        'state_directory':str(state), 'recognition_parameters_changed':False, 'credential_values_included':False}
    write(runtime_config, config)
    command = [str(py), '-B', str(ENVIRONMENT / 'doctor.py'), '--runtime-config', str(runtime_config), '--smoke']
    if args.skip_vision:
        command.append('--no-vision')
    subprocess.run(command, check=True)
    print('Configured:', runtime_config)
    print('Python:', py)
    print('Verified vendored files:', count)
    if args.skip_vision:
        print('Full R7 route is not ready: Vision was explicitly skipped.')


if __name__ == '__main__':
    main()
