"""Complete aggregate index producer metadata and validate formal portable pages."""
from __future__ import annotations
import copy,hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from experiments.v2_cost_round7.rapid_hybrid import runtime_portable as P
from jsonschema import Draft202012Validator
OUT=P.OUT;DEST=P.DEST
MANIFESTS={'original':ROOT/'test_materials/page_manifest.json','external':ROOT/'test_run/v2_round2/new_materials/page_manifest.json','holdout':ROOT/'test_run/v2_round3/holdout/materials/page_manifest.json'}
def main():
 artifacts=P.read(DEST/'artifact_manifest.json');actual=P.read(OUT/'actual_physical_request_manifest.json');copier=P.Copier(DEST,{r['physical_key'] for r in actual['requests']})
 copier.files={r['path']:r for r in artifacts['files']};copier.mapping={Path(r['original_path']).resolve():{'path':r['path'],'sha256':r['sha256']} for r in artifacts['files']}
 suite=P.read(DEST/'suite_index.json');checks=[];core_schema=P.read(ROOT/'ocr_suite/export/schemas/recognition_handoff.schema.json');lineage_schema=P.read(ROOT/'ocr_suite/export/table_lineage.schema.json')
 core_schema['properties']['handoff']['properties']['table_lineage']=lineage_schema;cv=Draft202012Validator(core_schema);iv=Draft202012Validator(P.read(ROOT/'ocr_suite/export/schemas/handoff_index.schema.json'));rv=Draft202012Validator(P.read(ROOT/'ocr_suite/export/schemas/corpus_record.schema.json'))
 for cohort,mp in MANIFESTS.items():
  dest=DEST/cohort/'handoff';index=P.read(dest/'index.json');original=P.read(OUT/'fallback_bundle'/cohort/'handoff/index.json');producer=copier.rewrite(original['producer'],OUT/'fallback_bundle'/cohort/'handoff/index.json')
  producer['prediction']=copier.file(dest/'prediction.json');producer['manifest']=copier.file(mp);producer['inventory']=copier.file(mp.parent/'inventory.json')
  source_contract=copy.deepcopy(P.read(OUT/'recognition'/cohort/'coverage/execution_contract.json'))
  local=OUT/'local_export'/cohort/'contract.json'
  if local.exists():source_contract['segments']+=P.read(local)['segments']
  source_contract['manifest_path']=str(mp);source_contract['manifest_sha256']=P.sha(mp);metadata=OUT/'portable_metadata'/f'{cohort}_hybrid_execution_contract.json';P.write(metadata,source_contract);producer['pipeline_contract']=copier.file(metadata)
  index['producer']=producer;P.write(dest/'index.json',index);iv.validate(index)
  round3=P.read(dest/'round3_index.json');round3['base_index']['sha256']=P.sha(dest/'index.json');P.write(dest/'round3_index.json',round3)
  child=next(r for r in suite['cohorts'] if r['name']==cohort);child['index']['sha256']=P.sha(dest/'round3_index.json')
  for entry in index['pages']:
   core=P.read(dest/entry['path']);cv.validate(core);checks.append(entry['page_id'])
  for line in (dest/'corpus.jsonl').read_text().splitlines():rv.validate(json.loads(line))
 artifacts['files']=list(copier.files.values());artifacts['bytes']=sum(r['bytes'] for r in artifacts['files']);P.write(DEST/'artifact_manifest.json',artifacts);P.write(DEST/'suite_index.json',suite)
 # The artifact index itself must be hash-bound by both suite and cohort indexes.
 ar={'path':'artifact_manifest.json','sha256':P.sha(DEST/'artifact_manifest.json')};suite['artifact_manifest']=ar;P.write(DEST/'suite_index.json',suite)
 for child in suite['cohorts']:
  dest=DEST/child['name']/'handoff';r3=P.read(dest/'round3_index.json');r3['artifact_manifest_sha256']=ar['sha256'];P.write(dest/'round3_index.json',r3);child['index']['sha256']=P.sha(dest/'round3_index.json')
 P.write(DEST/'suite_index.json',suite)
 P.write(OUT/'portable_formal_schema_report.json',{'formal_page_schemas':len(checks),'formal_cohort_indexes':3,'formal_corpus_records':len(checks),'errors':0,
  'hash_bound_artifact_manifest':ar,'suite_index_sha256':P.sha(DEST/'suite_index.json'),'new_API_calls':0})
 print(json.dumps(P.read(OUT/'portable_formal_schema_report.json'),ensure_ascii=False))
if __name__=='__main__':main()
