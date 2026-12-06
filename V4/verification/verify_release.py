#!/usr/bin/env python3
"""Independent, standard-library checks for a public reproducible OCR release.

This checks delivery integrity and declared offline execution. It does not infer
OCR accuracy from readable files, model agreement, or a synthetic test.
"""
from __future__ import annotations
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

TEXT_SUFFIXES = {'.py', '.json', '.jsonl', '.md', '.txt', '.yaml', '.yml', '.toml', '.ini', '.cfg', '.sh', '.swift'}
MATERIAL_SUFFIXES = {'.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.png', '.jpg', '.jpeg', '.tif', '.tiff', '.webp'}
WEIGHT_SUFFIXES = {'.onnx', '.safetensors', '.pt', '.pth', '.bin'}
SECRET_PATTERNS = {
    'github_token': re.compile(r'\bgh[pousr]_[A-Za-z0-9]{25,}\b|\bgithub_pat_[A-Za-z0-9_]{25,}\b'),
    'provider_secret': re.compile(r'\bsk-[A-Za-z0-9_-]{24,}\b'),
    'AWS_access_id': re.compile(r'\bAKIA[0-9A-Z]{16}\b'),
    'private_key': re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----'),
    'assigned_credential': re.compile(r'''(?ix)(?:api[_-]?key|secret[_-]?key|access[_-]?token) ["']? \s*[:=]\s* ["'] ([A-Za-z0-9_+/-]{24,}) ["']'''),
}
LOCAL_HOME = re.compile(r'/(?:Users|home)/(?!\[\^)[^/\s"\']+/')
LEGACY_PATH = re.compile(r'/(?:workspace|mnt/data)/[^\s"\']+')
PRIVATE_TOKENS = [a+b for a,b in [('贵州','博凯'),('北京','金诗维'),('贵州','茅台酒')]]
ALLOWED_SYSTEM_PATHS = ('/usr/bin/', '/bin/', '/System/Library/', '/dev/', '/tmp/', '/private/tmp/')


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def within(root, value):
    p = Path(value)
    if p.is_absolute() or '..' in p.parts:
        raise ValueError('Package path is absolute or traverses parent')
    resolved = (root/p).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError('Package reference escapes root')
    return resolved


def issue(items, code, path, detail=None):
    value = {'code':code,'path':str(path)}
    if detail is not None:
        value['detail'] = detail
    items.append(value)


def module_exists(root, import_roots, name):
    if not name:
        return True
    rel = Path(*name.split('.'))
    return any((base/rel).is_dir() or (base/rel).with_suffix('.py').is_file() for base in import_roots)


