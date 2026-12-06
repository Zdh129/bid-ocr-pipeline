#!/usr/bin/env python3
"""Plan/export data-only private inputs for the Release's historical reproduce mode.

No upload, model inference, credential loading, or source-code import occurs.
The source study and its JSON bytes remain unchanged. A relocation map binds
their original absolute paths to a colleague's private asset directory.
"""
from __future__ import annotations
import argparse
from collections import deque
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil

SEEDS = [
    'test_materials/page_manifest.json',
    'test_run/pipeline_contract.json', 'test_run/request_plan.json',
    'test_run/collection/ledger.json',
    'test_run/v2_round2/new_materials/page_manifest.json',
    'test_run/v2_round2/new_materials/pipeline_contract.json',
    'test_run/v2_round2/new_materials/request_plan.json',
    'test_run/v2_round3/holdout/materials/page_manifest.json',
    'test_run/v2_round3/holdout/materials/pipeline_contract.json',
    'test_run/v2_round3/holdout/materials/request_plan.json',
    'test_run/v2_cost_round7/source_input_manifest.json',
    'test_run/v2_cost_round7/acceptance/physical_requests.json',
    'test_run/v2_cost_round7/raw_B_control_v2/candidate.jsonl',
    'test_run/v2_cost_round7/rotation_rescue_v1/protocol_before_selection.json',
    'test_run/v2_cost_round7/rapid_hybrid/protocol_before_inference.json',
] + ['test_run/v2_cost_round6/promotion_draft/public_cli_full167_v1/recognition_configs/'+name+'.json'
     for name in ('original','external','holdout')]
PORTABLE = Path('test_run/v2_cost_round7/rapid_hybrid/rescue_driver_e2e_v2/overlay/portable_bundle/artifacts')
CODE_ROOTS = {'ocr_suite','experiments','repo','repo_fixed','repo_v3_latest','tests','release_checks','build'}
CODE_SUFFIXES = {'.py','.pyc','.swift','.sh','.so','.dylib','.dll','.onnx','.whl','.zip'}
SECRET_NAMES = {'.env','.env.local','.env.production','credentials.json','credentials','token','secrets.json'}
DIRECTORY_KEYS = {'orig_scheme_a','p2_scheme_a','render_dir','raster_dir','renders_dir'}


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):
            h.update(block)
    return h.hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write(path,value):
    p=Path(path);p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')


