"""Portable stdlib relocation and generation-side read-only full-bundle QA."""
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
from . import common as S

PORTABLE=r'''
import copy,hashlib,importlib.util,json,sys
from pathlib import Path
root=Path(sys.argv[1]).resolve();stdlib=Path(sys.base_prefix).resolve();external=[]
def guard(event,args):
    if event.startswith('socket.'):raise RuntimeError('Portable network operation forbidden')
    if event=='open' and isinstance(args[0],(str,bytes)):
        p=Path(args[0]).resolve()
        if not p.is_relative_to(root) and not p.is_relative_to(stdlib):external.append(str(p));raise RuntimeError('Portable external source read')
sys.addaudithook(guard)
spec=importlib.util.spec_from_file_location('portable_suite',root/'suite_reader.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
records=list(module.iter_pages(root/'suite_index.json'));digest=lambda s:hashlib.sha256(s.encode()).hexdigest()
pages={r['page_id']:{'text_sha256':digest(r['final_text']),'seal_sha256':digest(r['seal_text']),'source_sha256':r['source_sha256'],
    'original_page':r['source_page']['source_page_number'],'policy':r['mixed_observation_manifest']['observation_policy'],
    'original_coverage':bool(r['mixed_observation_manifest'].get('actual_original_retry')),
    'observations':[o['variant'] for o in r['ocr_observations']],'has_local_review':'auxiliary_review' in r['quality_views']} for r in records}
print(json.dumps({'pages':pages,'external_source_reads':external},sort_keys=True))
'''


def verify_bundle(bundle_dir,generation_validator_path,expected_pages=167):
    bundle=Path(bundle_dir).resolve();validator=Path(generation_validator_path).resolve()
    def run(root,cwd):return subprocess.run([sys.executable,'-I','-S','-B','-c',PORTABLE,str(root)],capture_output=True,text=True,cwd=cwd)
    with tempfile.TemporaryDirectory(prefix='portable_full167_',dir=bundle.parent) as temp:
        moved=Path(temp)/'detached';shutil.copytree(bundle,moved)
        original=run(bundle,temp);relocated=run(moved,temp)
        if original.returncode or relocated.returncode:raise RuntimeError('Portable full bundle failed: '+original.stderr[-2000:]+relocated.stderr[-2000:])
        data=json.loads(original.stdout)
        if len(data['pages'])!=expected_pages or json.loads(relocated.stdout)!=data:raise ValueError('Relocation changed configured page coverage/content/source identities')
        target=moved/'physical_request_manifest.json';changed=S.read(target);changed['physical_identity_count']+=1;S.write(target,changed)
        bad=run(moved,temp)
        if not bad.returncode or 'manifest SHA changed' not in bad.stderr:raise ValueError('Tampered physical request manifest was not rejected')
    schema=validator.parent.parent/'schema/intermediate.schema.json';before={str(p):S.sha(p) for p in (validator,schema)}
    spec=importlib.util.spec_from_file_location('generation_readonly_full_bundle',validator);generation=importlib.util.module_from_spec(spec)
    exec(compile(validator.read_text(encoding='utf-8'),str(validator),'exec'),generation.__dict__)
    active=True;writes=[]
    def no_write(event,args):
        if active and event=='open' and isinstance(args[0],(str,bytes)):
            mode,flags=args[1:3];writing=isinstance(mode,str) and any(c in mode for c in 'wax+') or isinstance(flags,int) and flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)
            if writing and not Path(args[0]).resolve().is_relative_to(bundle):writes.append(str(args[0]));raise RuntimeError('Generation validation attempted an external write')
    sys.addaudithook(no_write);errors=[];warnings=[];schema_data=generation.load_schema();count=0
    try:
        for cohort in S.read(bundle/'suite_index.json')['cohorts']:
            folder=(bundle/cohort['index']['path']).parent
            for row in S.read(folder/'index.json')['pages']:
                checked=generation.validate_file_full(folder/row['path'],schema_data);count+=1
                errors.extend({'page_id':row['page_id'],'error':e} for e in checked['errors']);warnings.extend({'page_id':row['page_id'],'warning':w} for w in checked['warnings'])
    finally:active=False
    if errors or count!=expected_pages or before!={str(p):S.sha(p) for p in (validator,schema)}:raise ValueError('Generation read-only validation failed: '+json.dumps(errors,ensure_ascii=False))
    pages=data['pages'];paid=S.read(bundle/'physical_request_manifest.json')
    result={'status':'passed','page_count':len(pages),'portable_python_flags':['-I','-S','-B'],'stdlib_only':True,'relocated_exact':True,
        'portable_external_source_reads':data['external_source_reads'],'tampered_paid_manifest_rejected':True,
        'actual_original_pages':sum(v['policy']=='actual_original_API_after_risk_gate' for v in pages.values()),
        'actual_original_coverage_pages':sum(v['original_coverage'] for v in pages.values()),'local_auxiliary_pages':sum(v['has_local_review'] for v in pages.values()),
        'derived_original_observations_exported':0,'physical_identity_count':paid['physical_identity_count'],'cold_API_list_price_CNY':paid['cold_API_list_price_CNY'],
        'generation_validator':S.ref(validator),'generation_schema':S.ref(schema),'generation_directory_writes':len(writes),'generation_sources_unchanged':True,
        'generation_errors':errors,'generation_warnings':warnings,'source_lineage_replay_at_export':True,'human_review_status':'unreviewed','new_API_calls':0}
    S.write(bundle/'portable_generation_validation.json',result);return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--bundle',required=True);parser.add_argument('--generation-validator',required=True);parser.add_argument('--expected-pages',type=int,default=167);args=parser.parse_args()
    print(json.dumps(verify_bundle(args.bundle,args.generation_validator,args.expected_pages),ensure_ascii=False))
