"""Adversarial release-verifier checks; generated fixtures only, no API calls."""
import importlib.util
import hashlib
import json
from pathlib import Path
import sys
import tempfile

spec=importlib.util.spec_from_file_location('verify_release',Path(__file__).with_name('verify_release.py'))
V=importlib.util.module_from_spec(spec);spec.loader.exec_module(V)


def fixture(base,source='import json\nprint(json.dumps({"synthetic":True}))\n',extra=None):
    root=Path(base)/'package';root.mkdir()
    (root/'main.py').write_text(source,encoding='utf-8')
    for name,body in (extra or {}).items():
        p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(body)
    manifest={'files':[{'path':p.relative_to(root).as_posix(),'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'role':'code'} for p in root.rglob('*') if p.is_file()],
              'python_import_roots':['.'],'external_imports':[],
              'offline_checks':[{'name':'generated-only-smoke','argv':['python','main.py'],'network':'forbidden'}]}
    path=root/'release-manifest.json';path.write_text(json.dumps(manifest))
    return root,path,manifest


def main():
    results=[]
    def run_case(name,source=None,extra=None,modify=None,expect=None,smoke=False):
        with tempfile.TemporaryDirectory(prefix='verify-selftest-') as d:
            kw={} if source is None else {'source':source}
            root,path,m=fixture(d,extra=extra,**kw)
            if modify:modify(root,path,m)
            result=V.verify(root,path,smoke,sys.executable)
            codes={r['code'] for r in result['errors']}
            if expect is None:assert not codes,(name,codes)
            else:assert expect in codes,(name,codes)
            results.append({'name':name,'pass':True})
    run_case('clean_import_and_smoke',smoke=True)
    run_case('tampered_member',modify=lambda r,p,m:(r/'main.py').write_text('pass\n'),expect='file_sha256_mismatch')
    def finder_metadata(r,p,m):
        (r/'.DS_Store').write_bytes(b'Finder metadata')
        (r/'._main.py').write_bytes(b'AppleDouble metadata')
    run_case('unmanifested_finder_metadata_only',modify=finder_metadata)
    run_case('other_unmanifested_file_still_rejected',modify=lambda r,p,m:(r/'unexpected.txt').write_text('unknown'),expect='unmanifested_file')
    run_case('missing_dependency',source='import absent_release_runtime_dependency\n',expect='undeclared_external_or_missing_import')
    original_path='/'+'Users'+'/example_user/private/file.json'
    run_case('old_home_dependency',source='from pathlib import Path\nx=Path('+repr(original_path)+')\n',expect='original_home_absolute_path')
    token='ghp_'+'A'*32
    run_case('credential_detection_without_echo',source='x='+repr(token)+'\n',expect='credential_pattern')
    key_header='-----BEGIN '+'PRIVATE KEY-----\n'
    run_case('credential_detection_unknown_extension',extra={'accidental.pem':key_header.encode()},expect='credential_pattern')
    run_case('real_material_extension_requires_synthetic_role',extra={'source.pdf':b'%PDF-generated-fixture'},expect='material_not_declared_synthetic')
    def traversal(r,p,m):
        m['files'].append({'path':'../outside.py','sha256':'0'*64,'role':'code'});p.write_text(json.dumps(m))
    run_case('path_traversal',modify=traversal,expect='unsafe_manifest_path')
    run_case('network_guard',source='import socket\ntry:\n socket.create_connection(("127.0.0.1",9))\nexcept RuntimeError:\n print("guarded")\nelse:\n raise AssertionError("network not denied")\n',smoke=True)
    run_case('old_workspace_read_guard',source='import os\nfrom pathlib import Path\ntry:\n (Path(os.environ["RELEASE_FORBIDDEN_WORKSPACE"])/"forbidden-fixture").read_text()\nexcept RuntimeError:\n print("guarded")\nelse:\n raise AssertionError("old workspace not denied")\n',smoke=True)
    report={'status':'pass_generated_adversarial_cases','cases':results,'new_API_calls':0,'private_material_used':False}
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
