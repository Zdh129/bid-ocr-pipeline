"""Self-contained 167-page formal corpus with exact text and active evidence.

Copies actual source/images/333 paid inputs and receipts; rebinds derived JSON
file references with fresh hashes. Original API receipt bytes remain exact.
The stdlib reader verifies every bundled artifact before returning generation
records. No recognition/routing decision is made in this export stage.
"""
from __future__ import annotations
import copy,hashlib,importlib.util,inspect,json,shutil,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT));OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/runtime_v1';DEST=OUT/'portable_bundle'
from ocr_suite.export import base as H

def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):
 h=hashlib.sha256()
 with Path(p).open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def write(p,v):p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def module(path,name):
 s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m

# The following functions are copied verbatim into the portable stdlib reader.
def _read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def _sha(p):
 h=hashlib.sha256()
 with Path(p).open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def _resolve_refs(value,bundle_root):
 if isinstance(value,dict):
  return {k:str((bundle_root/v).resolve()) if k=='path' and isinstance(v,str) and v.startswith('artifacts/') else _resolve_refs(v,bundle_root) for k,v in value.items()}
 if isinstance(value,list):return [_resolve_refs(v,bundle_root) for v in value]
 return value
def iter_round3_pages(index_path,expected_project_key=None,verify_hashes=True):
 index_path=Path(index_path).resolve();root=index_path.parent;index=_read(index_path);bundle=root.parents[1]
 artifact_manifest=bundle/'artifact_manifest.json';artifacts=_read(artifact_manifest)
 if verify_hashes and _sha(artifact_manifest)!=index['artifact_manifest_sha256']:raise ValueError('Portable artifact manifest hash changed')
 if verify_hashes:
  for a in artifacts['files']:
   p=(bundle/a['path']).resolve()
   if not p.is_relative_to(bundle) or _sha(p)!=a['sha256']:raise ValueError('Portable active artifact mismatch:'+a['path'])
 for name in ('base_index','base_reader','extra_records'):
  ref=index[name];p=(root/ref['path']).resolve()
  if not p.is_relative_to(root) or verify_hashes and _sha(p)!=ref['sha256']:raise ValueError('Portable cohort child hash mismatch')
 spec=importlib.util.spec_from_file_location('_portable_base_'+index['base_reader']['sha256'][:12],root/index['base_reader']['path']);reader=importlib.util.module_from_spec(spec);spec.loader.exec_module(reader)
 extras=_read(root/index['extra_records']['path']);seen=set()
 for record in reader.iter_handoff_pages(root/index['base_index']['path'],expected_project_key,verify_hashes):
  pid=record['page_id'];core=_read(record['page_json_absolute_path']);extra=extras[pid]
  if record['source_sha256']!=core['handoff']['source']['original_file']['sha256']:raise ValueError('Portable source identity mismatch')
  record.update(copy.deepcopy(extra));record=_resolve_refs(record,bundle);seen.add(pid);yield record
 if seen!=set(extras) or len(seen)!=index['page_count']:raise ValueError('Portable page coverage mismatch')
def iter_pages(index_path,expected_project_key=None,verify_hashes=True):
 index_path=Path(index_path).resolve();root=index_path.parent;index=_read(index_path);seen=set()
 if verify_hashes and _sha(root/index['artifact_manifest']['path'])!=index['artifact_manifest']['sha256']:raise ValueError('Suite artifact manifest hash changed')
 for child in index['cohorts']:
  rp=(root/child['reader']['path']).resolve();ip=(root/child['index']['path']).resolve()
  if not rp.is_relative_to(root) or not ip.is_relative_to(root):raise ValueError('Portable reader escapes root')
  if verify_hashes and (_sha(rp)!=child['reader']['sha256'] or _sha(ip)!=child['index']['sha256']):raise ValueError('Portable suite child mismatch')
  spec=importlib.util.spec_from_file_location('_portable_cohort_'+child['reader']['sha256'][:12],rp);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
  count=0
  for r in m.iter_round3_pages(ip,expected_project_key,verify_hashes):
   if r['page_id'] in seen:raise ValueError('Duplicate portable source page')
   seen.add(r['page_id']);count+=1;r['cohort_name']=child['name'];yield r
  if count!=child['page_count']:raise ValueError('Portable cohort count mismatch')
 if len(seen)!=index['page_count']:raise ValueError('Portable suite count mismatch')

