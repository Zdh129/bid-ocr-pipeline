"""Freeze and package the accepted1.2 code/evidence and portable167 bundle.

This script is prepared ahead of promotion. Do not execute ``package`` until
root confirms the promoted code/public bundle are stable. It never changes
production/staging code, source data, release status or the overall goal.
"""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'outputs/ocr_cost_round6_20261125'
CODE_NAME='第六轮降本_1.2代码与验收_20261125.zip'
DATA_NAME='识别套件1.2_167页交接包_20261125.zip'
SOURCE_SUFFIX={'.py','.json','.md','.yaml','.yml','.toml','.txt','.cfg','.ini','.csv'}
REPORT_SUFFIX={'.json','.txt','.md','.log','.png','.py'}
DENY_DIRS={'.git','.venv','venv','__pycache__','node_modules','.cache','model_weights','weights','local_models','deps','_build'}
DENY_SUFFIX={'.pyc','.pyo','.key','.pem','.p12','.pfx','.onnx','.pth','.pt','.tflite','.ckpt','.safetensors','.pkl','.pickle','.npz','.bin'}
DENY_NAMES={'.env','credentials.json','credentials.txt','secrets.json','secret.json','token.json','百度ocr识别.txt'}
PORTABILITY='''识别套件1.2：167页便携交接包

在解压目录使用标准库读取：
  from suite_reader import iter_pages
  pages = list(iter_pages('suite_index.json'))

本包包含正式bundle全树（排除_build临时构建目录）、167页正文/印章/表格、48份源文件身份、原页号、规范化图片、本地辅助12页、证据图及335个实际物理请求清单。全部页面仍需按人工状态核准；未生成最终标书页码。
335请求的冻结API冷价合计19.93元，包含实际拼图探测及整单回退；没有热缓存/免费额度/预付扣减。原PDF/API实际回执绝对路径仅作追溯引用，不是便携读取依赖。
已有评分仅为旧37/开发3/此前保留2页模型银标回归，人工金标0，不能据此宣称全部167页真实准确率。F09P7新增QR回、F10P13可→回仍有QR残留；F07P12周浪第二草写字未获人工确认。
本交接包不含原始数据输入、云密钥或本地模型权重，不负责最终DOCX/PDF/V8标书验收。
'''
CODE_README='''识别套件1.2代码与验收

代码包括ocr_suite自包含运行时、冻结repo_fixed识别算法源码、显式configs、pyproject和本轮验收/失败证据及源审附录。
入口：python -B -m ocr_suite run --config configs/ocr_suite_167_round6.json --output <fresh_output>
当前167页新policy为v2_optimized_1_2，必须使用fresh output；旧round4无policy配置保留legacy路径。

本代码包的“自包含”指运行时不导入experiments或历史预测作为识别输入。原始材料、prepared请求文件、真实回执/账本、拼图计划与映射、源图几何缓存、依赖环境及当前配置的本地CPU辅助模型仍是显式外部输入；这些数据/模型权重不在代码包内。
本轮35原图主识别和2原图补读是动态实际状态选择的结果，不是硬编码页面名单。报告保留费用/银标范围/源审残留，不作全167人工准确率保证。
'''


def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def bytes_sha(value):return hashlib.sha256(value).hexdigest()
def write_new(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2);stream.write('\n')


def safe(path):
    path=Path(path)
    return path.is_file() and not path.is_symlink() and not any(p.lower() in DENY_DIRS for p in path.parts) and path.suffix.lower() not in DENY_SUFFIX and path.name.lower() not in DENY_NAMES and not path.name.lower().startswith('.env') and '百度ocr识别' not in path.name.lower()


def trees(root,prefix,suffixes,files):
    root=Path(root).resolve()
    if not root.is_dir():raise ValueError('Missing explicitly configured source tree: '+str(root))
    for path in sorted(root.rglob('*')):
        if safe(path) and (suffixes is None or path.suffix.lower() in suffixes):
            name=str(Path(prefix)/path.relative_to(root))
            if name in files:raise ValueError('Duplicate archive name: '+name)
            files[name]=path


def check_zip_name(name):
    p=Path(name)
    if p.is_absolute() or '..' in p.parts or '\\' in name:raise ValueError('Unsafe archive path')


