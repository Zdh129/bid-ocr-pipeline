"""Relocation/stdlib-only and generation-side read-only handoff checks."""
from __future__ import annotations
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from .shared import OUT,read,ref,sha,write

PORTABLE=r'''
import copy,hashlib,importlib.util,json,sys
from pathlib import Path
root=Path(sys.argv[1]).resolve()
stdlib=Path(sys.base_prefix).resolve()
external_reads=[]
def guard(event,args):
    if event=='open' and isinstance(args[0],(str,bytes)):
        path=Path(args[0]).resolve()
        if not path.is_relative_to(root) and not path.is_relative_to(stdlib):
            external_reads.append(str(path))
            raise RuntimeError('Portable reader attempted an external file read')
sys.addaudithook(guard)
spec=importlib.util.spec_from_file_location('portable',root/'round3_reader.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
records=list(module.iter_round3_pages(root/'round3_index.json'))
digest=lambda value:hashlib.sha256(value.encode('utf-8')).hexdigest()
pages={r['page_id']:{'final_text_sha256':digest(r['final_text']),'seal_text_sha256':digest(r['seal_text']),
    'source_sha256':r['source_sha256'],'original_page':r['source_page']['source_page_number'],
    'P2_observations':len(r['ocr_observations'])} for r in records}
print(json.dumps({'pages':pages,'only_stdlib':True,'external_source_reads':external_reads},sort_keys=True))
'''


def verify(bundle,validator_path):
    bundle=Path(bundle).resolve();validator_path=Path(validator_path).resolve()
    if not bundle.is_relative_to(OUT.resolve()):raise ValueError('Experimental bundle outside adapter output')
    schema_path=validator_path.parent.parent/'schema/intermediate.schema.json'
    unchanged={str(p):sha(p) for p in (validator_path,schema_path)}
    with tempfile.TemporaryDirectory(prefix='portable_relocation_',dir=OUT) as temp:
        moved=Path(temp)/'detached_bundle';shutil.copytree(bundle,moved)
        call=subprocess.run([sys.executable,'-I','-S','-B','-c',PORTABLE,str(moved)],capture_output=True,text=True,cwd=temp)
        if call.returncode:raise RuntimeError('Portable relocation failed: '+call.stderr[-4000:])
        portable=json.loads(call.stdout)
        if len(portable['pages'])!=read(bundle/'round3_index.json')['page_count']:raise ValueError('Relocated page count changed')
        original=subprocess.run([sys.executable,'-I','-S','-B','-c',PORTABLE,str(bundle)],capture_output=True,text=True,cwd=temp)
        if original.returncode or json.loads(original.stdout)!=portable:raise ValueError('Relocation changed exported content')
        sidecar=moved/'shared_source_manifest.json';data=read(sidecar)
        data['page_count']+=1;write(sidecar,data)
        tampered=subprocess.run([sys.executable,'-I','-S','-B','-c',PORTABLE,str(moved)],capture_output=True,text=True,cwd=temp)
        if not tampered.returncode or 'SHA changed' not in tampered.stderr:raise ValueError('Changed shared-source manifest was not rejected')
    # Import the external validator without writing its __pycache__ directory.
    spec=importlib.util.spec_from_file_location('generation_readonly',validator_path)
    generation=importlib.util.module_from_spec(spec)
    exec(compile(validator_path.read_text(encoding='utf-8'),str(validator_path),'exec'),generation.__dict__)
    schema=generation.load_schema();errors=[];warnings=[];write_attempts=[];guard_active=True
    def deny_external_writes(event,args):
        if guard_active and event=='open' and isinstance(args[0],(str,bytes)):
            mode=args[1];flags=args[2]
            writing=(isinstance(mode,str) and any(c in mode for c in 'wax+')) or (isinstance(flags,int) and flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND))
            if writing:
                target=Path(args[0]).resolve()
                if not target.is_relative_to(OUT.resolve()):
                    write_attempts.append(str(target));raise RuntimeError('Read-only generation validation attempted a write')
    sys.addaudithook(deny_external_writes)
    checked=[]
    try:
        for item in read(bundle/'index.json')['pages']:
            path=bundle/item['path'];result=generation.validate_file_full(path,schema)
            checked.append(item['page_id'])
            errors.extend({'page_id':item['page_id'],'error':e} for e in result['errors'])
            warnings.extend({'page_id':item['page_id'],'warning':w} for w in result['warnings'])
    finally:guard_active=False
    if unchanged!={str(p):sha(p) for p in (validator_path,schema_path)}:raise ValueError('Generation validator/schema changed')
    if errors:raise ValueError('Generation validation failed: '+json.dumps(errors,ensure_ascii=False))
    result={'status':'passed','scope':f'{len(checked)}-page interface/source portability development validation; recognition admission is separately controlled',
        'bundle_index':ref(bundle/'round3_index.json'),'pages':len(checked),'generation_validator':ref(validator_path),
        'generation_schema':ref(schema_path),'generation_errors':errors,'generation_warnings':warnings,
        'generation_directory_writes':len(write_attempts),'generation_validator_and_schema_unchanged':True,
        'portable_Python_flags':['-I','-S','-B'],'portable_only_stdlib':portable['only_stdlib'],
        'portable_external_source_reads':portable['external_source_reads'],'portable_relocation_exact':True,
        'tampered_shared_source_manifest_rejected':True,'actual_P2_observations':sum(x['P2_observations'] for x in portable['pages'].values()),
        'portable_page_checks':portable['pages'],'new_API_calls':0}
    write(bundle/'portable_generation_validation.json',result)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--bundle',required=True);parser.add_argument('--validator',required=True)
    args=parser.parse_args();result=verify(args.bundle,args.validator)
    print(json.dumps({k:result[k] for k in ('status','pages','actual_P2_observations','generation_directory_writes','portable_external_source_reads')},ensure_ascii=False))
