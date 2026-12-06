"""Relocated stdlib-only mixed reader and external generation read-only check."""
from __future__ import annotations
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from . import shared as S

READ=r'''
import copy,hashlib,importlib.util,json,sys
from pathlib import Path
root=Path(sys.argv[1]).resolve();stdlib=Path(sys.base_prefix).resolve();outside=[]
def guard(event,args):
    if event=='open' and isinstance(args[0],(str,bytes)):
        p=Path(args[0]).resolve()
        if not p.is_relative_to(root) and not p.is_relative_to(stdlib):
            outside.append(str(p));raise RuntimeError('External source read')
sys.addaudithook(guard)
spec=importlib.util.spec_from_file_location('portable_mixed',root/'round3_reader.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
rows=list(module.iter_round3_pages(root/'round3_index.json'))
h=lambda s:hashlib.sha256(s.encode()).hexdigest()
pages={r['page_id']:{'text_sha256':h(r['final_text']),'seal_sha256':h(r['seal_text']),'source_sha256':r['source_sha256'],
    'original_page':r['source_page']['source_page_number'],'policy':r['mixed_observation_manifest']['observation_policy'],
    'variants':[o['variant'] for o in r['ocr_observations']]} for r in rows}
print(json.dumps({'pages':pages,'external_source_reads':outside},sort_keys=True))
'''


def verify(bundle,validator):
    bundle=Path(bundle).resolve();validator=Path(validator).resolve()
    if not bundle.is_relative_to(S.OUT.resolve()):raise ValueError('Outside mixed experiment output')
    def portable(path,cwd):
        return subprocess.run([sys.executable,'-I','-S','-B','-c',READ,str(path)],capture_output=True,text=True,cwd=cwd)
    with tempfile.TemporaryDirectory(dir=S.OUT,prefix='mixed_relocated_') as temp:
        moved=Path(temp)/'handoff';shutil.copytree(bundle,moved)
        first=portable(bundle,temp);second=portable(moved,temp)
        if first.returncode or second.returncode:raise RuntimeError('Portable mixed read failed: '+first.stderr[-2500:]+second.stderr[-2500:])
        data=json.loads(first.stdout)
        if json.loads(second.stdout)!=data:raise ValueError('Relocation changed mixed text or source identities')
        source=moved/'mixed_source_manifest.json';changed=S.read(source);changed['page_count']+=1;S.write(source,changed)
        bad=portable(moved,temp)
        if not bad.returncode or 'SHA changed' not in bad.stderr:raise ValueError('Tampered mixed provenance not rejected')
    schema=validator.parent.parent/'schema/intermediate.schema.json';before={str(p):S.sha(p) for p in (validator,schema)}
    spec=importlib.util.spec_from_file_location('generation_readonly_mixed',validator);module=importlib.util.module_from_spec(spec)
    exec(compile(validator.read_text(encoding='utf-8'),str(validator),'exec'),module.__dict__)
    active=True;writes=[]
    def no_writes(event,args):
        if active and event=='open' and isinstance(args[0],(str,bytes)):
            mode,flags=args[1:3]
            writing=isinstance(mode,str) and any(c in mode for c in 'wax+') or isinstance(flags,int) and flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_APPEND|os.O_TRUNC)
            if writing and not Path(args[0]).resolve().is_relative_to(S.OUT.resolve()):
                writes.append(str(args[0]));raise RuntimeError('Generation validation attempted external write')
    sys.addaudithook(no_writes);errors=[];warnings=[];schema_data=module.load_schema()
    try:
        for item in S.read(bundle/'index.json')['pages']:
            checked=module.validate_file_full(bundle/item['path'],schema_data)
            errors.extend({'page_id':item['page_id'],'error':e} for e in checked['errors'])
            warnings.extend({'page_id':item['page_id'],'warning':w} for w in checked['warnings'])
    finally:active=False
    if before!={str(p):S.sha(p) for p in (validator,schema)} or errors:raise ValueError('Generation source changed or validation failed: '+json.dumps(errors,ensure_ascii=False))
    pages=data['pages'];result={'status':'passed','scope':'mixed actual/derived export interface validation; not full quality/cost admission',
        'bundle_index':S.ref(bundle/'round3_index.json'),'page_count':len(pages),'actual_original_pages':sum(v['policy']=='actual_original_API_after_risk_gate' for v in pages.values()),
        'original_observations':sum(v['variants'].count('original') for v in pages.values()),'P2_observations':sum(v['variants'].count('P2_processed') for v in pages.values()),
        'portable_stdlib_only_flags':['-I','-S','-B'],'portable_relocated_exact':True,'portable_external_source_reads':data['external_source_reads'],
        'tampered_mixed_source_manifest_rejected':True,'generation_validator':S.ref(validator),'generation_schema':S.ref(schema),'generation_sources_unchanged':True,
        'generation_directory_writes':len(writes),'generation_errors':errors,'generation_warnings':warnings,'new_API_calls':0}
    S.write(bundle/'mixed_portable_generation_validation.json',result);return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--bundle',required=True);parser.add_argument('--validator',required=True);args=parser.parse_args()
    result=verify(args.bundle,args.validator)
    print(json.dumps({k:result[k] for k in ('status','page_count','actual_original_pages','original_observations','P2_observations','generation_directory_writes')},ensure_ascii=False))
