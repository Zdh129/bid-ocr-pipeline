"""Strict overlap/literal line deduplication, actual geometry to original pixels."""
from collections import Counter
from datetime import datetime,timezone
import copy,hashlib,json,math
from pathlib import Path
from statistics import median
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'test_run/v2_cost_round7/apple_vision'
OUT=BASE/'tiles_2048_overlap128_v1'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text())
def write(p,v):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x',encoding='utf8') as f:json.dump(v,f,ensure_ascii=False,indent=2)
def area(b):return max(0,b[2]-b[0])*max(0,b[3]-b[1])
def intersection(a,b):return [max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])]
def center_inside(a,b):return b[0]<=(a[0]+a[2])/2<=b[2] and b[1]<=(a[1]+a[3])/2<=b[3]
def transform(v,tile,w,h):
    out=copy.deepcopy(v);x,y,tw,th=tile
    if 'bbox_normalized' in v:
        bx,by,bw,bh=v['bbox_normalized'];box=[x+bx*tw,y+(1-by-bh)*th,x+(bx+bw)*tw,y+(1-by)*th]
        out['bbox_xyxy_original_px']=box
        out['bbox_normalized_tile']=v['bbox_normalized']
        out['bbox_normalized']=[box[0]/w,1-box[3]/h,(box[2]-box[0])/w,(box[3]-box[1])/h]
    if 'quadrilateral_normalized' in v:
        poly=[[x+px*tw,y+(1-py)*th] for px,py in v['quadrilateral_normalized']]
        out['polygon_original_px']=poly;out['quadrilateral_normalized_tile']=v['quadrilateral_normalized']
        out['quadrilateral_normalized']=[[px/w,1-py/h] for px,py in poly]
    if 'words' in v:out['words']=[transform(a,tile,w,h) for a in v['words']]
    return out