def inspect_python(root, files, roots, external, errors, warnings, archival_files=frozenset(), inactive_imports=()):
    modules_checked = 0
    known_local = {p.name for base in roots for p in base.iterdir() if p.is_dir()}
    known_local |= {p.stem for base in roots for p in base.glob('*.py')}
    for relative in files:
        path = root/relative
        if path.suffix != '.py':
            continue
        try:
            source = path.read_text(encoding='utf-8-sig')
            tree = ast.parse(source, filename=relative)
            compile(tree, relative, 'exec')
        except (UnicodeError, SyntaxError) as exc:
            issue(warnings if relative in archival_files else errors,'archival_python_syntax' if relative in archival_files else 'python_syntax',relative,type(exc).__name__)
            continue
        modules_checked += 1
        # Archival research tools remain checksum/security checked. They are
        # explicitly outside the runnable entry's dependency-readiness claim.
        if relative in archival_files:
            continue
        bases = [b for b in roots if path.is_relative_to(b)]
        base = max(bases, key=lambda p: len(p.parts)) if bases else root
        pkg = list(path.relative_to(base).with_suffix('').parts[:-1])
        contexts={}
        def annotate(node,scope=''):
            if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
                scope=(scope+'.' if scope else '')+node.name
            contexts[id(node)]=scope
            for child in ast.iter_child_nodes(node):annotate(child,scope)
        annotate(tree)
        for node in ast.walk(tree):
            targets = []
            if isinstance(node,ast.Import):
                targets = [a.name for a in node.names]
            elif isinstance(node,ast.ImportFrom):
                if node.level:
                    count = node.level-1
                    parent = pkg[:-count] if count else pkg
                    target = '.'.join(parent+([node.module] if node.module else []))
                    if target:
                        targets = [target]
                    else:
                        targets = ['.'.join(parent+[a.name]) for a in node.names if a.name != '*']
                elif node.module:
                    targets = [node.module]
            elif isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and node.func.attr=='import_module' and node.args:
                if isinstance(node.args[0],ast.Constant) and isinstance(node.args[0].value,str):
                    targets=[node.args[0].value]
            for target in targets:
                top = target.split('.')[0]
                if not top or top in sys.stdlib_module_names or top=='__future__':
                    continue
                if module_exists(root,roots,target):
                    continue
                if top in external:
                    continue
                exception=next((x for x in inactive_imports if x.get('path')==relative
                    and x.get('module')==target and x.get('function')==contexts[id(node)]
                    and x.get('line')==getattr(node,'lineno',None)
                    and x.get('sha256')==sha(path) and x.get('not_called_by_selected_entry') is True
                    and x.get('reason')),None)
                if exception:
                    issue(warnings,'hash_bound_inactive_research_function_import',relative,
                          {'module':target,'function':contexts[id(node)],'line':node.lineno,'reason':exception['reason']})
                    continue
                code='missing_local_import' if top in known_local else 'undeclared_external_or_missing_import'
                issue(errors,code,relative,{'module':target,'line':getattr(node,'lineno',None)})
    return modules_checked


OFFLINE_HOOK = '''import json, os, socket, sys
from pathlib import Path
root=Path(os.environ['RELEASE_CHECK_ROOT']).resolve()
old_workspace=os.environ.get('RELEASE_FORBIDDEN_WORKSPACE')
allowed=[root,Path(sys.prefix).resolve(),Path(sys.base_prefix).resolve(),Path(os.environ['RELEASE_CHECK_TEMP']).resolve()]
trace_path=os.environ.get('RELEASE_OPEN_AUDIT_LOG')
trace=open(trace_path,'a',encoding='utf-8') if trace_path else None
observed=set()
def network(*a,**k):
    raise RuntimeError('Release verification forbids network I/O')
socket.create_connection=network
socket.socket.connect=network
socket.getaddrinfo=network
def check(event,args):
    if event.startswith('socket.connect') or event.startswith('socket.getaddrinfo'):
        network()
    if event=='open' and args and isinstance(args[0],str) and old_workspace:
        p=Path(args[0]).resolve()
        if p.is_relative_to(Path(old_workspace).resolve()) and not any(p.is_relative_to(a) for a in allowed):
            raise RuntimeError('Release verification forbids old workspace dependencies')
        if trace is not None and p.is_relative_to(root) and p.suffix=='.py':
            name=p.relative_to(root).as_posix()
            if name not in observed:
                observed.add(name)
                trace.write(json.dumps({'source_path':name,'pid':os.getpid()})+'\\n')
                trace.flush()
sys.addaudithook(check)
'''


