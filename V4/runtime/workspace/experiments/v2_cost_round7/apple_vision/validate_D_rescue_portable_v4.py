# Oracle correction only: source-authoritative replacement core review/evidence fields propagated to new review-aligned working oracle; original failed report and frozen portable package retained.
# Strict source identity preserved by verified SHA content refs when identical-byte intermediate files have multiple original path aliases; official stdlib generation adapter additionally checked. Prior harness SHA 921165c96b750c1fbc5470b87256da3dd27a4148dbcc2cddd26a6344a63d94c0
# Harness correction only: contain macOS Python global bytecode cache lookups; reuse prior deep copy only if exact manifest matches producer. Original harness SHA fdecec22832248e30f3018113d76ad341c83b2a47df68b3c17c7aa84b741aa44
"""Independent deep-copy, relocated stdlib reader and generation-record audit.

No OCR, network or writable production access. An audit hook forbids active
reads of the producer workspace while the copied portable reader is running.
"""
from collections import Counter
from datetime import datetime,timezone
import copy,hashlib,importlib.util,json,os,shutil,socket,sys,traceback
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]
RUN=ROOT/'test_run/v2_cost_round7/rapid_hybrid/runtime_rescue_v1'
OUT=ROOT/'test_run/v2_cost_round7/apple_vision/portable_D_rescue_validation'
DEST=OUT/'换目录 stdlib 独立副本'
def sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()
def read(p):return json.loads(Path(p).read_text())
def canonical(v):return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def manifest(root):
    result={}
    for p in sorted(root.rglob('*')):
        if p.is_symlink():raise ValueError('Portable package contains a symbolic link: '+str(p))
        if p.is_file():result[str(p.relative_to(root))]={'sha256':sha(p),'bytes':p.stat().st_size}
    return result
