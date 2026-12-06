"""Prepare only dynamically selected original-main source tiles, never OCR them.

Original coverage belongs to a later causal stage and is deliberately excluded.
The new plan cannot claim an original single-page receipt identity.
"""
import argparse
import copy
from collections import defaultdict
import json
from pathlib import Path
from PIL import Image
from ocr_suite.core import engine as E,u_gate as G
from experiments.v2_cost_round5.cross_page_pack import plan as P
from ..run import deny_original_raw
from .run import BASE,ROOT,select

PROTOCOL={
 'name':'selected_original_recovery_main_pack:1.0','development_after_seen_failure_analysis':True,
 'selection':'Recompute own actual S6 to own first-final content-risk plus existing tax-form consumer condition before any original observation; no previous page list',
 'causal_stage':'Original main only; original coverage must be freshly selected after actual new packed main',
 'source_pixels':'Exact original main submitted input pixels, no resize/rotation/reencode tile; mosaic is lossless PNG',
 'new_params':'Full original params except detect_direction=false; distinct actual parent identity',
 'whole_word_ownership':'Every word,char,vertex entirely in a unique own tile+32px white halo; failures keep entire request and pay actual single fallback',
 'quality_guard':'Later retained B/P2 source anchors and own S6, not old final/reference; full167 validation required',
 'cost':'Every attempted physical parent and source fallback counts; no cache/free-tier discount',
 'new_API_calls':0,'quality_admitted':False,
}