def run_smokes(root, manifest, python, errors, forbidden_workspace=None):
    results=[]
    for index, spec in enumerate(manifest.get('offline_checks',[])):
        argv = list(spec.get('argv',[]))
        if not argv or spec.get('network')!='forbidden':
            issue(errors,'smoke_missing_offline_declaration',str(index))
            continue
        if argv[0] not in {'python','python3','{python}'}:
            issue(errors,'smoke_requires_python_launcher',str(index))
            continue
        if any(x in {'--live','collect','live'} for x in argv):
            issue(errors,'smoke_live_command_forbidden',str(index))
            continue
        with tempfile.TemporaryDirectory(prefix='ocr-release-check-') as temporary:
            tmp=Path(temporary)
            (tmp/'sitecustomize.py').write_text(OFFLINE_HOOK,encoding='utf-8')
            env={k:v for k,v in os.environ.items() if not any(x in k.upper() for x in ['KEY','TOKEN','SECRET','BAIDU','DEEPSEEK'])}
            roots=[str(within(root,x)) for x in manifest.get('python_import_roots',['.'])]
            workspace=Path(forbidden_workspace).resolve() if forbidden_workspace else next((p for p in root.parents if (p/'test_run/collection/ledger.json').is_file()),root.parent)
            env.update(PYTHONPATH=os.pathsep.join([str(tmp),*roots]),PYTHONDONTWRITEBYTECODE='1',
                       OCR_RELEASE_VERIFY_PYTHONPATH=str(tmp),
                       RELEASE_CHECK_ROOT=str(root),RELEASE_CHECK_TEMP=str(tmp),RELEASE_FORBIDDEN_WORKSPACE=str(workspace),
                       OPENBLAS_NUM_THREADS='4',OMP_NUM_THREADS='4',VECLIB_MAXIMUM_THREADS='4')
            command=[str(python),'-B',*[str(root/x) if (root/x).is_file() else x for x in argv[1:]]]
            command=[x.replace('{bundle}',str(root)).replace('{temp}',str(tmp)) for x in command]
            try:
                done=subprocess.run(command,cwd=tmp,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,
                                    timeout=min(int(spec.get('timeout_seconds',120)),600))
                success=done.returncode==int(spec.get('expected_exit',0))
                results.append({'name':spec.get('name',str(index)),'success':success,'exit_code':done.returncode,
                                'isolated_cwd':True,'network_forbidden':True,'API_credentials_removed':True,
                                'output_sha256':hashlib.sha256(done.stdout.encode()).hexdigest()})
                if not success:
                    issue(errors,'offline_smoke_failed',spec.get('name',str(index)),{'exit_code':done.returncode})
            except subprocess.TimeoutExpired:
                issue(errors,'offline_smoke_timeout',spec.get('name',str(index)))
    if not manifest.get('offline_checks'):
        issue(errors,'no_offline_smoke_commands','release-manifest.json')
    return results