class Planner:
    def __init__(self,workspace,run_output,max_files=20000,max_bytes=12*1024**3):
        self.root=Path(workspace).resolve();self.run=Path(run_output).resolve()
        if self.root==self.run or self.root.is_relative_to(self.run):raise ValueError('Run output must not contain the original workspace')
        self.max_files=max_files;self.max_bytes=max_bytes
        self.files={};self.queue=deque();self.parsed=set();self.missing=[];self.excluded={};self.external={}
        self.expected={};self.total=0;self.logs=[]
        self.provenance_expected={}

    def allowed(self,path):
        p=Path(path).resolve()
        if p.is_relative_to(self.run):return False
        if not p.is_relative_to(self.root):return False
        rel=p.relative_to(self.root)
        if not rel.parts or rel.parts[0] in CODE_ROOTS:return False
        if any(part.startswith('.venv') or part=='__pycache__' for part in rel.parts):return False
        if rel.parts[:4]==('test_run','v2_round3','local_models','deps'):return False
        if 'local_models' in rel.parts:return False
        if p.name in SECRET_NAMES or p.name.startswith('.env.'):return False
        if p.suffix.lower() in CODE_SUFFIXES and rel.as_posix() not in self.provenance_expected:return False
        return rel.parts[0] in {'test_run','test_materials','configs','v2_candidate','v2_integrated','v2_next'}

    def add(self,path,reason,destination=None,required=False,expected=None):
        p=Path(path).resolve()
        if p.name in SECRET_NAMES or p.name.startswith('.env.'):
            self.excluded[str(p)]='credential/config-secret file excluded'
            if required:self.missing.append({'path':str(p),'reason':reason,'error':'credential file cannot be exported'})
            return
        if not p.is_file():
            if required:self.missing.append({'path':str(p),'reason':reason,'error':'missing required file'})
            return
        if destination is None:
            if not self.allowed(p):
                self.excluded[str(p)]='code/model/environment/generated output/out-of-scope';return
            destination=p.relative_to(self.root)
        target=Path(destination)
        if target.is_absolute() or '..' in target.parts:raise ValueError('Unsafe export path')
        identity=target.as_posix()
        if identity in self.files:
            if expected:self.expected.setdefault(identity,set()).add(expected)
            return
        if len(self.files)>=self.max_files or self.total+p.stat().st_size>self.max_bytes:
            raise ValueError('Private closure exceeds explicit file/byte bound; inspect selection instead of copying workspace')
        self.files[identity]={'source_path':str(p),'path':identity,'bytes':p.stat().st_size,'reasons':[reason]}
        if identity in self.provenance_expected:
            self.files[identity].update(classification='provenance_only_never_execute',runtime_executable=False)
            self.expected.setdefault(identity,set()).add(self.provenance_expected[identity])
        self.total+=p.stat().st_size
        if expected:self.expected.setdefault(identity,set()).add(expected)
        if p.suffix.lower() in {'.json','.jsonl'}:self.queue.append((identity,p))

    def source_assets(self):
        manifest=self.root/'test_run/v2_cost_round7/source_input_manifest.json'
        if not manifest.is_file():return
        for row in read(manifest).get('pages',[]):
            source=Path(row['source_path']);digest=row['source_sha256']
            if source.suffix.lower() not in {'.pdf','.doc','.docx','.png','.jpg','.jpeg','.tif','.tiff'}:
                self.missing.append({'path':str(source),'reason':'unsupported original material type; executable or credential sources never exported'});continue
            if not source.is_absolute():source=self.root/source
            if source.is_file() and sha(source)==digest:
                selected=source
            else:
                choices=[p for p in (self.root/PORTABLE).glob(digest+'.*') if p.is_file() and sha(p)==digest]
                if len(choices)!=1:
                    self.missing.append({'path':str(source),'reason':'original source exact-SHA recovery','sha256':digest});continue
                selected=choices[0]
            dest=PORTABLE/(digest+selected.suffix)
            self.add(selected,'exact original source for all167 relocatable rows',dest,required=True,expected=digest)
            self.external[str(source)]=dest.as_posix()
            image=Path(row['image_path'])
            if not image.is_absolute():image=self.root/image
            self.add(image,'canonical167 source raster',required=True,expected=row['image_sha256'])

    def producer_evidence(self):
        """Preserve source bytes referenced by conversion metadata, never import them.

        The frozen exporter computes materials/reconvert_word.py directly before
        it records metadata. A .bin alias would lose that existence check. Only
        a current handoff's explicit SHA-bound conversion reference may permit
        this single producer basename as private, nonexecuted byte evidence.
        """
        found={};opaque={}
        for file in self.run.rglob('*.json'):
            if file.parent.name!='pages' or 'handoff' not in file.parts:continue
            try:value=read(file)
            except (ValueError,UnicodeDecodeError,OSError):continue
            if not isinstance(value,dict):continue
            handoff=value.get('handoff',value)
            refs=handoff.get('source_page',{}).get('conversion_environment_refs',[])
            for item in refs:
                if not isinstance(item,dict) or not isinstance(item.get('path'),str):continue
                # Portable bundle refs (artifacts/<SHA>) are generated outputs,
                # relative to that bundle rather than the study input root.
                # Original-source handoffs contain the absolute input refs.
                if not Path(item['path']).is_absolute():continue
                p=Path(item['path']).resolve();digest=item.get('sha256')
                if p.is_relative_to(self.run):continue
                if not p.is_relative_to(self.root) or not isinstance(digest,str) or len(digest)!=64:continue
                rel=p.relative_to(self.root)
                if p.suffix=='.py':
                    if p.name!='reconvert_word.py' or rel.parts[0] not in {'test_materials','test_run'}:continue
                    opaque[rel.as_posix()]=digest
                elif p.suffix.lower() in CODE_SUFFIXES:continue
                if rel.as_posix() in found and found[rel.as_posix()]!=digest:raise ValueError('Conversion environment evidence SHA conflict')
                found[rel.as_posix()]=digest
        self.provenance_expected.update(opaque)
        for name,digest in found.items():self.add(self.root/name,'explicit conversion environment byte evidence; producer sources never execute',required=True,expected=digest)

    def path(self,value,owner,key='',expected=None,required=False):
        if not isinstance(value,str) or len(value)>4096 or '://' in value or any(c in value for c in '\n\r\0<>'):return
        if not (value.startswith('/') or '/' in value or value.endswith(('.json','.jsonl','.pdf','.png','.doc','.docx'))):return
        if value in self.external:return
        p=Path(value)
        options=[p] if p.is_absolute() else [owner.parent/p,self.root/p]
        p=None
        for q in options:
            try:
                if q.exists():p=q.resolve();break
            except OSError:
                continue
        if p is None:
            if required:self.missing.append({'path':value,'reason':'required physical request '+key,'owner':str(owner)})
            return
        if p.is_dir():
            if key in DIRECTORY_KEYS and self.allowed(p):
                for f in sorted(p.rglob('*')):
                    if f.is_file():self.add(f,'explicit input directory '+key)
            return
        self.add(p,'JSON file reference '+key,expected=expected,required=required)

    def references(self,value,owner,key=''):
        if isinstance(value,str):self.path(value,owner,key)
        elif isinstance(value,list):
            for v in value:self.references(v,owner,key)
        elif isinstance(value,dict):
            pairs={'path':'sha256','input_path':'input_sha256','receipt_path':'receipt_file_sha256',
                'source_path':'source_sha256','image_path':'image_sha256','raster_path':'raster_sha256'}
            for k,v in value.items():
                self.path(k,owner,'path_dictionary_key')
                expected=value.get(pairs.get(k,''))
                if isinstance(v,str) and isinstance(expected,str) and len(expected)==64:
                    strict=owner.name=='physical_requests.json' and k in {'input_path','receipt_path'}
                    self.path(v,owner,k,expected,required=strict)
                else:self.references(v,owner,k)

    def read_logs(self):
        for log in sorted(self.run.rglob('*.jsonl')):
            if not ('access' in log.name or 'open_log' in log.name):continue
            self.logs.append(str(log))
            for line in log.read_text(encoding='utf-8').splitlines():
                try:r=json.loads(line)
                except (ValueError,TypeError):continue
                path=r.get('path');mode=r.get('mode','r')
                if not path or r.get('allowed') is False or isinstance(mode,str) and any(c in mode for c in 'wax+'):continue
                if path in self.external:continue
                self.add(path,'actual historical reproduce read log')

    def plan(self):
        self.producer_evidence()
        for name in SEEDS:self.add(self.root/name,'launcher fixed seed',required=True)
        self.source_assets();self.read_logs()
        while self.queue:
            identity,path=self.queue.popleft()
            if identity in self.parsed:continue
            self.parsed.add(identity)
            # Keep the ledger byte-for-byte. Its unrelated historical experiments
            # do not become dependencies of this fixed335-key benchmark closure.
            if identity=='test_run/collection/ledger.json':continue
            try:
                values=[json.loads(l) for l in path.read_text(encoding='utf-8').splitlines() if l] if path.suffix=='.jsonl' else [read(path)]
            except (ValueError,UnicodeDecodeError):continue
            for v in values:self.references(v,path)
        for identity,row in self.files.items():
            row['sha256']=sha(row['source_path'])
            for expected in self.expected.get(identity,set()):
                if row['sha256']!=expected:self.missing.append({'path':row['source_path'],'reason':'expected source SHA differs','expected':expected,'actual':row['sha256']})
        rows=sorted(self.files.values(),key=lambda r:r['path'])
        unique={r['sha256']:r['bytes'] for r in rows}
        report=self.run/'reproduction_report.json'
        complete=report.is_file() and read(report).get('status')=='historical_benchmark_fresh_local_cached_API_reproduction_complete'
        return {'schema':'private-historical-benchmark-export-plan:1.0','created_UTC':datetime.now(timezone.utc).isoformat(),
            'original_workspace_root':str(self.root),'source_run_output':str(self.run),'source_run_completed':complete,
            'data_only_private_never_publish':True,'file_count':len(rows),'total_logical_bytes':sum(r['bytes'] for r in rows),
            'unique_content_bytes':sum(unique.values()),'missing_required':self.missing,'files':rows,
            'replay_source_map':{'original_workspace_root':str(self.root),'external_paths':self.external},
            'actual_read_logs':self.logs,'recursive_JSON_reference_files_scanned':len(self.parsed),
            'excluded_paths':self.excluded,'executable_runtime_code_models_credentials_or_venv_exported':False,
            'opaque_producer_source_evidence_count':len(self.provenance_expected),
            'producer_evidence_policy':'Only SHA-bound conversion producer sources are private immutable byte evidence; never import/execute or add private data to sys.path.',
            'ledger_policy':'Original full ledger is preserved; only benchmark335 physical receipts/input reference closure and actual run reads are exported, not all historical experiment receipts.',
            'export_eligible':complete and not self.missing,'new_paid_API_calls':0}