def expected_records(spec):
    """Reference text/seal and source metadata come from formal recognition inputs."""
    out={}
    for c in spec['cohorts']:
        predictions=read(c['prediction'])['pages'];manifest_path=Path(c['manifest']);rows=read(manifest_path)
        if {r['page_id'] for r in rows}!=set(predictions):raise ValueError('Formal manifest/prediction scope differs')
        for row in rows:
            pid=row['page_id'];source=Path(row['source_path'])
            if not source.is_absolute():source=manifest_path.parent/source
            digest=row.get('source_sha256') or sha(source)
            if source.is_file() and sha(source)!=digest:raise ValueError('Original source SHA changed')
            if pid in out:raise ValueError('Duplicate page identity')
            out[pid]={'text':predictions[pid]['text'],'seal':predictions[pid].get('seal',''),
                'source_sha256':digest,'source_page_number':row.get('original_page_number',row['page_number']),
                'canonical_image_sha256':row['raster_sha256']}
    if len(out)!=167 or len({r['source_sha256'] for r in out.values()})!=48:raise ValueError('Expected full167/48 scope')
    return out


def expected_physical_keys(spec):
    keys=set()
    for c in spec['cohorts']:
        schedule=read(Path(c['prediction']).parent/'request_schedule.json')
        keys.update(schedule['request_key_sha256s'])
    if len(keys)!=335:raise ValueError('Formal physical union is not335')
    return sorted(keys)


def plan(spec_path,output):
    spec_path=Path(spec_path).resolve();spec=read(spec_path);public=Path(spec['public_run']).resolve();bundle=Path(spec['bundle']).resolve()
    if bundle!=public/'bundle':raise ValueError('Data archive must use the formal public run bundle')
    suite=read(public/'suite_report.json')
    if suite['status']!='passed' or suite['software_version']!='1.2.0' or suite['page_count']!=167 or suite['physical_identity_count']!=335 or suite['cold_API_list_price_CNY']!=19.93 or suite['new_API_calls']!=0:raise ValueError('Formal public1.2 full167 is not passed')
    evidence_paths=[]
    for item in spec['passed_evidence']:
        file=item['path'] if isinstance(item,dict) else item
        required=item.get('required_status','passed') if isinstance(item,dict) else 'passed'
        value=read(file)
        if value.get('status')!=required:raise ValueError('A required final acceptance is not passed: '+file)
        evidence_paths.append(file)
    files={};trees(spec['code_root'],'ocr_suite',SOURCE_SUFFIX,files);trees(spec['frozen_source_root'],'repo_fixed',SOURCE_SUFFIX,files)
    trees(spec['configs_root'],'configs',SOURCE_SUFFIX,files)
    pyproject=Path(spec['pyproject']).resolve()
    if not safe(pyproject):raise ValueError('Missing safe pyproject')
    files['pyproject.toml']=pyproject
    source_manifest=read(Path(spec['code_root'])/'core/source_manifest.json')['source_sha256']
    for relative,digest in source_manifest.items():
        archive_name=str(Path('repo_fixed')/relative)
        if archive_name not in files or sha(files[archive_name])!=digest:raise ValueError('Required frozen recognition source omitted or changed: '+relative)
    for item in spec.get('wheel_files',[]):
        path=Path(item).resolve()
        if not safe(path) or path.suffix!='.whl':raise ValueError('Only explicit wheel artifacts allowed')
        with zipfile.ZipFile(path) as wheel:
            if wheel.testzip() is not None:raise ValueError('Wheel CRC failed')
            if any(Path(name).suffix.lower() in DENY_SUFFIX or Path(name).name.lower() in DENY_NAMES for name in wheel.namelist()):raise ValueError('Forbidden wheel member')
        files['wheel/'+path.name]=path
    for row in spec['reports_and_source_appendix']:
        path=Path(row['path']).resolve();name=row['archive_name'];check_zip_name(name)
        if not safe(path) or path.suffix.lower() not in REPORT_SUFFIX:raise ValueError('Report not in explicit safe whitelist: '+str(path))
        if name in files:raise ValueError('Duplicate archive entry')
        files[name]=path
    files['release_tools/package.py']=Path(__file__).resolve()
    # Code copied to production must equal the Python used by the public run.
    frozen=read(public/'input_code_freeze.json');public_code=Path(spec['public_code_root']).resolve();code_root=Path(spec['code_root']).resolve();checked=[]
    for path,digest in frozen.items():
        p=Path(path)
        if p.is_relative_to(public_code):
            target=code_root/p.relative_to(public_code)
            if sha(p)!=digest or sha(target)!=digest:raise ValueError('Promoted code differs from public CLI frozen code: '+str(target))
            checked.append(str(target))
    if not checked:raise ValueError('No public CLI code identity match')
    data={};trees(bundle,'',None,data)
    for name in data:check_zip_name(name)
    expected=expected_records(spec);physical=expected_physical_keys(spec)
    # Non-runtime evidence/known failures are kept separate from the exact bundle.
    pinned={str(path):sha(path) for path in set(files.values())|set(data.values())|{spec_path,public/'suite_report.json',public/'input_code_freeze.json'}}
    for path in evidence_paths:pinned[str(Path(path).resolve())]=sha(path)
    for c in spec['cohorts']:
        for key in ('prediction','manifest'):pinned[str(Path(c[key]).resolve())]=sha(c[key])
        schedule=Path(c['prediction']).parent/'request_schedule.json';pinned[str(schedule.resolve())]=sha(schedule)
    value={'status':'planned_only_waiting_root_stable_prod_confirmation','prepared_utc':datetime.now(timezone.utc).isoformat(),'spec':str(spec_path),
        'pinned_input_sha256':pinned,'code_archive_files':{n:str(p) for n,p in sorted(files.items())},'data_archive_files':{n:str(p) for n,p in sorted(data.items())},
        'code_virtual_files':{'EXTERNAL_INPUTS_AND_ENTRY.txt':CODE_README},'data_virtual_files':{'PORTABILITY.txt':PORTABILITY},
        'formal_expected_records':expected,'formal_physical_request_keys':physical,'formal_suite':suite,'code_files_equal_public_frozen_files':checked,
        'code_archive_name':CODE_NAME,'data_archive_name':DATA_NAME,'no_credentials_or_weights':True,'goal_status_changed':False}
    value['wheel_files']=spec.get('wheel_files',[])
    value['required_frozen_recognition_source_files']=len(source_manifest)
    write_new(output,value);print(json.dumps({'plan':str(output),'sha256':sha(output),'code_files':len(files),'data_files':len(data)},ensure_ascii=False))