class Copier:
 def __init__(self,root,allowed_keys):self.root=root;self.allowed=allowed_keys;self.mapping={};self.files={};self.inflight=set();self.source_sha_aliases={}
 def resolve(self,p,origin):
  p=Path(p)
  if p.is_absolute():return p.resolve()
  for base in [origin.parent,origin.parent.parent,origin.parent.parent.parent]:
   q=base/p
   if q.is_file():return q.resolve()
  raise ValueError('Unresolved active reference:'+str(p)+' from '+str(origin))
 def file(self,path,expected=None):
  path=Path(path).resolve()
  if not path.is_file():raise ValueError('Missing active evidence:'+str(path))
  original=sha(path)
  if expected and original!=expected:raise ValueError('Active source evidence SHA changed:'+str(path))
  if '/collection/responses/' in str(path) and path.stem not in self.allowed:raise ValueError('Portable export reached uncharged API response:'+str(path))
  if path in self.mapping:return self.mapping[path]
  relative='artifacts/'+original+path.suffix.lower();target=self.root/relative;self.mapping[path]={'path':relative,'sha256':original}
  if path in self.inflight:raise ValueError('Circular cryptographic evidence reference')
  self.inflight.add(path)
  receipt='/collection/responses/' in str(path)
  if path.suffix.lower()=='.json' and not receipt:
   value=self.rewrite(read(path),path);write(target,value)
  elif path.suffix.lower()=='.jsonl' and not receipt:
   values=[self.rewrite(json.loads(s),path) for s in path.read_text().splitlines() if s];target.parent.mkdir(parents=True,exist_ok=True);target.write_text(''.join(json.dumps(v,ensure_ascii=False)+'\n' for v in values),encoding='utf-8')
  else:
   target.parent.mkdir(parents=True,exist_ok=True)
   if not target.exists():shutil.copyfile(path,target)
  self.inflight.remove(path);result={'path':relative,'sha256':sha(target)};self.mapping[path]=result
  self.files[relative]={'path':relative,'sha256':result['sha256'],'original_sha256':original,'original_path':str(path),
   'bytes':target.stat().st_size,'API_receipt_bytes_preserved':receipt,'source_paths_only_rebound':path.suffix.lower() in {'.json','.jsonl'} and not receipt}
  return result
 def rewrite(self,value,origin):
  if isinstance(value,dict):
   if isinstance(value.get('path'),str) and isinstance(value.get('sha256'),str) and len(value['sha256'])==64:
    try:p=self.resolve(value['path'],origin)
    except ValueError:
     p=self.source_sha_aliases.get(value['sha256'])
     if p is None:raise
    ref=self.file(p,value['sha256']);return {**{k:self.rewrite(v,origin) for k,v in value.items() if k not in {'path','sha256'}},**ref}
   return {k:self.rewrite(v,origin) for k,v in value.items()}
  if isinstance(value,list):return [self.rewrite(v,origin) for v in value]
  return value

