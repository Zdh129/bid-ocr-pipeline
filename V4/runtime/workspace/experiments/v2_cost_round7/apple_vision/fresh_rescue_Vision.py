"""Fresh Vision only for generic frozen source-selected rescue candidates.

No previous local OCR output is opened. The selected page set is an input to
this stage, never a hardcoded page list or a selection by quality references.
"""
from datetime import datetime,timezone
import hashlib,json,resource,subprocess,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'test_run/v2_cost_round7/apple_vision'
# Release path adapter only: executable/config must come from this release,
# never from private benchmark inputs. Recognition settings remain unchanged.
import os
if os.environ.get('OCR_REPRO_LOCAL_RUNTIME'):
    _released_runtime=json.loads(Path(os.environ['OCR_REPRO_LOCAL_RUNTIME']).read_text())
    BASE=Path(os.environ['OCR_REPRO_OUTPUT'])/'released_Vision_runtime'
    BASE.mkdir(parents=True,exist_ok=True)
    for _name,_key in [('recognize','vision_executable'),('configuration.json','vision_configuration')]:
        _target=BASE/_name
        if not _target.exists():_target.symlink_to(Path(_released_runtime[_key]).resolve())

OUT=BASE/'fresh_rescue_selected_v1'
SELECTION=ROOT/'test_run/v2_cost_round7/rapid_hybrid/fresh_rescue_v1/source_preselection_before_local.json'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text())
def write(p,v):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x',encoding='utf8') as f:json.dump(v,f,ensure_ascii=False,indent=2)
def prepare():
    selected=read(SELECTION);common={r['page_id']:r for r in read(ROOT/'test_run/v2_cost_round7/source_input_manifest.json')['pages']}
    manifest=[]
    for index,p in enumerate(selected['selected_pages']):
        assert sha(p['image_path'])==p['image_sha256'] and sha(p['source_path'])==p['source_sha256']
        c=common[p['page_id']];assert c['image_sha256']==p['image_sha256'] and c['original_page_number']==p['original_page_number']
        manifest.append({**p['original_manifest_row'],'cohort':p['cohort'],'raster_path_absolute':p['image_path'],
                         'raster_sha256_actual':p['image_sha256'],'source_file_path_absolute':p['source_path'],
                         'source_file_sha256_actual':p['source_sha256'],'original_page_number':p['original_page_number'],
                         'identity':p['cohort']+'/'+p['page_id'],'global_order':index,'manifest_path':c['manifest_path']})
    assert len({p['page_id'] for p in manifest})==len(manifest)
    write(OUT/'selected_source_manifest.json',manifest)
    write(OUT/'protocol_before_fresh_inference.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),
          'generic_preselection_ref':{'path':str(SELECTION),'sha256':sha(SELECTION)},
          'source_manifest_sha256':sha(OUT/'selected_source_manifest.json'),'selected_page_count':len(manifest),
          'configuration_ref':{'path':str(BASE/'configuration.json'),'sha256':sha(BASE/'configuration.json')},
          'compiled_binary_sha256':sha(BASE/'recognize'),'recognizer_source_sha256':sha(Path(__file__).with_name('recognize.swift')),
          'stage_driver_sha256':sha(__file__),'reference_reads':False,'prior_local_text_reads':0,
          'parameters':'Exactly same frozen original-image full-resolution accurate3 zh-Hans/en-US correction=false, single process; no tiling.',
          'old_local_outputs_used_to_fill_or_gate':False,'paid_API_calls':0,'network_calls':0,
          'latency_scope':'This selected rescue-Vision stage only, not a complete fresh D+rescue pipeline.'})
def run():
    frozen=read(OUT/'protocol_before_fresh_inference.json');assert sha(__file__)==frozen['stage_driver_sha256']
    assert sha(SELECTION)==frozen['generic_preselection_ref']['sha256'] and sha(BASE/'recognize')==frozen['compiled_binary_sha256']
    assert sha(BASE/'configuration.json')==frozen['configuration_ref']['sha256']
    manifest=read(OUT/'selected_source_manifest.json');assert sha(OUT/'selected_source_manifest.json')==frozen['source_manifest_sha256']
    start=time.perf_counter();utc=datetime.now(timezone.utc).isoformat()
    with (OUT/'fresh_inference.log').open('x') as log:
        subprocess.run([str(BASE/'recognize'),str(OUT/'selected_source_manifest.json'),str(OUT/'raw/pages'),str(BASE/'configuration.json')],stdout=log,stderr=subprocess.STDOUT,check=True)
    wall=time.perf_counter()-start;rss=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    rows=[];hashes={}
    for source in manifest:
        assert sha(source['raster_path_absolute'])==source['raster_sha256_actual']
        p=OUT/'raw/pages'/f'{source["page_id"]}.json';raw=read(p);hashes[str(p)]=sha(p)
        assert raw['source']==source and raw['status']=='success'
        rows.append({'cohort':source['cohort'],'page_id':source['page_id'],'document_id':source['file_id'],
                     'original_page_number':source['original_page_number'],'execution_page_number':source['page_number'],
                     'route':'fresh_selected_rescue_original_Apple_Vision_accurate3_uncorrected',
                     'text':raw['page_text'],'regions':raw['lines'],'source_image_sha256':source['raster_sha256_actual'],
                     'source_refs':[{'path':source['raster_path_absolute'],'sha256':source['raster_sha256_actual']},
                                    {'path':source['source_file_path_absolute'],'sha256':source['source_file_sha256_actual']},
                                    {'path':str(p),'sha256':sha(p)}],
                     'raw_ref':{'path':str(p),'sha256':sha(p)},'local_latency_ms':raw['elapsed_sec']*1000,
                     'confidence_calibrated':False,'old_local_text_reads':0,'paid_API_calls':0,'api_request_ids':[]})
    cp=OUT/'fresh_local_observations.jsonl'
    with cp.open('x',encoding='utf8') as f:
        for row in rows:f.write(json.dumps(row,ensure_ascii=False)+'\n')
    write(OUT/'fresh_stage_report.json',{'status':'fresh_inference_complete','started_utc':utc,'ended_utc':datetime.now(timezone.utc).isoformat(),
          'pages':len(rows),'wall_seconds':wall,'sum_page_elapsed_seconds':sum(r['local_latency_ms'] for r in rows)/1000,
          'max_child_RSS_bytes_macOS':rss,'RSS_scope':'subprocess maximum resident set, not total machine memory',
          'output_ref':{'path':str(cp),'sha256':sha(cp)},'raw_output_sha256':hashes,
          'configuration_ref':frozen['configuration_ref'],'preselection_ref':frozen['generic_preselection_ref'],
          'no_prior_local_text_read_by_recognition_stage':True,'network_calls':0,'paid_API_calls':0,
          'complete_fresh_D_plus_rescue_latency_claimed':False,'human_gold_pages':0})
    print({'pages':len(rows),'stage_wall_seconds':wall,'RSS_bytes':rss,'output':str(cp)})
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('action',choices=['prepare','run']);a=p.parse_args()
    prepare() if a.action=='prepare' else run()
