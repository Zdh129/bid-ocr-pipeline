"""Independent source/weight/record integrity, not a quality score."""
import argparse,hashlib,json
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
def read(p):return json.loads(Path(p).read_text())
def sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()
def run(stage):
    base=ROOT/'test_run/v2_cost_round7/mlx_glm';out=base/(stage+'_v3');summary=read(out/'summary.json')
    source=read(ROOT/'test_run/v2_cost_round7/source_input_manifest.json')['pages'];source=source[:2] if stage=='smoke' else source
    candidate=[json.loads(l) for l in (out/'candidate.jsonl').read_text().splitlines()]
    assert [r['page_id'] for r in candidate]==[s['page_id'] for s in source]
    manifest=read(base/'download_manifest.json');download=[]
    for f in manifest['files']:
        assert sha(f['path'])==f['sha256'];download.append({'path':f['path'],'sha256':f['sha256'],'unchanged':True})
    checks=[];counts=Counter();times=[];source_files={s['source_path']:s['source_sha256'] for s in source}
    for p,digest in source_files.items():assert sha(p)==digest,p
    for row,s in zip(candidate,source):
        rawpath=out/'raw'/f'{s["page_id"]}.json';raw=read(rawpath)
        assert raw['source']==s and raw['source_image_sha256_after']==s['image_sha256']==sha(s['image_path'])
        assert row['text']==raw['text']==''.join(x['text'] for x in row['sections'])
        assert row['api_request_ids']==[] and row['tables'] is None and row['seal'] is None and row['regions'] is None and row['fields'] is None
        assert all(raw[x] is None for x in ['word_boxes','line_boxes','confidence','tables','seals','fields'])
        assert any(r['path']==str(rawpath) and r['sha256']==sha(rawpath) for r in row['source_refs'])
        assert row['local_latency_ms']==raw['local_latency_ms']
        counts[raw['status']]+=1;counts['finish_'+str(raw['finish_reason'])]+=1;counts['length_limited']+=row['length_limited'] is True
        grids=[]
        for c in raw['processor_actual_inputs']:
            for g in c.get('image_grid_thw',{}).get('values',[]):grids.append({'grid_thw':g,'processed_width_px':g[2]*14,'processed_height_px':g[1]*14})
        checks.append({'page_id':s['page_id'],'original_page_number':s['original_page_number'],'source_image_sha256':s['image_sha256'],
                       'source_SHA_and_actual_raw_ref_verified':True,'source_size_px':raw['original_size_px'],'native_processed_grids':grids,
                       'actual_page_text_conserved':True,'status':raw['status'],'finish_reason':raw['finish_reason'],
                       'MLX_peak_allocated_bytes':raw['MLX_peak_allocated_bytes'],'process_max_RSS_bytes':raw['process_max_RSS_bytes']})
        times.append(raw['local_latency_ms']/1000)
    assert abs(sum(times)-summary['page_inference_seconds'])<1e-6
    result={'status':'passed','check_scope':'source/weight identity and actual output conservation; not quality or all-visible recall',
            'pages':len(source),'same_order_exact_manifest':True,'counts':dict(counts),'model_files_after_run':download,
            'original_source_files_actual_SHA_verified':source_files,
            'source_and_output_checks':checks,'unsupported_geometry_and_confidence_explicit_null':True,
            'no_new_paid_API':True,'human_gold_pages':0,'full167_quality_claimed':False}
    with (out/'independent_integrity_report.json').open('x',encoding='utf8') as f:json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps({'status':result['status'],'pages':result['pages'],'counts':result['counts']},ensure_ascii=False))
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--stage',choices=['smoke','full'],required=True);run(a.parse_args().stage)