PORTABLE_PROGRAM=r'''
import builtins,hashlib,importlib.util,io,json,pathlib,socket,sys
root=pathlib.Path(sys.argv[1]).resolve();expectation=json.loads(pathlib.Path(sys.argv[2]).read_text());expected=expectation['pages'];external=[]
spec=importlib.util.spec_from_file_location('portable_suite_reader',root/'suite_reader.py');reader=importlib.util.module_from_spec(spec);spec.loader.exec_module(reader)
old_open,old_io=builtins.open,io.open
def check(path,mode='r'):
 if isinstance(path,(str,bytes,pathlib.Path)) and not any(c in str(mode) for c in 'wax+'):
  p=pathlib.Path(path).resolve()
  if not p.is_relative_to(root):external.append(str(p));raise RuntimeError('Portable reader opened an external file: '+str(p))
def op(file,mode='r',*a,**k):check(file,mode);return old_open(file,mode,*a,**k)
def ip(file,mode='r',*a,**k):check(file,mode);return old_io(file,mode,*a,**k)
builtins.open,io.open=op,ip
socket.socket=lambda *a,**k:(_ for _ in ()).throw(RuntimeError('No network allowed'))
records=list(reader.iter_pages(root/'suite_index.json'));seen=set();sources=set();actual_original=0;actual_cov=0;local=0
for r in records:
 pid=r['page_id'];e=expected[pid]
 if pid in seen:raise ValueError('Duplicate portable page')
 seen.add(pid);sources.add(r['source_sha256'])
 assert r['final_text']==e['text'] and r['seal_text']==e['seal'],pid
 assert r['source_sha256']==e['source_sha256'],pid
 assert r['source_page']['source_page_number']==e['source_page_number'],pid
 assert r['canonical_image']['sha256']==e['canonical_image_sha256'],pid
 assert hashlib.sha256(r['final_text'].encode()).hexdigest()==r['final_text_sha256'],pid
assert len(records)==167 and len(sources)==48 and seen==set(expected)
paid=json.loads((root/'physical_request_manifest.json').read_text());assert paid['physical_identity_count']==335
assert len(paid['requests'])==335 and sum(x['cold_list_price_fen'] for x in paid['requests'])==1993
assert {r['key'] for r in paid['requests']}==set(expectation['physical_keys'])
print(json.dumps({'pages':len(records),'source_files':len(sources),'text_seal_source_page_and_hash_exact':True,'physical_identity_count':335,'cold_API_CNY':19.93,'external_reads':external,'stdlib_only':True}))
'''


