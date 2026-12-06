"""Programmatic synthetic truth only; not a benchmark of real bidding material."""
from __future__ import annotations
import hashlib
import importlib.util
import json
from pathlib import Path

from .collect import ROOT,STATE
from .materialize_ocr import parse


def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    truth_path=ROOT/'test_run/v2_cost_round7/geometry_probe/source_truth_before_provider.json'
    truth=read(truth_path)
    scorer_path=ROOT/'repo_fixed/src/baidu_ocr/score.py'
    spec=importlib.util.spec_from_file_location('synthetic_only_score',scorer_path)
    scorer=importlib.util.module_from_spec(spec);spec.loader.exec_module(scorer)
    expected='\n'.join([truth[0]['upright_marker_boxes'][0]['literal'],
                         truth[0]['upright_marker_boxes'][1]['literal']]+
                        [f'SYNTHETIC CALIBRATION LINE {i:02d}'for i in range(1,13)]+
                        [truth[0]['upright_marker_boxes'][2]['literal'],
                         truth[0]['upright_marker_boxes'][3]['literal']])
    providers=[('Baidu_standard',ROOT/'test_run/v2_cost_round7/geometry_probe/actual_raw.json',None)]
    ledger=read(STATE/'ledger.json')['requests']
    for key,rec in ledger.items():
        if rec.get('provider')!='deepseek' or rec['status']!='success':continue
        if not any(r.startswith('R7_DS_SYNTHETIC_ONLY_')for r in rec['request_ids']):continue
        p=STATE/'responses'/(key+'.json');resp=read(p)['response']
        providers.append(('DeepSeek_'+resp['purpose'],p,resp))
    results=[]
    for provider,path,response in providers:
        response=response or read(path)
        for index,page in enumerate(response['pages']):
            raw=page['text'];w,h=truth[index]['image_size']
            _,sections,warnings=parse(raw,w,h)
            text='\n'.join(s['text']for s in sections)
            scores=scorer.score_text(text,expected)
            markers=[{'literal':b['literal'], 'present':scorer.normalize(b['literal']) in scorer.normalize(text)}
                     for b in truth[index]['upright_marker_boxes']]
            results.append({'provider':provider,'page_number':index+1,
                            'source_rotation_CCW':truth[index]['rotation_PIL_positive_CCW'],
                            'scores_natural_upright_reading_order':scores,
                            'exact_corner_markers':markers,'provider_page_angle':page.get('page_angle'),
                            'finish_reason':page.get('finish_reason'),'warnings':warnings,
                            'receipt_path':str(path),'receipt_sha256':sha(path),
                            'source_image_sha256':truth[index]['image_sha256']})
    out=ROOT/'test_run/v2_cost_round7/deepseek/synthetic_protocol/quality_control.json'
    out.write_text(json.dumps({'scope':'4 programmatically generated English marker pages only',
        'real_bidding_pages_tested':0,'truth_origin':'generation script + source geometry frozen before API',
        'source_truth_sha256':sha(truth_path),'scorer_sha256':sha(scorer_path),
        'no_claim_of_real_material_quality':True,'results':results},ensure_ascii=False,indent=2))
    print(json.dumps({'saved':str(out),'synthetic_comparisons':len(results),'real_source_pages':0}))


if __name__=='__main__':main()