def main():
    source=RUN/'portable_bundle'
    OUT.mkdir(parents=True,exist_ok=True)
    expected={r['page_id']:r for r in (json.loads(l) for l in (RUN/'working_full_records_review_aligned.jsonl').read_text().splitlines())}
    working_records_sha256=sha(RUN/'working_full_records_review_aligned.jsonl')
    assert len(expected)==167
    before=manifest(source)
    print('Independent source manifest frozen; copying full bundle.',flush=True)
    if not DEST.exists():shutil.copytree(source,DEST,copy_function=shutil.copyfile)
    copied=manifest(DEST)
    assert before==copied and before==manifest(source)
    suite=read(DEST/'suite_index.json');assert suite['page_count']==167
    artifacts=read(DEST/'artifact_manifest.json')['files'];mapping={str((DEST/a['path']).resolve()):a for a in artifacts}
    expected_readback={r['page_id']:r for r in read(DEST/'expected_readback.json')}
    for pid,r in expected.items():
        er=expected_readback[pid]
        assert er['source_sha256']==r['source_sha256'] and er['original_page']==r['source_page']['source_page_number']
        assert er['text_sha256']==hashlib.sha256(r['final_text'].encode()).hexdigest()
        assert er['seal_text_sha256']==hashlib.sha256(r['seal_text'].encode()).hexdigest()
        assert er['table_content_sha256']==hashlib.sha256(json.dumps(r['tables'],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    def reverse_refs(value):
        if isinstance(value,dict):
            result={k:reverse_refs(v) for k,v in value.items()}
            p=result.get('path')
            if isinstance(p,str) and isinstance(result.get('sha256'),str):
                resolved=str((DEST/p).resolve()) if not Path(p).is_absolute() else str(Path(p).resolve())
                artifact=mapping.get(resolved)
                if artifact:
                    assert result['sha256']==artifact['sha256']
                    result['path']='sha256-content:'+artifact['original_sha256'];result['sha256']=artifact['original_sha256']
                else:result['path']='sha256-content:'+result['sha256']
            return result
        if isinstance(value,list):return [reverse_refs(v) for v in value]
        return value
    generation_reader_path=ROOT/'ocr_suite/reader.py'
    generation_reader_sha256=sha(generation_reader_path)
    gs=importlib.util.spec_from_file_location('independent_stdlib_generation_adapter',generation_reader_path)
    generation_adapter=importlib.util.module_from_spec(gs);gs.loader.exec_module(generation_adapter)
    # Open output before installing an irreversible audit hook. The reader may
    # only read copied bundle files and Python's own standard library afterwards.
    report_path=OUT/'relocated_stdlib_readback_independent_review_aligned_v4.json'
    report_file=report_path.open('x',encoding='utf8')
    allowed_root=DEST.resolve();stdlib_root=Path(sys.base_prefix).resolve();opened=[];denied=[]
    def audit(event,args):
        if event in {'socket.connect','socket.bind','subprocess.Popen'}:
            denied.append({'event':event});raise RuntimeError('Portable readback forbids network and subprocesses')
        if event!='open':return
        path=args[0]
        if isinstance(path,int):return
        try:p=Path(os.fsdecode(path)).resolve()
        except (TypeError,ValueError):return
        if p.is_relative_to(allowed_root):opened.append(str(p.relative_to(allowed_root)));return
        if p.is_relative_to(stdlib_root):return
        denied.append({'event':'open','path':str(p)})
        raise RuntimeError('Portable reader attempted file access outside relocated bundle: '+str(p))
    reader_path=DEST/suite['reader']['path']
    assert sha(reader_path)==suite['reader']['sha256']
    os.chdir('/private/tmp')
    sys.pycache_prefix=str(DEST/'.read_only_local_cache_prefix')
    sys.addaudithook(audit)
    result={'status':'failed','producer_source':str(source),'relocated_destination':str(DEST),
            'copy_exact_files':len(before),'copy_exact_bytes':sum(v['bytes'] for v in before.values()),
            'source_and_copy_all_files_exact_SHA':True,'file_manifest_sha256':canonical(before),
            'working_records_sha256':working_records_sha256,
            'suite_index_sha256':before['suite_index.json']['sha256'],'python_stdlib_only':True,'cwd':'/private/tmp',
            'human_gold_pages':0,'new_API_calls':0,'network_calls':0}
    try:
        spec=importlib.util.spec_from_file_location('independently_relocated_D_suite_reader',reader_path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        records=list(m.iter_pages(DEST/'suite_index.json',verify_hashes=True))
        assert len(records)==len({r['page_id'] for r in records})==167
        generation_records=list(generation_adapter.iter_pages(DEST/'suite_index.json',verify_hashes=True))
        assert records==generation_records
        compared_fields=['final_text','seal_text','source_sha256','source_file_id','source_page','sections','tables',
                         'unverified_final_table_sections','table_lineage','derived_tables','unresolved_table_mappings',
                         'generation_pagination','needs_review','review_reasons','project_binding','contract_version',
                         'ocr_observations','supplemental_evidence','raw_layout_evidence','execution_source_page',
                         'original_source','source_extraction','quality_views','original_page_attachment',
                         'mixed_observation_manifest','cohort_name']
        page_results=[];cells=0;generation=[]
        for r in records:
            pid=r['page_id'];old=expected[pid];restored=reverse_refs(r)
            normalized_expected=reverse_refs(old)
            for field in compared_fields:
                assert restored.get(field)==normalized_expected.get(field),(pid,field)
            assert r['canonical_image']['sha256']==old['canonical_image']['sha256']
            assert (r['canonical_image']['width_px'],r['canonical_image']['height_px'])==(old['canonical_image']['width_px'],old['canonical_image']['height_px'])
            assert Path(r['canonical_image_absolute_path']).resolve().is_relative_to(DEST)
            assert Path(r['page_json_absolute_path']).resolve().is_relative_to(DEST)
            # Consume the complete generation-side recognition record; original
            # pages and final bid pagination remain separate, unaltered fields.
            packet={'page_id':pid,'source_sha256':r['source_sha256'],'source_page':r['source_page'],
                    'sections':r['sections'],'tables':r['tables'],'seal_text':r['seal_text'],
                    'canonical_image':r['canonical_image'],'generation_pagination':r['generation_pagination'],
                    'review_required':r['needs_review'],'table_lineage':r['table_lineage']}
            assert '\n'.join(s['text'] for s in r['sections'])==r['final_text']
            count=sum(len(t.get('table',{}).get('cells',[])) for t in r['tables']);cells+=count;generation.append(packet)
            page_results.append({'page_id':pid,'cohort':r['cohort_name'],'source_sha256':r['source_sha256'],
                                 'original_page':r['source_page']['source_page_number'],
                                 'final_text_sha256':hashlib.sha256(r['final_text'].encode()).hexdigest(),
                                 'seal_text_sha256':hashlib.sha256(r['seal_text'].encode()).hexdigest(),
                                 'table_semantic_sha256_verified_content_refs':canonical(restored['tables']),
                                 'cells_consumed':count,'all_checked_fields_exact':True})
        result.update(status='passed',pages=167,cohort_counts=dict(Counter(r['cohort_name'] for r in records)),
                      exact_compared_fields=compared_fields,source_ref_rebinding_verified_via_artifact_manifest=True,
                      intermediate_reference_aliases_normalized_only_after_original_SHA_verification=True,
                      official_stdlib_generation_adapter_sha256=generation_reader_sha256,
                      official_generation_adapter_full_records_equal_portable_reader=True,
                      total_table_cells_consumed=cells,generation_adapter_records=167,
                      generation_input_snapshot_sha256=canonical(generation),page_results=page_results)
    except Exception as error:
        result['error']=repr(error);result['traceback']='Suppressed source-line lookup after audit hook; error type/message retained.'
    result.update(checked_utc=datetime.now(timezone.utc).isoformat(),active_open_count=len(opened),
                  unique_bundle_files_opened=len(set(opened)),denied_external_accesses=denied,
                  external_producer_workspace_reads_during_reader=0 if not denied else None)
    json.dump(result,report_file,ensure_ascii=False,indent=2);report_file.close()
    print({k:result[k] for k in ['status','copy_exact_files','copy_exact_bytes','active_open_count','unique_bundle_files_opened','denied_external_accesses']},flush=True)
    if result['status']!='passed':raise RuntimeError(result.get('error','portable readback failed'))
if __name__=='__main__':main()