def portable_check(bundle,expected,scratch,physical_keys):
    expected_file=Path(scratch)/'expected.json';expected_file.write_text(json.dumps({'pages':expected,'physical_keys':physical_keys},ensure_ascii=False),encoding='utf-8')
    p=subprocess.run([sys.executable,'-I','-S','-B','-c',PORTABLE_PROGRAM,str(Path(bundle).resolve()),str(expected_file.resolve())],capture_output=True,text=True,cwd=scratch)
    if p.returncode:raise ValueError('Stdlib portable verification failed: '+p.stderr[-4000:])
    return json.loads(p.stdout)


def package(plan_path,out):
    plan_path=Path(plan_path).resolve();value=read(plan_path);out=Path(out).resolve()
    if not out.is_relative_to(OUT.resolve()):raise ValueError('Write only inside the round6 deliverable output')
    for path,digest in value['pinned_input_sha256'].items():
        if sha(path)!=digest:raise ValueError('Stable packaging input changed: '+path)
    out.mkdir(parents=True,exist_ok=True);paths=[];all_manifests={}
    for kind in ('code','data'):
        target=out/value[kind+'_archive_name']
        if target.exists():raise ValueError('Never overwrite an earlier package')
        manifest={};files=value[kind+'_archive_files'];virtual=value[kind+'_virtual_files']
        for name,path in files.items():
            check_zip_name(name)
            if not safe(path):raise ValueError('Frozen selection no longer safe')
            manifest[name]=sha(path)
        for name,text in virtual.items():check_zip_name(name);manifest[name]=bytes_sha(text.encode())
        with zipfile.ZipFile(target,'x',zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
            for name,path in files.items():archive.write(path,name)
            for name,text in virtual.items():archive.writestr(name,text)
        with zipfile.ZipFile(target) as archive:
            if archive.testzip() is not None:raise ValueError('ZIP CRC failure')
            if set(archive.namelist())!=set(manifest):raise ValueError('Archive manifest path mismatch')
            for name,digest in manifest.items():
                if bytes_sha(archive.read(name))!=digest:raise ValueError('ZIP payload differs from frozen file: '+name)
        all_manifests[kind]={'archive':str(target),'files_sha256':manifest};paths.append(target)
    with tempfile.TemporaryDirectory(prefix='_round6_zip_verify_',dir=out) as tmp:
        scratch=Path(tmp);unpacked=scratch/'relocated_bundle';unpacked.mkdir()
        with zipfile.ZipFile(paths[1]) as archive:
            for name in archive.namelist():check_zip_name(name)
            archive.extractall(unpacked)
        portable=portable_check(unpacked,value['formal_expected_records'],scratch,value['formal_physical_request_keys'])
    for path,digest in value['pinned_input_sha256'].items():
        if sha(path)!=digest:raise ValueError('Code/data changed during ZIP creation: '+path)
    manifest_path=out/'archive_file_manifests.json';write_new(manifest_path,all_manifests)
    for wheel in value.get('wheel_files',[]):
        src=Path(wheel);dst=out/src.name
        if dst.exists():raise ValueError('Do not overwrite standalone wheel')
        shutil.copyfile(src,dst)
        if sha(src)!=sha(dst):raise ValueError('Standalone wheel copy mismatch')
        paths.append(dst)
    result={'status':'packaged_and_stdlib_readback_passed','plan':{'path':str(plan_path),'sha256':sha(plan_path)},'artifacts':[{'path':str(p),'sha256':sha(p),'bytes':p.stat().st_size} for p in paths],
        'per_file_manifest':{'path':str(manifest_path),'sha256':sha(manifest_path)},'zip_testzip_passed':True,'all_archive_files_sha256_verified':True,
        'relocated_portable_readback':portable,'goal_status_changed':False,'new_API_calls':0,'actual_provider_invoice_verified':False}
    write_new(out/'artifact_manifest.json',result);print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=('plan','package'));p.add_argument('--spec');p.add_argument('--plan',required=True);p.add_argument('--out',default=str(OUT));a=p.parse_args()
    if a.action=='plan':
        if not a.spec:raise ValueError('--spec required')
        plan(a.spec,a.plan)
    else:package(a.plan,a.out)