def main():
 if DEST.exists():raise ValueError('Fresh portable destination required')
 records=[json.loads(s) for s in (OUT/'working_full_records.jsonl').read_text().splitlines() if s];actual=read(OUT/'actual_physical_request_manifest.json');allowed={r['physical_key'] for r in actual['requests']};copier=Copier(DEST,allowed);DEST.mkdir()
 copier.source_sha_aliases={r['canonical_image']['sha256']:Path(r['canonical_image_absolute_path']).resolve() for r in records}
 components=[];alltext=[];originals={r['page_id']:r for r in records}
 for cohort in ['original','external','holdout']:
  rows=[r for r in records if r['cohort_name']==cohort];dest=DEST/cohort/'handoff';(dest/'pages').mkdir(parents=True);(dest/'assets').mkdir();corpus=[];entries=[];extras={};prediction={}
  for record in rows:
   pid=record['page_id'];origin=Path(record['page_json_absolute_path']);core=read(origin)
   canonical=copy.deepcopy(core['handoff']['canonical_image']);core['handoff'].pop('canonical_image')
   core=copier.rewrite(core,origin);core['handoff']['canonical_image']=canonical
   # Source image assets are the deliberate per-handoff relative paths.
   image=Path(record['canonical_image_absolute_path']);image_sha=sha(image);assert image_sha==canonical['sha256'];suffix=image.suffix.lower();rel='assets/'+image_sha+suffix
   target=dest/rel
   if not target.exists():shutil.copyfile(image,target)
   core['handoff']['canonical_image']['path']=rel
   for a in core['assets']:a['path']='../'+rel
   page=dest/'pages'/f'{pid}.json';write(page,core);entry={'page_id':pid,'source_id':core['handoff']['source']['source_id'],'file_id':record['source_file_id'],
    'source_page_number':core['pages'][0]['page_number'],'path':'pages/'+pid+'.json','sha256':sha(page),'final_text_sha256':H.text_sha256(record['final_text']),
    'canonical_image_sha256':image_sha,'final_table_sections':len(core['handoff']['final_output']['tables'])+len(core['handoff']['final_output']['unverified_table_sections']),
    'aligned_tables':len(core['handoff']['final_output']['tables']),'unverified_table_sections':len(core['handoff']['final_output']['unverified_table_sections']),'needs_review':True}
   entries.append(entry);corpus.append(H._record(core,entry['path']));prediction[pid]={'text':record['final_text'],'seal':record['seal_text'],'sections':[{'section':s['section'],'text':s['text'],**s.get('source_section_metadata',{})} for s in record['sections']]}
   fields=['source_page','execution_source_page','original_source','source_extraction','quality_views','table_lineage','derived_tables','unresolved_table_mappings','mixed_observation_manifest','original_page_attachment']
   extra_origin=Path(record.get('_portable_extra_origin_page_json',str(origin)))
   extras[pid]=copier.rewrite({k:record[k] for k in fields if k in record},extra_origin)
   alltext.append({'page_id':pid,'cohort':cohort,'source_sha256':record['source_sha256'],'original_page':record['source_page']['source_page_number'],
    'text_sha256':H.text_sha256(record['final_text']),'seal_text_sha256':H.text_sha256(record['seal_text']),'table_content_sha256':hashlib.sha256(json.dumps(record['tables'],ensure_ascii=False,sort_keys=True).encode()).hexdigest()})
  cp=dest/'corpus.jsonl';cp.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in corpus),encoding='utf-8');write(dest/'prediction.json',{'pages':prediction,'version':'R7_generic_runtime_dynamic_merge'})
  base_original=read(OUT/'fallback_bundle'/cohort/'handoff/index.json');base_original.update(page_count=len(rows),pages=entries,corpus={'path':'corpus.jsonl','sha256':sha(cp),'records':len(rows)},assets={'path':'assets','unique_images':len({r['canonical_image']['sha256'] for r in corpus})})
  base_original['producer']={'prediction':{'path':'prediction.json','sha256':sha(dest/'prediction.json')}};write(dest/'index.json',base_original)
  shutil.copyfile(OUT/'fallback_bundle'/cohort/'handoff/handoff_reader.py',dest/'handoff_reader.py')
  for path in H.SCHEMA_DIR.iterdir():
   if path.is_file():shutil.copyfile(path,dest/path.name)
  write(dest/'extra_records.json',extras)
  code='from __future__ import annotations\nimport copy,hashlib,importlib.util,json\nfrom pathlib import Path\n\n'+'\n\n'.join(inspect.getsource(f) for f in (_read,_sha,_resolve_refs,iter_round3_pages))
  (dest/'round3_reader.py').write_text(code,encoding='utf-8');child=lambda name:{'path':name,'sha256':sha(dest/name)}
  write(dest/'round3_index.json',{'schema':'R7_portable_formal_cohort_v1','page_count':len(rows),'base_index':child('index.json'),'base_reader':child('handoff_reader.py'),'extra_records':child('extra_records.json')})
  components.append({'name':cohort,'page_count':len(rows),'index':{'path':cohort+'/handoff/round3_index.json','sha256':sha(dest/'round3_index.json')},'reader':{'path':cohort+'/handoff/round3_reader.py','sha256':sha(dest/'round3_reader.py')}})
 portable_actual=copier.rewrite(actual,OUT/'actual_physical_request_manifest.json');write(DEST/'physical_request_manifest.json',portable_actual)
 write(DEST/'artifact_manifest.json',{'schema':'self_contained_active_evidence_v1','files':list(copier.files.values()),'opaque_original_directory_labels_are_not_reader_dependencies':True,
  'API_receipts_immutable':True,'actual_physical_keys':sorted(allowed),'bytes':sum(r['bytes'] for r in copier.files.values())})
 artifact_ref={'path':'artifact_manifest.json','sha256':sha(DEST/'artifact_manifest.json')}
 for component in components:
  path=DEST/component['index']['path'];index=read(path);index['artifact_manifest_sha256']=artifact_ref['sha256'];write(path,index);component['index']['sha256']=sha(path)
 code='from __future__ import annotations\nimport copy,hashlib,importlib.util,json\nfrom pathlib import Path\n\n'+'\n\n'.join(inspect.getsource(f) for f in (_read,_sha,iter_pages));(DEST/'suite_reader.py').write_text(code,encoding='utf-8')
 write(DEST/'suite_index.json',{'schema_version':'ocr-suite-bundle:1.0.0','software_version':'R7-experimental-generic-local-B','page_count':167,'cohorts':components,
  'reader':{'path':'suite_reader.py','sha256':sha(DEST/'suite_reader.py')},'physical_request_manifest':{'path':'physical_request_manifest.json','sha256':sha(DEST/'physical_request_manifest.json')},
  'artifact_manifest':artifact_ref,'cold_API_CNY':actual['cold_API_CNY'],'human_review_status':'unreviewed','final_bid_pagination':'not_generated','promotion_complete':False})
 write(DEST/'expected_readback.json',alltext)
 checked=list(module(DEST/'suite_reader.py','portable_runtime_reader').iter_pages(DEST/'suite_index.json'))
 assert {r['page_id'] for r in checked}==set(originals)
 for r in checked:
  old=originals[r['page_id']];assert r['final_text']==old['final_text'] and r['seal_text']==old['seal_text'] and r['source_sha256']==old['source_sha256']
  assert r['source_page']['source_page_number']==old['source_page']['source_page_number']
 write(OUT/'portable_build_report.json',{'status':'built_self_contained_167_with_full_formal_page_schemas','pages':len(checked),'physical_keys':len(allowed),'cold_API_CNY':actual['cold_API_CNY'],
  'artifact_files':len(copier.files),'artifact_bytes':sum(r['bytes'] for r in copier.files.values()),'fresh_source_images_copied':167,'readback_final_text_source_page_seals_exact':True,
  'stdlib_reader':str(DEST/'suite_reader.py'),'index_sha256':sha(DEST/'suite_index.json'),'production_changed':False,'new_API_calls':0})
 print(json.dumps(read(OUT/'portable_build_report.json'),ensure_ascii=False))
if __name__=='__main__':main()
