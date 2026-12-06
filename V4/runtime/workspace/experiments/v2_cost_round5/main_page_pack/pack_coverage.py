"""Pack the coverage actually selected after new original-main observations."""
from __future__ import annotations
import copy
import json
from pathlib import Path
from collections import defaultdict
import hashlib
from PIL import Image
from ocr_suite.core import engine as E, u_gate as G
from experiments.v2_cost_round5.cross_page_pack import plan as P

ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'test_run/v2_cost_round5/main_page_pack/grid9'


def run():
    out=BASE/'causal_coverage_pack';out.mkdir(parents=True,exist_ok=True)
    if (out/'request_plan.json').exists():raise ValueError('Use a new frozen plan')
    protocol={'experiment':'actual_original_main_plus_P2_causal_coverage_pack:1.0',
       'source':'Actual new original main selected coverage; unchanged source main/P2 retained selectors only',
       'detect_direction':'false, source canvases already upright by frozen crop producer; new parameter identity',
       'pixel_mode':'lossless PNG same RGB/L, no resizing/rotation',
       'padding_each_side_px':32,'max_edge':8192,'max_form_conservative':10000000,
       'grouping':'actual request endpoint/full params/mode, coverage phase only',
       'selection_reads_reference_or_prediction':False,'old_eliminated_original_main_not_read':True,
       'geometry_admission':'unique nonoverlapping white32 moat, all word/char/vertex, no clipping',
       'API_calls':0,'quality_verified':False}
    E.write_json(out/'protocol.json',protocol)
    sources={};pinned={};selected_by_cohort={}
    for cohort in ['original','external','holdout']:
        folder=BASE/'staged_v2'/cohort
        selected=G.load_request_plan(folder/'selected_requests.json')
        actual=[r for r in selected if r['kind']=='coverage_retry']
        selected_by_cohort[cohort]=[r['request_id'] for r in actual]
        stable=ROOT/'test_run/v2_cost_round4/integrated_1_1/runs'/cohort
        config=E.read_json(stable/'worker_config.json');api=E.read_json(config['supplemental_plan'])
        src=Path(api['source_plan']);src=src if src.is_absolute() else Path(config['supplemental_plan']).parent/src
        old_meta={r['request_id']:r for r in E.read_json(src)['requests']}
        for f in [folder/'selected_requests.json',folder/'execution_contract.json',src]:pinned[str(f)]=E.sha(f)
        for req in actual:
            key,identity=G.identity(req)
            if E.sha(req['image_path'])!=req['input_sha256']:raise ValueError('Actual coverage bitmap changed')
            with Image.open(req['image_path']) as image:w,h=image.size;mode=image.mode
            if mode not in ['L','RGB']:raise ValueError('Pixel mode unsupported')
            value=sources.setdefault(key,{'source_key':key,'identity':identity,'image_path':req['image_path'],
               'input_sha256':req['input_sha256'],'width':w,'height':h,'mode':mode,
               'form_encoded_bytes':P.form_bytes(Path(req['image_path']).read_bytes(),req['params']),
               'aliases':[],'kind':'coverage_retry','variants':[]})
            # New source contains its actual metas/scale; old retained sources
            # still use their verified frozen producer metadata.
            meta=req if req['request_id'].startswith('R5MC_') else old_meta[req['request_id']]
            value['aliases'].append({'cohort':cohort,'request':req,'source':meta})
    groups=defaultdict(list)
    for source in sources.values():
        params={**source['identity']['params'],'detect_direction':'false'}
        group=json.dumps({'endpoint':'accurate','params':params,'mode':source['mode']},sort_keys=True)
        groups[group].append(source)
    requests=[];placements=[]
    for n,(group,values) in enumerate(sorted(groups.items()),1):
        params=json.loads(group)['params']
        actual=[]
        for b in P.pack(values):actual.extend(P.encode_split(b))
        for i,(b,image,raw,size) in enumerate(actual,1):
            rid=f'R5_COV_CAUSAL_{n:02d}_{i:03d}'
            path=out/'images'/(rid+'.png');path.parent.mkdir(exist_ok=True);path.write_bytes(raw)
            # Check both the final encoded pixels and physical isolation moat.
            with Image.open(path) as mosaic:
                for item in b.placed:
                    source=item['source'];x,y=item['x'],item['y'];box=[x,y,x+source['width'],y+source['height']]
                    with Image.open(source['image_path']) as tile:
                        if mosaic.crop(box).tobytes()!=tile.tobytes():raise ValueError('Packed source pixels changed')
                    placements.append({'packed_request_id':rid,'source_key':source['source_key'],'mosaic_box':box,
                       'source_box':[0,0,source['width'],source['height']],
                       'source_to_mosaic':{'scale_x':1,'scale_y':1,'translate_x':x,'translate_y':y,'rotation':0},'source':source})
            requests.append({'request_id':rid,'kind':'packed_causal_coverage','endpoint':'accurate','params':params,
               'image_path':str(path),'input_sha256':hashlib.sha256(raw).hexdigest(),
               'request_width':image.width,'request_height':image.height,'form_encoded_bytes':P.form_bytes(raw,params),
               'api_raw_output':str(out/'api_raw'/(rid+'.json')),'source_unique_requests':len(b.placed)})
            image.close()
    E.write_json(out/'mapping.json',{'placements':placements})
    E.write_json(out/'request_plan.json',{'requests':requests,'source_files_pinned':pinned,'protocol_sha256':E.sha(out/'protocol.json')})
    report={'unique_actual_source_canvases':len(sources),'new_packed_calls':len(requests),'max_collection_CNY':len(requests)*.04,
       'source_pixels_exact':True,'selected_source_ids_by_cohort':selected_by_cohort,
       'plan_sha256':E.sha(out/'request_plan.json'),'mapping_sha256':E.sha(out/'mapping.json'),
       'provider_receipts_read':False,'source_main_reselection_actual':True,'quality_verified':False}
    E.write_json(out/'planning_report.json',report)
    print(json.dumps({k:v for k,v in report.items() if k!='selected_source_ids_by_cohort'},ensure_ascii=False))


if __name__=='__main__':run()
