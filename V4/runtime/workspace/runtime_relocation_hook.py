"""Data-only benchmark overlay; executable Python always comes from this release.

Input bytes and their hashes are not rewritten. Historical JSON path values are
resolved in memory; a relocated source root is never an import fallback.
"""
from __future__ import annotations
import importlib.abc
import importlib.machinery
import json
import os
from pathlib import Path
import sys

CODE={'ocr_suite','experiments','repo','repo_fixed','tests'}
HELPERS={'prepare_pipeline_cache.py','v1_v2_runner.py','supplemental_adapter.py','collect_baidu.py'}


def install():
    if getattr(json,'_release_relocation_installed',False) or not os.environ.get('OCR_REPRO_BENCHMARK'):
        return
    workspace=Path(__file__).resolve().parent
    package=workspace.parents[1]
    data=Path(os.environ['OCR_REPRO_BENCHMARK']).resolve()
    original=Path(os.environ.get('OCR_REPRO_ORIGINAL_ROOT',str(data)))
    runtime=json.loads(Path(os.environ['OCR_REPRO_LOCAL_RUNTIME']).read_text())
    mapping_file=data/'replay_source_map.json'
    external=json.loads(mapping_file.read_text()).get('external_paths',{}) if mapping_file.exists() else {}
    if os.environ.get('OCR_REPRO_EXTERNAL_MAP'):
        external.update(json.loads(Path(os.environ['OCR_REPRO_EXTERNAL_MAP']).read_text()).get('external_paths',{}))
    original_loads,original_load=json.loads,json.load

    def path(value):
        if not isinstance(value,str) or not value.startswith('/'):
            return value
        p=Path(value)
        if p.is_relative_to(package) or p.is_relative_to(Path(os.environ['OCR_REPRO_OUTPUT'])):
            return value
        if value in external:
            return str(data/external[value])
        if p.is_relative_to(original):
            relative=p.relative_to(original)
            if relative.parts and relative.parts[0] in CODE:
                return str(workspace/relative)
            if relative.parts and relative.parts[0]=='test_run' and relative.name in HELPERS:
                return str(workspace/relative)
            return str(data/relative)
        return value

    def relocate(value):
        if isinstance(value,str):return path(value)
        if isinstance(value,list):return [relocate(v) for v in value]
        if isinstance(value,dict):
            if {'dependency_path','model_protocol'}<=set(value):
                return {**{k:relocate(v) for k,v in value.items()},
                        **{k:runtime[k] for k in ['dependency_path','model_protocol','model_protocol_sha256']}}
            return {path(k):relocate(v) for k,v in value.items()}
        return value

    def loads(*a,**k):return relocate(original_loads(*a,**k))
    def load(*a,**k):return relocate(original_load(*a,**k))
    json.loads,json.load=loads,load
    json._release_relocation_installed=True

    class Root:
        def __truediv__(self,value):
            p=Path(value)
            if p.parts and p.parts[0] in CODE:return workspace/p
            if p.parts and p.parts[0]=='test_run' and p.name in HELPERS:return workspace/p
            return data/p
        def __str__(self):return str(workspace)
        def __fspath__(self):return str(workspace)
        def resolve(self):return workspace

    def constants(value):
        if isinstance(value,Path) and value.is_relative_to(workspace):
            relative=value.relative_to(workspace)
            if relative.parts and relative.parts[0] not in CODE and not (relative.parts[0]=='test_run' and value.name in HELPERS):
                return data/relative
        if isinstance(value,list):return [constants(v) for v in value]
        if isinstance(value,tuple):return tuple(constants(v) for v in value)
        if isinstance(value,dict):return {k:constants(v) for k,v in value.items()}
        return value

    def patch(module):
        for name,value in list(vars(module).items()):
            if name=='ROOT':
                module.ROOT=Root()
            elif not name.startswith('__') and isinstance(value,(Path,dict,list,tuple)):
                setattr(module,name,constants(value))
        if module.__name__.endswith('rapid_hybrid.run') or module.__name__ in {'fresh_runtime_base'}:
            module.RUNTIME={k:runtime[k] for k in ['dependency_path','model_protocol','model_protocol_sha256']}
        if module.__name__=='ocr_suite.core.engine':
            fn=module.prepare_modules
            module.prepare_modules=lambda _root:fn(workspace/'repo_fixed')
        if module.__name__=='ocr_suite.core.scheduler':
            fn=module.source_audit
            module.source_audit=lambda _root:fn(workspace/'repo_fixed')
        if hasattr(module,'AUDIT_CODE') and module.__name__.endswith('runtime_fallback'):
            module.AUDIT_CODE += '\nimport runtime_relocation_hook\nruntime_relocation_hook.install()\n'
        if hasattr(module,'module') and module.__name__.endswith('runtime_selector'):
            fn=module.module
            def wrapped(p,name):
                result=fn(p,name);patch(result)
                if name=='fresh_runtime_base':result.RUNTIME={k:runtime[k] for k in ['dependency_path','model_protocol','model_protocol_sha256']}
                return result
            module.module=wrapped

    class Loader:
        def __init__(self,inner):self.inner=inner
        def __getattr__(self,name):return getattr(self.inner,name)
        def create_module(self,spec):return self.inner.create_module(spec) if hasattr(self.inner,'create_module') else None
        def exec_module(self,module):self.inner.exec_module(module);patch(module)
    class Finder(importlib.abc.MetaPathFinder):
        def find_spec(self,fullname,path=None,target=None):
            if fullname!='ocr_suite' and not fullname.startswith(('ocr_suite.','experiments.')):return None
            spec=importlib.machinery.PathFinder.find_spec(fullname,path)
            if spec and spec.loader and hasattr(spec.loader,'exec_module'):spec.loader=Loader(spec.loader)
            return spec
    sys.meta_path.insert(0,Finder())
    for module in list(sys.modules.values()):
        if module and (module.__name__.startswith(('ocr_suite.','experiments.'))):patch(module)