def export(plan,destination):
    if not plan['export_eligible']:raise ValueError('Export requires a completed source reproduction and no missing required input')
    dest=Path(destination).resolve()
    if dest.exists():raise FileExistsError('Private destination must be new; refusing overwrite')
    source=Path(plan['original_workspace_root']).resolve()
    if dest==source or dest.is_relative_to(source/'test_run') or dest.is_relative_to(source/'test_materials'):
        raise ValueError('Do not export over the original benchmark input tree')
    dest.mkdir(parents=True)
    byhash={};linked=0
    for row in plan['files']:
        src=Path(row['source_path']);target=dest/row['path']
        if sha(src)!=row['sha256']:raise ValueError('Source changed since dry-plan: '+row['path'])
        target.parent.mkdir(parents=True,exist_ok=True)
        previous=byhash.get(row['sha256'])
        if previous:
            try:os.link(previous,target);linked+=1
            except OSError:shutil.copy2(src,target)
        else:shutil.copy2(src,target);byhash[row['sha256']]=target
        if sha(target)!=row['sha256']:raise ValueError('Copied bytes differ: '+row['path'])
        if row.get('classification')=='provenance_only_never_execute':os.chmod(target,0o400)
    write(dest/'replay_source_map.json',plan['replay_source_map'])
    private={'schema':'private-historical-benchmark:1.0','private_materials_never_publish':True,
        'original_workspace_root':plan['original_workspace_root'],'files':[{k:r[k] for k in ['path','sha256','bytes','classification','runtime_executable'] if k in r} for r in plan['files']],
        'total_logical_bytes':plan['total_logical_bytes'],'unique_content_bytes':plan['unique_content_bytes'],
        'hardlinked_duplicate_files':linked,'source_run_completed':True,'new_paid_API_calls':0,
        'opaque_producer_source_evidence_count':plan['opaque_producer_source_evidence_count'],
        'private_directory_is_not_an_import_or_executable_source_root':True,
        'usage':'python runtime/route.py reproduce --benchmark-workspace PRIVATE_ASSET_ROOT --out NEW_OUTPUT --runtime-config environment/runtime_paths.json',
        'not_a_public_release_asset':True}
    write(dest/'private_benchmark_manifest.json',private)
    (dest/'PRIVATE_DO_NOT_UPLOAD.txt').write_text('This directory contains private tender originals, rendered pages and recognition receipts. Do not upload to public GitHub. Use the separate public source Release.\n',encoding='utf-8')
    return {'status':'private_data_only_export_verified','destination':str(dest),'files':len(plan['files']),'logical_bytes':plan['total_logical_bytes'],'unique_bytes':plan['unique_content_bytes'],'duplicate_hardlinks':linked}