def main():
    protocol=read(OUT/'protocol_before_tiled_inference.json')
    assert sha(BASE/'input_manifest.json')==protocol['input_manifest_sha256']
    assert sha(OUT/'configuration.json')==protocol['configuration_sha256']
    for p,v in protocol['code_sha256'].items():assert sha(p)==v,p
    pages=[];counts=Counter();latencies=[];raw_hashes={};all_conflicts=[]
    for source in read(BASE/'input_manifest.json'):
        pid=source['page_id'];rawpath=OUT/'raw_tiles/pages'/f'{pid}.json';raw=read(rawpath);raw_hashes[str(rawpath)]=sha(rawpath)
        assert sha(source['raster_path_absolute'])==source['raster_sha256_actual']
        w,h=raw['analysis_width_px'],raw['analysis_height_px'];lines=[];tile_rects={}
        for tile in raw['tiles']:
            tx,ty,tw,th=tile['tile_rect_original_px'];tile_rects[tile['tile_id']]=[tx,ty,tx+tw,ty+th]
            for line in tile['lines']:
                out=transform(line,tile['tile_rect_original_px'],w,h)
                out['raw_tile_line_id']=tile['tile_id']+'/'+line['line_id'];out['tile_id']=tile['tile_id'];lines.append(out)
        kept=[];deleted=[];conflicts=[]
        for line in lines:
            matches=[]
            for previous in kept:
                if previous['tile_id']==line['tile_id']:continue
                overlap=intersection(tile_rects[previous['tile_id']],tile_rects[line['tile_id']])
                if area(overlap)<=0:continue
                a,b=previous['bbox_xyxy_original_px'],line['bbox_xyxy_original_px']
                if not center_inside(a,overlap) or not center_inside(b,overlap):continue
                common=area(intersection(a,b));iou=common/max(area(a)+area(b)-common,1e-10)
                if line['text']==previous['text'] and iou>=.7:matches.append(previous)
                elif line['text']!=previous['text'] and iou>=.2:
                    conflicts.append({'kept_raw_tile_line':previous['raw_tile_line_id'],'new_raw_tile_line':line['raw_tile_line_id'],
                                      'left_text':previous['text'],'right_text':line['text'],'bbox_IoU':iou,
                                      'left_bbox_original_px':a,'right_bbox_original_px':b,'decision':'both_retained_pending_review'})
            if matches:
                owner=matches[0]
                deleted.append({'removed_raw_tile_line_id':line['raw_tile_line_id'],'kept_raw_tile_line_id':owner['raw_tile_line_id'],
                                'text':line['text'],'original_bbox':line['bbox_xyxy_original_px'],'reason':'exact_literal_and_IoU_ge_0.7_within_tile_overlap',
                                'characters_deduplicated':len(line['text'])})
            else:kept.append(line)
        kept.sort(key=lambda a:(a['bbox_xyxy_original_px'][1],a['bbox_xyxy_original_px'][0],a['raw_tile_line_id']))
        for index,line in enumerate(kept):line['line_id']=f'L{index+1:04d}'
        assert len(kept)+len(deleted)==len(lines)
        text='\n'.join(line['text'] for line in kept)
        dedup_audit={'page_id':pid,'raw_tile_lines':len(lines),'retained_lines':len(kept),'exact_overlap_deduplicated_lines':deleted,
                     'boundary_conflicts_both_retained':conflicts,'all_nonduplicate_lines_retained':True,
                     'retained_character_count':sum(len(l['text']) for l in kept),'deduplicated_character_count':sum(d['characters_deduplicated'] for d in deleted),
                     'raw_character_count':sum(len(l['text']) for l in lines)}
        assert dedup_audit['retained_character_count']+dedup_audit['deduplicated_character_count']==dedup_audit['raw_character_count']
        ap=OUT/'dedup_audits'/f'{pid}.json';write(ap,dedup_audit)
        normalized={'source':source,'configuration':read(OUT/'configuration.json'),'status':raw['status'],
                    'analysis_width_px':w,'analysis_height_px':h,'lines':kept,'page_text':text,
                    'elapsed_sec':raw['elapsed_sec'],'confidence_calibrated':False,'raw_tiles_ref':{'path':str(rawpath),'sha256':sha(rawpath)},
                    'deduplication_audit_ref':{'path':str(ap),'sha256':sha(ap)}}
        np=OUT/'merged_raw/pages'/f'{pid}.json';write(np,normalized)
        row={'cohort':source['cohort'],'page_id':pid,'document_id':source['file_id'],
             'page_number':source.get('original_page_number',source['page_number']),
             'text':text,'regions':kept,'tables':None,'seal':None,'seals':None,'fields':None,
             'capabilities':{'structure':'unsupported','tables':'unsupported','seals':'unsupported','fields':'unsupported','source_provenance':'supported'},
             'route':'Vision_tiles2048_overlap128_local_only_v1','local_latency_ms':raw['elapsed_sec']*1000,'api_request_ids':[],
             'source_refs':[{'path':source['raster_path_absolute'],'sha256':source['raster_sha256_actual']},
                            {'path':str(rawpath),'sha256':sha(rawpath)},{'path':str(np),'sha256':sha(np)},{'path':str(ap),'sha256':sha(ap)}],
             'confidence_calibrated':False,'new_API_calls':0,
             'warnings':['All returned text is unpartitioned, body-only scoring is exploratory scope mismatch.',
                         'Only exact literal overlap lines deduplicated; unilateral/conflicting fragments remain visible.',
                         'No independent word recognition confidence, semantic table or seal capability.']}
        pages.append(row);latencies.append(raw['elapsed_sec'])
        counts.update({'pages':1,'tiles':len(raw['tiles']),'tile_failures':sum(t['status']!='success' for t in raw['tiles']),
                       'raw_lines':len(lines),'retained_lines':len(kept),'deduplicated_lines':len(deleted),
                       'boundary_conflicts':len(conflicts),'empty_text_pages':not bool(text),'words':sum(len(l['words']) for l in kept)})
        if conflicts:all_conflicts.append({'cohort':source['cohort'],'page_id':pid,'conflicts':conflicts})
    cp=OUT/'local_observations.jsonl'
    with cp.open('x',encoding='utf8') as f:
        for row in pages:f.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
    write(OUT/'boundary_conflict_queue.json',all_conflicts)
    write(OUT/'observations_freeze.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'candidate_sha256':sha(cp),
          'protocol_sha256':sha(OUT/'protocol_before_tiled_inference.json'),'raw_tile_outputs_sha256':raw_hashes,
          'counts':dict(counts),'latency_sec':{'sum_page_elapsed':sum(latencies),'median':median(latencies),'p95':sorted(latencies)[math.ceil(.95*len(latencies))-1]},
          'source_image_resampling':False,'all_nonduplicate_lines_retained':True,'new_API_calls':0,'human_gold_pages':0,
          'real_accuracy_all167':None,'new_blind_test':False})
    print(json.dumps({'counts':dict(counts),'sum_page_elapsed_sec':sum(latencies)}))
if __name__=='__main__':main()
