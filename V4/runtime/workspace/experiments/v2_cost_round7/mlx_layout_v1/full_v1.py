"""Six fixed source-order layout smoke pages, no OCR or cloud calls."""
import os
for k in ('HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE','HF_HUB_DISABLE_TELEMETRY','DO_NOT_TRACK'):os.environ[k]='1'
import fcntl,hashlib,json,resource,sys,time,traceback
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
SOURCE_BASE=ROOT/'test_run/v2_cost_round7/mlx_layout_v1'
BASE=SOURCE_BASE/'full_v1'
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):
    p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x',encoding='utf8') as f:json.dump(v,f,ensure_ascii=False,indent=2)
def main():
    protocol=read(BASE/'protocol_before_inference.json');assert sha(__file__)==protocol['code_sha256']
    for p,digest in protocol['frozen_files_sha256'].items():assert sha(p)==digest,p
    manifest=read(SOURCE_BASE/'download_manifest.json');assert manifest['status']=='download_completed_and_verified'
    for f in manifest['files']:assert sha(f['path'])==f['sha256']
    lock=(BASE/'single_local_Metal_process.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    network=[]
    def audit(event,args):
        if event in {'socket.connect','socket.connect_ex','socket.getaddrinfo','socket.sendto'}:network.append(event);raise RuntimeError('Offline local detector; network denied')
    sys.addaudithook(audit)
    start=time.perf_counter();cpu0=resource.getrusage(resource.RUSAGE_SELF)
    import mlx.core as mx
    import numpy as np
    from PIL import Image
    from mlx_vlm.utils import load_model
    from mlx_vlm.models.pp_doclayout_v3.decoder import decode_order
    t=time.perf_counter()
    try:model=load_model(SOURCE_BASE/'official_model',lazy=False,strict=True,trust_remote_code=False,local_files_only=True)
    except Exception:
        write(BASE/'load_failure.json',{'error':traceback.format_exc(),'private_inputs_uploaded':False,'paid_API_calls':0});raise
    model.eval();mx.eval(model.parameters());mx.synchronize();load_seconds=time.perf_counter()-t
    config=read(SOURCE_BASE/'official_model/config.json');yml=(SOURCE_BASE/'official_model/inference.yml').read_text();labels=yml.split('label_list:\n',1)[1].split('Hpi:',1)[0];canonical=[line[2:] for line in labels.splitlines() if line.startswith('- ')]
    assert len(canonical)==25 and canonical[20]=='seal' and canonical[21]=='table'
    rows=[];classes=Counter();Wmodel=Hmodel=800
    for order,s in enumerate(protocol['selected_source_pages']):
        assert sha(s['image_path'])==s['image_sha256'] and sha(s['source_path'])==s['source_sha256'];pid=s['page_id'];t=time.perf_counter();mx.reset_peak_memory()
        with Image.open(s['image_path']) as image:
            W,H=image.size;image=image.convert('RGB').resize((Wmodel,Hmodel),Image.Resampling.BICUBIC);pixels=np.asarray(image).astype(np.float32)/255.0
        out=model(mx.array(pixels)[None,...]);mx.eval(out);mx.synchronize()
        arrays={k:np.array(v.astype(mx.float32)) for k,v in out.items()};assert set(arrays)=={'logits','pred_boxes','order_logits'}
        raw=BASE/'raw_tensors'/f'{pid}.npz';raw.parent.mkdir(parents=True,exist_ok=True);np.savez_compressed(raw,**arrays)
        scores=1.0/(1.0+np.exp(-arrays['logits'][0]));best=scores.max(axis=-1);ids=scores.argmax(axis=-1);keep=np.nonzero(best>.5)[0]
        sequence=np.array(decode_order(out['order_logits'][0][mx.array(keep)][:,mx.array(keep)])).tolist() if len(keep) else []
        assert sorted(sequence)==list(range(len(keep)));rank={int(keep[pos]):i+1 for i,pos in enumerate(sequence)}
        detections=[]
        for qi in keep:
            cx,cy,w,h=map(float,arrays['pred_boxes'][0,qi]);xyxy=[cx-w/2,cy-h/2,cx+w/2,cy+h/2];box=[xyxy[0]*W,xyxy[1]*H,xyxy[2]*W,xyxy[3]*H];label=int(ids[qi]);classes[canonical[label]]+=1
            detections.append({'query_index':int(qi),'class_id':label,'model_config_label':config['id2label'][str(label)],'official_inference_yml_label':canonical[label],
                  'score_actual_sigmoid_max_class':float(best[qi]),'score_calibrated':False,'reading_order':rank[int(qi)],
                  'bbox_model_normalized_xyxy_unrounded':xyxy,'bbox_original_source_px_unrounded':box,
                  'source_bounds_valid':all(np.isfinite(box)) and 0<=box[0]<=box[2]<=W and 0<=box[1]<=box[3]<=H,
                  'clipped':False,'text':None,'recognition_confidence':None,'seal_transcription':None,'table_cells':None,'segmentation_mask':None})
        elapsed=time.perf_counter()-t
        result={'page_id':pid,'cohort':s['cohort'],'source':s,'source_order_in_smoke':order,'original_page_number':s['original_page_number'],'source_image_sha256_after':sha(s['image_path']),
                'status':'success','raw_tensor_ref':{'path':str(raw),'sha256':sha(raw)},'actual_tensor_shapes':{k:list(v.shape) for k,v in arrays.items()},
                'detections_query_order':detections,'detections_reading_order_query_indices':[int(keep[pos]) for pos in sequence],
                'native_input':{'width_px':800,'height_px':800,'RGB':True,'dtype':'float32','rescale':'/255','interpolation':'Pillow BICUBIC','aspect_ratio_preserved':False,
                    'recipe':'official preprocessor_config.json 800x800; differs from native detect default1024; custom adapter follows native top1 postprocessing'},
                'source_frame':{'width':W,'height':H,'unit':'px','coordinate_basis_dpi':s['raster_dpi']},
                'input_to_source_affine_3x3':[[W/800,0,0],[0,H/800,0],[0,0,1]],'source_to_input_affine_3x3':[[800/W,0,0],[0,800/H,0],[0,0,1]],
                'local_latency_seconds':elapsed,'MLX_peak_allocated_bytes':mx.get_peak_memory(),'process_RSS_peak_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                'capabilities':{'region_detection':'model_output_only_unvalidated','reading_order':'model_output_only_unvalidated','seal_localization':'model_output_only_unvalidated','seal_transcription':'unsupported','OCR_text':'unsupported','cell_grid':'unsupported','output_masks':'unsupported_by_native_forward'},
                'paid_API_calls':0,'new_human_gold':0,'empty_seal_predictions_do_not_prove_absence':True}
        assert result['source_image_sha256_after']==s['image_sha256'];write(BASE/'layout_raw'/f'{pid}.json',result);rows.append(result);mx.clear_cache()
        print(json.dumps({'page_id':pid,'detections':len(detections),'seal_candidates':sum(d['class_id']==20 for d in detections),'seconds':round(elapsed,3)}),flush=True)
    cpu1=resource.getrusage(resource.RUSAGE_SELF);summary={'status':'full167_layout_only_complete','pages':len(rows),'not_full167':False,'selected_ids':[r['page_id'] for r in rows],
        'load_seconds':load_seconds,'whole_stage_wall_seconds':time.perf_counter()-start,'sum_page_latency_seconds':sum(r['local_latency_seconds'] for r in rows),
        'CPU_user_seconds':cpu1.ru_utime-cpu0.ru_utime,'CPU_system_seconds':cpu1.ru_stime-cpu0.ru_stime,'process_RSS_peak_bytes':cpu1.ru_maxrss,
        'MLX_peak_allocated_bytes_max':max(r['MLX_peak_allocated_bytes'] for r in rows),'detected_classes_counts':dict(classes),'all_active_boxes_in_source_bounds':all(d['source_bounds_valid'] for r in rows for d in r['detections_query_order']),
        'reading_order_permutations_valid':True,'network_attempts':network,'private_corpus_upload':False,'paid_API_calls':0,'OCR_or_seal_text_recognition_performed':False,
        'quality_accuracy_established':False,'can_replace_3057_ROI_or_Flash179_order':False}
    write(BASE/'layout_summary.json',summary);print(json.dumps(summary,ensure_ascii=False),flush=True)
if __name__=='__main__':main()