def verify(destination):
    root=Path(destination).resolve();m=read(root/'private_benchmark_manifest.json')
    for row in m['files']:
        p=(root/row['path']).resolve()
        if not p.is_relative_to(root) or not p.is_file() or sha(p)!=row['sha256'] or p.stat().st_size!=row['bytes']:
            raise ValueError('Private asset changed/missing/escaped: '+row['path'])
    return {'status':'private_asset_SHA_verified','files':len(m['files'])}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',type=Path)
    parser.add_argument('--run-output',type=Path)
    parser.add_argument('--plan',type=Path,help='Private dry-plan output; contains local paths, do not publish it')
    parser.add_argument('--export',type=Path,help='Explicit NEW private output directory; no ZIP or upload')
    parser.add_argument('--verify',type=Path)
    parser.add_argument('--max-files',type=int,default=20000)
    parser.add_argument('--max-bytes',type=int,default=12*1024**3)
    args=parser.parse_args()
    if args.verify:result=verify(args.verify)
    else:
        if not args.workspace or not args.run_output:parser.error('--workspace and --run-output required')
        p=Planner(args.workspace,args.run_output,args.max_files,args.max_bytes).plan()
        if args.plan:write(args.plan,p)
        if args.export:result=export(p,args.export)
        else:result={k:p[k] for k in ['source_run_completed','file_count','total_logical_bytes','unique_content_bytes','export_eligible','missing_required','new_paid_API_calls']}
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
