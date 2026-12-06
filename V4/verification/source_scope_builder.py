#!/usr/bin/env python3
"""Suggest active vs archival source scope without modifying import paths."""
import argparse
import ast
import json
from pathlib import Path


def build(root):
    root=Path(root).resolve();w='runtime/workspace/';v=w+'repo_fixed/V2/路线代码'
    roots=['.','environment','environment/vendor',w.rstrip('/'),w+'test_run',v,v+'/src',v+'/scripts',
        *[v+'/rules/'+x for x in ['baseline_c','round3','round5','round5_method6','v2','v3']],
        w+'repo/src',w+'repo/scripts',w+'repo_fixed/src',w+'repo_fixed/scripts',
        w+'repo_fixed/V2/工程/output/博凯_清零/工具',
        w+'repo_fixed/V2/工程/output/盲测_版面约束/版面分析优化计划/试算/第5轮/综合测试_2776d4b',
        w+'experiments/v2_cost_round7/apple_vision']
    roots=[x for x in roots if (root/x).is_dir()];bases=[root/x for x in roots]
    allpy=set()
    for p in root.rglob('*.py'):
        relative=p.relative_to(root)
        if any(x in relative.parts for x in ['.venv','.runtime','validation','__pycache__','.git']) or p.is_symlink():continue
        if not p.resolve().is_relative_to(root):continue
        allpy.add(p.resolve())
    seeds={p for p in allpy if (p.is_relative_to(root/'runtime') and not p.is_relative_to(root/w))
           or any(p.is_relative_to(root/x) for x in ['cloud','verification']) or p.parent==root/'environment'}
    for prefix in [w+'ocr_suite',v+'/src',v+'/pipeline',*[v+'/rules/'+n for n in ['baseline_c','round3','round5','round5_method6','v2','v3']]]:
        seeds|={p for p in allpy if p.is_relative_to(root/prefix)}
    seeds|={p for p in allpy if p.parent==root/(w+'test_run')}
    rr=root/(w+'experiments/v2_cost_round7/rapid_hybrid')
    seeds|={p for p in allpy if p.parent==rr and (p.name.startswith(('runtime_','rescue_')) or p.name in ['run.py','paid_support.py','source_frame_guard.py'])}
    dynamic=[w+'experiments/v2_cost_round7/rotation_rescue.py',
        w+'experiments/v2_cost_round7/apple_vision/fresh_rescue_Vision.py',
        w+'experiments/v2_cost_round7/apple_vision/raw_B_geometry.py',
        w+'experiments/v2_cost_round7/apple_vision/raw_B_geometry_stats.py',w+'repo_fixed/V2/复跑_第三版.py']
    seeds|={(root/p).resolve() for p in dynamic if (root/p).is_file()}

    def resolve(owner,name):
        rel=Path(*name.split('.'))
        for base in [owner.parent,*bases]:
            q=base/rel
            if q.with_suffix('.py').is_file():return [q.with_suffix('.py').resolve()]
            if (q/'__init__.py').is_file():return [(q/'__init__.py').resolve()]
            if q.is_dir():return []
        return []

    active=set();pending=list(seeds)
    while pending:
        p=pending.pop()
        if p in active or p not in allpy:continue
        active.add(p)
        try:tree=ast.parse(p.read_text(encoding='utf-8-sig'))
        except (UnicodeError,SyntaxError):continue
        for node in ast.walk(tree):
            targets=[]
            if isinstance(node,ast.Import):targets=[a.name for a in node.names]
            elif isinstance(node,ast.ImportFrom):
                if node.level:
                    base=p.parent
                    for _ in range(node.level-1):base=base.parent
                    q=base/Path(*(node.module or '').split('.'))
                    deps=[q.with_suffix('.py')] if q.with_suffix('.py').is_file() else [q/'__init__.py'] if (q/'__init__.py').is_file() else []
                    for alias in node.names:
                        z=q/alias.name
                        if z.with_suffix('.py').is_file():deps.append(z.with_suffix('.py'))
                    pending += [x.resolve() for x in deps]
                    continue
                if node.module:
                    targets=[node.module,*[node.module+'.'+a.name for a in node.names]]
            for target in targets:pending+=resolve(p,target)
    roles={}
    for p in allpy:
        relative=p.relative_to(root).as_posix()
        if p.is_relative_to(root/'environment/vendor'):
            optional='/inference_engine/' in relative and any('/'+x+'/' in relative for x in ['pytorch','openvino','tensorrt','mnn','paddle'])
            roles[relative]='archival_source' if optional else 'code'
        else:roles[relative]='code' if p in active else 'archival_source'
    return {'schema':'recommended-active-source-scope:1.0','python_import_roots':['.'],'static_import_roots':roots,
        'scope_basis':'Executable entry files, whole core ocr_suite, frozen V2 src/pipeline/selected rule directories, exact R7 selector/rescue/geometry dynamic aliases, then recursively resolved static local imports. No arbitrary Python-parent path injection.',
        'dynamic_alias_seed_files':dynamic,'file_roles':roles,
        'active_code_python_files':sum(x=='code' for x in roles.values()),'archival_python_files':sum(x=='archival_source' for x in roles.values()),
        'archival_reason':'Historical reports, retired standalone commands and unselected inference backends retain SHA/security/syntax checks; individual CLI or optional dependencies are not claimed ready.',
        'does_not_allow_missing_active_local_imports':True,'source_role_map_requires_final_independent_import_closure_check':True}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path)
    a=p.parse_args();result=build(a.root);out=a.out or a.root/'verification/source_scope.json'
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:result[k] for k in ['active_code_python_files','archival_python_files']}))
