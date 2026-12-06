"""Source-only, offline, single-process GLM-OCR4bit frozen experiment."""
import os
for k,v in {'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_DATASETS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1','DO_NOT_TRACK':'1','TOKENIZERS_PARALLELISM':'false'}.items():os.environ[k]=v
import argparse,dataclasses,fcntl,hashlib,importlib.metadata,json,platform,resource,sys,time,traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'test_run/v2_cost_round7/mlx_glm'
PROTOCOL=BASE/'protocol_serializationfix_before_GPU.json'
def sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()
def read(p):return json.loads(Path(p).read_text())
def write(p,v):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x',encoding='utf8') as f:json.dump(v,f,ensure_ascii=False,indent=2,default=lambda x:x.tolist() if hasattr(x,'tolist') else str(x))
def run(stage):
    start=time.perf_counter();out=BASE/(stage+'_v3');out.mkdir(parents=True,exist_ok=False)
    freeze=read(PROTOCOL)
    assert sha(__file__)==freeze['runner_sha256']
    for p,s in freeze['frozen_files_sha256'].items():assert sha(p)==s,p
    manifest=read(BASE/'download_manifest.json');assert manifest.get('download_completed') and len(manifest['files'])==10
    for f in manifest['files']:assert sha(f['path'])==f['sha256'] and Path(f['path']).stat().st_size==f['bytes'],f['path']
    source=read(ROOT/'test_run/v2_cost_round7/source_input_manifest.json')['pages'];assert len(source)==167
    selected=source[:2] if stage=='smoke' else source
    assert [r['page_id'] for r in source]==freeze['source_order_page_ids']
    lock=(BASE/'single_GPU_process.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    blocked=[]
    def audit(event,args):
        if event in {'socket.connect','socket.connect_ex','socket.getaddrinfo','socket.sendto'}:
            blocked.append({'event':event,'argument_summary':repr(args)[:300]});raise RuntimeError('Network forbidden during source inference')
    sys.addaudithook(audit)
    import mlx.core as mx
    from mlx_vlm import load,generate
    from mlx_vlm.prompt_utils import apply_chat_template
    import importlib
    dispatch=importlib.import_module('mlx_vlm.generate.dispatch')
    from PIL import Image
    runtime={'python':sys.version,'platform':platform.platform(),'machine':platform.machine(),
             'package_versions':{p:importlib.metadata.version(p) for p in ('mlx','mlx-vlm','transformers','numpy','pillow')},
             'network_disabled_environment':{k:os.environ[k] for k in freeze['offline_environment']},
             'trust_remote_code':False,'local_files_only':True,'device':str(mx.default_device()),
             'single_GPU_process_lock':str(BASE/'single_GPU_process.lock'),'stage':stage}
    write(out/'runtime_before_load.json',runtime)
    t=time.perf_counter()
    try:model,processor=load(str(Path(manifest['model_dir']).resolve()),trust_remote_code=False,local_files_only=True)
    except Exception:
        write(out/'load_failure.json',{'error':traceback.format_exc(),'wall_seconds':time.perf_counter()-start,'blocked_network_attempts':blocked});raise
    mx.eval(model.parameters());mx.synchronize();loadtime=time.perf_counter()-t
    config=read(Path(manifest['model_dir'])/'config.json')
    prompt=apply_chat_template(processor,config,'Text Recognition:',num_images=1)
    write(out/'loaded_runtime.json',{'load_seconds':loadtime,'model_class':type(model).__module__+'.'+type(model).__name__,
        'processor_class':type(processor).__module__+'.'+type(processor).__name__,
        'image_processor_class':type(processor.image_processor).__module__+'.'+type(processor.image_processor).__name__,
        'expanded_prompt':prompt,'expanded_prompt_sha256':hashlib.sha256(prompt.encode()).hexdigest(),
        'processor_defaults':{k:getattr(processor.image_processor,k,None) for k in ['min_pixels','max_pixels','patch_size','merge_size','temporal_patch_size','use_transformers_backend']}})
    captured=[];original_prepare=dispatch.prepare_inputs
    def capture(*args,**kwargs):
        r=original_prepare(*args,**kwargs)
        data={}
        for k,v in r.items():
            data[k]={'shape':list(v.shape),'dtype':str(v.dtype)} if hasattr(v,'shape') else {'type':type(v).__name__}
            if k in {'image_grid_thw','video_grid_thw'} and hasattr(v,'tolist'):data[k]['values']=v.tolist()
        captured.append(data);return r
    dispatch.prepare_inputs=capture
    results=[]
    for order,s in enumerate(selected):
        pid=s['page_id'];image=Path(s['image_path']);assert sha(image)==s['image_sha256'];captured.clear()
        with Image.open(image) as im:size=list(im.size)
        raw={'page_id':pid,'source':s,'source_order':order,'original_size_px':size,'configuration':freeze['configuration'],
             'text':'','status':'error','confidence':None,'word_boxes':None,'line_boxes':None,'regions':None,
             'tables':None,'seals':None,'fields':None,'supported_output_granularity':'page_generated_text_only'}
        t=time.perf_counter();mx.reset_peak_memory()
        try:
            response=generate(model,processor,prompt,image=str(image),max_tokens=4096,temperature=0.0,verbose=False)
            mx.synchronize();raw['status']='success';raw['text']=response.text
            raw['generation_result']={k:v for k,v in dataclasses.asdict(response).items() if k!='text'}
            raw['finish_reason']=response.finish_reason;raw['length_limited']=response.finish_reason=='length' or response.generation_tokens>=4096
        except Exception:raw['error']=traceback.format_exc();raw['finish_reason']=None;raw['length_limited']=None
        raw['local_latency_ms']=(time.perf_counter()-t)*1000
        raw['processor_actual_inputs']=list(captured)
        raw['process_max_RSS_bytes']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        raw['MLX_peak_allocated_bytes']=mx.get_peak_memory();raw['MLX_active_bytes_after']=mx.get_active_memory()
        raw['source_image_sha256_after']=sha(image);assert raw['source_image_sha256_after']==s['image_sha256']
        rp=out/'raw'/f'{pid}.json';write(rp,raw)
        row={'cohort':s['cohort'],'page_id':pid,'document_id':s['file_id'],'page_number':s['page_number'],
             'original_page_number':s['original_page_number'],'text':raw['text'],'route':'local_GLM_OCR4bit_offline_v1',
             'sections':[{'section':'unclassified','text':raw['text']}], 'regions':None,'tables':None,'seal':None,'fields':None,
             'api_request_ids':[],'local_latency_ms':raw['local_latency_ms'],'status':raw['status'],
             'provider_finish_reason':raw['finish_reason'],'length_limited':raw['length_limited'],
             'source_refs':[{'path':str(image),'sha256':s['image_sha256']},{'path':s['source_path'],'sha256':s['source_sha256']},
                            {'path':str(rp),'sha256':sha(rp)},{'path':str(PROTOCOL),'sha256':sha(PROTOCOL)}],
             'capabilities':{'page_text':True,'word_geometry':False,'line_geometry':False,'structured_tables':False,'seal_semantics':False,'calibrated_confidence':False},
             'warnings':['Raw generated text is not a verified layout/table/seal schema.','Unsupported geometry and confidence remain null.','Human gold pages: 0.']}
        results.append(row)
        with (out/'candidate.jsonl').open('a',encoding='utf8') as f:f.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
        print(json.dumps({'stage':stage,'completed':len(results),'total':len(selected),'page_id':pid,'status':raw['status'],
                          'chars':len(raw['text']),'seconds':round(raw['local_latency_ms']/1000,3),'finish_reason':raw['finish_reason'],
                          'generation_tokens':raw.get('generation_result',{}).get('generation_tokens'),'peak_GB':raw['MLX_peak_allocated_bytes']/1e9}),flush=True)
        mx.clear_cache()
    summary={'stage':stage,'pages':len(results),'success':sum(r['status']=='success' for r in results),'empty_text_pages':sum(not r['text'].strip() for r in results),
             'length_limited_pages':sum(r['length_limited'] is True for r in results),'load_seconds':loadtime,
             'page_inference_seconds':sum(r['local_latency_ms'] for r in results)/1000,'whole_stage_wall_seconds':time.perf_counter()-start,
             'process_max_RSS_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'blocked_network_attempts':blocked,
             'API_model_CNY':0,'model_download_bytes':manifest['total_bytes'],'human_gold_pages':0,'full167_accuracy':None,
             'candidate_ref':{'path':str(out/'candidate.jsonl'),'sha256':sha(out/'candidate.jsonl')}}
    write(out/'summary.json',summary);print(json.dumps(summary,ensure_ascii=False),flush=True)

if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--stage',choices=['smoke','full'],required=True);run(a.parse_args().stage)