def verify(root, manifest_path, run_offline=False, python=None, forbidden_workspace=None):
    root=Path(root).resolve();manifest_path=Path(manifest_path).resolve()
    manifest=load(manifest_path);errors=[];warnings=[]
    manifest_text=manifest_path.read_text(encoding='utf-8')
    for name,pattern in SECRET_PATTERNS.items():
        for match in pattern.finditer(manifest_text):
            issue(errors,'credential_pattern',manifest_path.name,{'pattern':name,'line':manifest_text.count('\n',0,match.start())+1})
    if LOCAL_HOME.search(manifest_text):
        issue(errors,'original_home_absolute_path',manifest_path.name)
    entries=manifest.get('files',[])
    if isinstance(entries,dict):
        entries=[{'path':p,**({'sha256':v} if isinstance(v,str) else v)} for p,v in entries.items()]
    files={}
    public_literals={x['path']:x for x in manifest.get('reviewed_public_source_literals',[]) if isinstance(x,dict) and x.get('path')}
    for entry in entries:
        relative=entry.get('path')
        try:p=within(root,relative)
        except (ValueError,TypeError):
            issue(errors,'unsafe_manifest_path',str(relative));continue
        if relative in files:
            issue(errors,'duplicate_manifest_path',relative);continue
        files[relative]=entry
        has_symlink=any((root/Path(*Path(relative).parts[:i])).is_symlink() for i in range(1,len(Path(relative).parts)+1))
        if not p.is_file() or has_symlink:
            issue(errors,'missing_or_symlinked_file',relative);continue
        if sha(p)!=entry.get('sha256'):
            issue(errors,'file_sha256_mismatch',relative)
        if any(x in p.parts for x in ['.venv','__pycache__','.git']) or p.suffix=='.pyc' or p.name in {'.env','ledger.json'}:
            issue(errors,'private_or_runtime_state_in_release',relative)
        if p.suffix.lower() in MATERIAL_SUFFIXES and entry.get('role')!='synthetic_fixture':
            issue(errors,'material_not_declared_synthetic',relative)
        if p.suffix.lower() in WEIGHT_SUFFIXES:
            model=entry.get('model_provenance') or {}
            if entry.get('role')!='official_model' or not all(model.get(k) for k in ['source_url','license','redistribution_basis']):
                issue(errors,'model_provenance_incomplete',relative)
        declared_text=p.suffix.lower() in TEXT_SUFFIXES
        if declared_text or (p.stat().st_size<4*1024*1024 and p.suffix.lower() not in WEIGHT_SUFFIXES):
            try:text=p.read_text(encoding='utf-8-sig')
            except UnicodeError:
                if declared_text:issue(errors,'non_utf8_text_member',relative)
                continue
            for name,pattern in SECRET_PATTERNS.items():
                for match in pattern.finditer(text):
                    issue(errors,'credential_pattern',relative,{'pattern':name,'line':text.count('\n',0,match.start())+1})
            for match in LOCAL_HOME.finditer(text):
                issue(errors,'original_home_absolute_path',relative,{'line':text.count('\n',0,match.start())+1})
            if LEGACY_PATH.search(text):
                issue(warnings,'legacy_absolute_path_requires_runtime_mapping',relative)
            if any(token in text for token in PRIVATE_TOKENS):
                proof=public_literals.get(relative,{})
                if proof.get('sha256')==sha(p) and proof.get('public_commit') and proof.get('public_blob_sha'):
                    issue(warnings,'byte_bound_preexisting_public_source_literal',relative,
                          {'public_commit':proof['public_commit'],'public_blob_sha':proof['public_blob_sha']})
                else:
                    issue(errors,'original_material_text_in_public_member',relative)
    if not files:
        issue(errors,'empty_release_manifest',manifest_path.name)
    # Finder may create these after a clean extraction. They are not package
    # members: archive creation still uses the manifest's exact member list.
    actual={p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file() and p.resolve()!=manifest_path and '__pycache__' not in p.parts and '.git' not in p.parts
            and p.name!='.DS_Store' and not p.name.startswith('._')}
    for unlisted in sorted(actual-set(files)):
        issue(errors,'unmanifested_file',unlisted)
    roots=[]
    for p in manifest.get('static_import_roots',manifest.get('python_import_roots',['.'])):
        try:r=within(root,p)
        except ValueError:
            issue(errors,'unsafe_import_root',p);continue
        if not r.is_dir():issue(errors,'missing_import_root',p)
        else:roots.append(r)
    archival={path for path,entry in files.items() if entry.get('role')=='archival_source'}
    count=inspect_python(root,files,roots,set(manifest.get('external_imports',[])),errors,warnings,archival,manifest.get('inactive_import_exceptions',[]))
    for module in manifest.get('dynamic_local_modules',[]):
        if not module_exists(root,roots,module):issue(errors,'missing_dynamic_module',module)
    smokes=run_smokes(root,manifest,python or sys.executable,errors,forbidden_workspace) if run_offline and not errors else []
    return {'schema':'public-OCR-release-independent-verification:1.0','created_UTC':datetime.now(timezone.utc).isoformat(),
            'status':'pass_declared_scope' if not errors else 'fail','files_manifested':len(files),'python_sources_compiled':count,
            'source_import_closure_checked':True,'errors':errors,'warnings':warnings,'offline_smoke_results':smokes,
            'archival_source_files_excluded_from_active_import_closure':len(archival),
            'manifest_sha256':sha(manifest_path),'full_live_cold167_rerun':False,'OCR_accuracy_verified_by_this_check':False,
            'new_paid_API_calls':0,'recognition_quality_or_business_acceptance_claimed':False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',required=True);p.add_argument('--manifest');p.add_argument('--run-smoke',action='store_true')
    p.add_argument('--python',default=sys.executable);p.add_argument('--report')
    p.add_argument('--forbid-workspace',help='Original development workspace whose data/code must not be read by public smoke tests')
    a=p.parse_args();r=verify(a.root,a.manifest or Path(a.root)/'release-manifest.json',a.run_smoke,a.python,a.forbid_workspace)
    if a.report:
        report=Path(a.report);report.parent.mkdir(parents=True,exist_ok=True);report.write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(r,ensure_ascii=False,indent=2));raise SystemExit(0 if r['status'].startswith('pass') else 1)


if __name__=='__main__':
    main()