def prepare(firstpass,output,gate_kind='all_alnum_or_tax'):
    E.install_offline_guard();E.prepare_modules(ROOT/'repo_fixed');import v3_layers as V
    firstpass=Path(firstpass).resolve();output=Path(output).resolve()
    if not output.is_relative_to((BASE/'adaptive_original_recovery').resolve()) or output.exists():raise ValueError('Use fresh output inside adaptive recovery')
    pinned={};sources={};decisions={};all_main=[]
    for cohort in ['original','external','holdout']:
        cfg=E.read_json(firstpass/cohort/'config.json');requests=G.load_request_plan(cfg['request_plan'])
        true_contract=E.contract(cfg['contract'])
        with deny_original_raw(cfg['all_original_raw_prefixes']):
            for sg in true_contract['segments']:
                work=firstpass/cohort/'intermediate'/sg['tag'];s6file=work/'round3_steps.json';predfile=work/'prediction.json'
                s6=E.read_json(s6file)['S6_竖排融合'];pred=E.read_json(predfile)['pages']
                pinned.update({str(p):E.sha(p) for p in [firstpass/cohort/'config.json',Path(cfg['contract']),Path(cfg['request_plan']),s6file,predfile]})
                for q,pid in sg['page_map'].items():
                    decision=select(s6[q],pred[pid],gate_kind,V.is_tax_form);decisions[pid]={'cohort':cohort,'tag':sg['tag'],'local_page':q,**decision}
                    if not decision['selected']:continue
                    req=next(r for r in requests if r.get('file_id',r.get('segment'))==sg['tag'] and r['kind']=='scheme_a_main' and '_orig_scheme_a_' in r['request_id'] and int(r['page'])==int(q))
                    all_main.append(req)
                    if req['endpoint']!='accurate':raise ValueError('General endpoint requires an independently preregistered provider protocol')
                    if E.sha(req['image_path'])!=req['input_sha256']:raise ValueError('Original submitted bitmap changed')
                    params={**req['params'],'detect_direction':'false'};key,identity=G.identity({**req,'params':params})
                    with Image.open(req['image_path']) as tile:size,mode=tile.size,tile.mode
                    if mode not in ['RGB','L']:raise ValueError('No implicit source pixel-mode conversion')
                    value=sources.setdefault(key,{'source_key':key,'identity':identity,'image_path':req['image_path'],'input_sha256':req['input_sha256'],
                        'width':size[0],'height':size[1],'mode':mode,'form_encoded_bytes':P.form_bytes(Path(req['image_path']).read_bytes(),params),
                        'kind':'original_recovery_main','variants':['none'],'packing_group':json.dumps({'endpoint':req['endpoint'],'params':params,'mode':mode},sort_keys=True),'aliases':[]})
                    value['aliases'].append({'cohort':cohort,'request':copy.deepcopy(req),'page_id':pid,'risk_decision':decision,
                        'actual_request_role':'proposed_packed_original_main_tile_not_original_single_receipt'})
    output.mkdir(parents=True);E.write_json(output/'protocol_before_receipts.json',PROTOCOL)
    E.write_json(output/'risk_decisions_before_original_observations.json',{'firstpass':str(firstpass),'gate_kind':gate_kind,'decisions':decisions,'pinned':pinned,'original_observations_read':False})
    groups=defaultdict(list);retained_single_sources=[]
    for source in sources.values():
        if max(source['width'],source['height'])+128>P.MAX_EDGE:
            retained_single_sources.append(source)
        else:
            standalone=P.pack([source])[0];image,raw,form_size=P.encode_bin(standalone);image.close()
            if form_size>P.MAX_FORM:retained_single_sources.append(source)
            else:groups[source['packing_group']].append(source)
    requests=[];placements=[]
    for gi,(group,values) in enumerate(sorted(groups.items()),1):
        packed=[]
        for bin_ in P.pack(values):packed.extend(P.encode_split(bin_))
        for number,(bin_,image,raw,form_size) in enumerate(packed,1):
            rid=f'R6_REC_MAIN_g{gi:02d}_{number:03d}';path=output/'images'/(rid+'.png');path.parent.mkdir(exist_ok=True);path.write_bytes(raw)
            with Image.open(path) as bitmap:
                bitmap.load()
                for placed in bin_.placed:
                    source=placed['source'];box=[placed['x'],placed['y'],placed['x']+source['width'],placed['y']+source['height']]
                    with Image.open(source['image_path']) as original:
                        if bitmap.crop(box).tobytes()!=original.tobytes():raise ValueError('Lossless original-main source pixels changed')
                    placements.append({'packed_request_id':rid,'source_key':source['source_key'],'mosaic_box':box,'source':source,
                        'source_to_mosaic':{'scale_x':1,'scale_y':1,'translate_x':placed['x'],'translate_y':placed['y'],'rotation':0}})
            params=bin_.placed[0]['source']['identity']['params']
            requests.append({'request_id':rid,'kind':'packed_risk_selected_original_main','endpoint':'accurate','params':params,'segment':'R6_REC_MAIN','page':0,
                'image_path':str(path),'canonical_image_path':str(path),'input_sha256':E.sha(path),'canonical_sha256':E.sha(path),
                'request_width':image.width,'request_height':image.height,'canonical_width':image.width,'canonical_height':image.height,
                'scale_to_canonical':{'x':1,'y':1},'form_encoded_bytes':form_size,'form_byte_limit':P.MAX_FORM,'longest_edge_limit':P.MAX_EDGE,
                'api_raw_output':str(output/'api_raw'/(rid+'.json')),'canonical_raw_output':str(output/'canonical'/(rid+'.json'))})
            image.close()
    E.write_json(output/'request_plan.json',{'protocol':PROTOCOL,'source_files_pinned':pinned,'requests':requests})
    E.write_json(output/'mapping.json',{'protocol':PROTOCOL,'placements':placements})
    E.write_json(output/'retained_geometry_single_sources.json',{'sources':retained_single_sources,'reason':'Full submitted pixels plus moat exceed edge bound or lossless PNG singleton exceeds form bound; never silently resize or reencode lossy'})
    if any(E.sha(p)!=sha for p,sha in pinned.items()):raise ValueError('Risk source changed while preparing')
    report={'status':'source_only_plan_no_API','selected_logical_original_pages':sum(d['selected'] for d in decisions.values()),'unique_source_tiles':len(sources),
        'new_packed_main_requests':len(requests),'new_main_collection_max_CNY':len(requests)*.04,
        'retained_geometry_single_source_count':len(retained_single_sources),
        'retained_geometry_single_CNY':sum(G.price_fen(s['aliases'][0]['request']) for s in retained_single_sources)/100,
        'all_single_original_main_CNY':sum(G.price_fen(r) for r in {G.identity(r)[0]:r for r in all_main}.values())/100,
        'original_coverage_not_selected_yet':True,'cold_upper_with_all_single_fallback_CNY':len(requests)*.04+sum(G.price_fen(r) for r in {G.identity(r)[0]:r for r in all_main}.values())/100,
        'plan_sha256':E.sha(output/'request_plan.json'),'mapping_sha256':E.sha(output/'mapping.json'),'new_API_calls':0,'quality_admitted':False}
    E.write_json(output/'planning_report.json',report);print(report);return report


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--firstpass',required=True);p.add_argument('--out',required=True);p.add_argument('--gate-kind',choices=['critical_or_tax','all_alnum_or_tax'],default='all_alnum_or_tax');a=p.parse_args();prepare(a.firstpass,a.out,a.gate_kind)
