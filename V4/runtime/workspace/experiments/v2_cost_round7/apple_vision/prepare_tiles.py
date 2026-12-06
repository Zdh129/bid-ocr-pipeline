"""Freeze deterministic original-raster tiling and overlap-only deduplication."""
from datetime import datetime,timezone
from pathlib import Path
import hashlib,json
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'test_run/v2_cost_round7/apple_vision'
OUT=BASE/'tiles_2048_overlap128_v1'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    OUT.mkdir(parents=True,exist_ok=True)
    cfg={'config_id':'tiles_2048_overlap128_accurate3_uncorrected_v1','revision':3,'recognition_level':'accurate',
         'recognition_languages':['zh-Hans','en-US'],'uses_language_correction':False,
         'automatically_detects_language':False,'minimum_text_height':0,
         'tile_max_edge_px':2048,'overlap_px':128,'tile_stride_px':1920,
         'tile_generation':'Original integer-pixel CGImage crops, no resampling; origins row-major stride1920, final edge tile truncated.',
         'page_order':'all167 original frozen manifest order','workers':1,'maximum_parallel_tile_requests':1,
         'deduplication':'Only different source tiles with positive intersection; exact Unicode line text and original bbox IoU>=0.7, centers inside tile-overlap rectangle. Keep earliest tile/line. No same-tile merge, no unilateral word deletion.',
         'boundary_conflicts':'Overlapping line bbox from different tiles with IoU>=0.2 and unequal literal text retained in full and queued.',
         'output_order':'retained lines original pixel top,left then tile/line index; raw tile outputs all retained separately',
         'model_confidence':'actual uncalibrated API outputs; no independent word recognition confidence',
         'paid_API_calls':0,'network_calls':0,'reference_reads_by_recognizer':False,
         'smoke':'first global source page only, engineering availability; no cherry-picked scoring subset'}
    with (OUT/'configuration.json').open('x') as f:json.dump(cfg,f,ensure_ascii=False,indent=2)
    code=Path(__file__).resolve().parent
    frozen={'frozen_utc':datetime.now(timezone.utc).isoformat(),'configuration_sha256':sha(OUT/'configuration.json'),
            'input_manifest_path':str(BASE/'input_manifest.json'),'input_manifest_sha256':sha(BASE/'input_manifest.json'),
            'code_sha256':{str(p):sha(p) for p in [code/'recognize_tiles.swift',code/'prepare_tiles.py',code/'merge_tiles.py']},
            'reuse_previous_OCR_for_text':False,'all_source_pages':167,'human_gold_pages':0,'new_blind_test':False}
    with (OUT/'protocol_before_tiled_inference.json').open('x') as f:json.dump(frozen,f,ensure_ascii=False,indent=2)
    print('tiled full167 source/configuration/deduplication protocol frozen')
if __name__=='__main__':main()
