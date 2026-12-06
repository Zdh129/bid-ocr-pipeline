"""Lossless source-coordinate observations and explicit unsupported capabilities.

No reference text or existing OCR result is read by this adapter. Raw Vision
observation ordering is retained. Pixel coordinates are transformed exactly
from API normalized coordinates; no character/word geometry is inferred.
"""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'test_run/v2_cost_round7/apple_vision'

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def read(p):
    return json.loads(Path(p).read_text())

def write(p, value):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    with Path(p).open('x', encoding='utf8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)

def pixels(item, w, h):
    out = dict(item)
    if 'quadrilateral_normalized' in item:
        out['polygon_original_px'] = [[x*w, (1-y)*h] for x, y in item['quadrilateral_normalized']]
    if 'bbox_normalized' in item:
        x, y, a, b = item['bbox_normalized']
        out['bbox_xyxy_original_px'] = [x*w, (1-y-b)*h, (x+a)*w, (1-y)*h]
    out['coordinate_system_original_px'] = 'origin top-left, x right, y down; exact normalized API coordinate transform'
    if 'words' in item:
        out['words'] = [pixels(word, w, h) for word in item['words']]
    return out

def main():
    manifest = read(OUT/'input_manifest.json')
    freeze = read(OUT/'input_freeze.json')
    lock = read(OUT/'full167_protocol_lock.json')
    assert sha(OUT/'input_manifest.json') == lock['input_manifest_sha256'] == freeze['input_manifest_sha256']
    assert sha(OUT/'configuration.json') == lock['configuration_sha256'] == freeze['configuration_sha256']
    assert sha(OUT/'recognize') == lock['compiled_binary_sha256']
    for p, value in freeze['implementation_sha256'].items():
        assert sha(p) == value
    all_pages, observations, raw_hashes, counts = {}, [], {}, Counter()
    latencies, inf_latencies, confidences = [], [], []
    for source in manifest:
        assert sha(source['raster_path_absolute']) == source['raster_sha256_actual']
        raw_path = OUT/'raw/pages'/f'{source["page_id"]}.json'
        raw = read(raw_path)
        assert raw['source'] == source
        assert raw['configuration'] == read(OUT/'configuration.json')
        assert source['identity'] not in all_pages
        raw_hashes[str(raw_path)] = sha(raw_path)
        w, h = raw.get('analysis_width_px'), raw.get('analysis_height_px')
        assert (w, h) == (source['width_px'], source['height_px']), (source['identity'],w,h)
        lines = [pixels(line, w, h) for line in raw['lines']]
        for line in lines:
            assert math.isfinite(line['candidate_confidence']) and 0 <= line['candidate_confidence'] <= 1
            confidences.append(line['candidate_confidence'])
            counts['words'] += len(line['words'])
            counts['words_with_real_API_box'] += sum('bbox_normalized' in word for word in line['words'])
            counts['words_without_API_box'] += sum('bbox_normalized' not in word for word in line['words'])
        counts['lines'] += len(lines)
        counts[raw['status']] += 1
        counts['empty_text_pages'] += not bool(raw['page_text'])
        counts['characters_including_whitespace'] += len(raw['page_text'])
        latencies.append(raw['elapsed_sec'])
        if 'inference_elapsed_sec' in raw:
            inf_latencies.append(raw['inference_elapsed_sec'])
        warning = [
            'All confidence values are actual uncalibrated API outputs; independent word recognition confidence unavailable.',
            'Whole visible OCR text has no semantic body/table/seal partition; no reference-based text removal.',
            'Vision returned reading order is retained, including any table ordering errors.',
            'No table structure, seal detection, key-value association or conflict handling is provided.'
        ]
        row = {
            'schema_version': 'local_observations:1.0.0', 'cohort': source['cohort'],
            'page_id': source['page_id'], 'identity': source['identity'],
            'document_id': source['file_id'], 'page_number': source['page_number'],
            'original_page_number': source.get('original_page_number', source['page_number']),
            'source_selection_id': source.get('source_selection_id'),
            'status': raw['status'], 'text': raw['page_text'], 'page_text': raw['page_text'],
            'sections': None, 'regions': lines, 'tables': None, 'seal': None, 'seals': None, 'fields': None,
            'combined_text_contract': 'All OCR visible text is combined. Text may include recognized seals; no seal/body assignment exists.',
            'capabilities': {'structure': 'unsupported', 'line_geometry': 'supported',
                             'word_substring_geometry': 'supported', 'tables': 'unsupported',
                             'seals': 'unsupported', 'fields': 'unsupported', 'source_provenance': 'supported'},
            'source_refs': [
                {'kind': 'original_raster', 'path': source['raster_path_absolute'], 'sha256': source['raster_sha256_actual'],
                 'cohort': source['cohort'], 'page_id': source['page_id'], 'original_page_number': source.get('original_page_number', source['page_number'])},
                {'kind': 'raw_local_OCR', 'path': str(raw_path), 'sha256': raw_hashes[str(raw_path)]},
                {'kind': 'original_manifest', 'path': source['manifest_path'], 'sha256': freeze['manifests_sha256'][source['manifest_path']]}
            ],
            'source_identity': source, 'route': 'apple_vision_accurate_r3_uncorrected_fullres',
            'configuration_ref': {'path': str(OUT/'configuration.json'), 'sha256': lock['configuration_sha256']},
            'local_latency_ms': raw['elapsed_sec']*1000, 'inference_latency_ms': raw.get('inference_elapsed_sec', 0)*1000,
            'api_request_ids': [], 'paid_API_calls': 0, 'API_CNY': 0, 'network_calls': 0,
            'handoff_page_ref': None, 'confidence_calibrated': False, 'human_reviewed': False,
            'warnings': warning, 'error': raw.get('error')
        }
        observations.append(row)
        all_pages[source['identity']] = row
    assert len(all_pages) == len(manifest) == 167
    p = OUT/'local_observations.jsonl'
    with p.open('x', encoding='utf8') as f:
        for row in observations:
            f.write(json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n')
    write(OUT/'page_text_layout.json', {'pages': all_pages, 'human_gold_pages': 0,
                                       'whole167_real_accuracy': None, 'new_blind_test': False})
    for cohort in ('original', 'external', 'holdout'):
        # Minimal scoring-only compatibility view, explicitly unpartitioned.
        # Production structure/field/seal support is never claimed by this view.
        write(OUT/'scoring_only'/cohort/'prediction.json', {
            'warning': 'Unpartitioned local OCR scoring view; not a production handoff.',
            'pages': {row['page_id']: {'sections': [{'section': 'unpartitioned_visible_text', 'text': row['text']}],
                                     'seal': '', 'source_capabilities': row['capabilities']}
                      for row in observations if row['cohort'] == cohort}})
    write(OUT/'observations_freeze.json', {
        'frozen_utc': datetime.now(timezone.utc).isoformat(),
        'input_manifest_sha256': lock['input_manifest_sha256'], 'configuration_sha256': lock['configuration_sha256'],
        'raw_outputs_sha256': raw_hashes, 'local_observations_sha256': sha(p),
        'page_text_layout_sha256': sha(OUT/'page_text_layout.json'), 'normalizer_sha256': sha(__file__),
        'reference_text_reads_by_recognizer_or_normalizer': 0, 'recognition_after_source_only_freeze': True,
        'reference_usage': 'Existing references may now be read by isolated acceptance scorer; no tuning after this freeze.'})
    summary = {
        'generated_utc': datetime.now(timezone.utc).isoformat(), 'status': 'all167_completed',
        'page_count': 167, 'file_count': 48, 'cohort_pages': dict(Counter(s['cohort'] for s in manifest)),
        'counts': dict(counts), 'actual_API_CNY': 0, 'paid_API_calls': 0, 'network_calls': 0,
        'one_process': True, 'global_configurations_full167': 1,
        'smoke_additional_page_invocations': 6, 'CPU_diagnostic_page_invocations': 1,
        'execution_boundary': lock['execution_boundary'],
        'latency_sec': {'sum_page_elapsed': sum(latencies), 'sum_inference': sum(inf_latencies),
                        'median_page_elapsed': median(latencies), 'min_page_elapsed': min(latencies),
                        'max_page_elapsed': max(latencies),
                        'p95_page_elapsed': sorted(latencies)[math.ceil(.95*len(latencies))-1]},
        'candidate_confidence_uncalibrated': {
            'count': len(confidences), 'min': min(confidences) if confidences else None,
            'median': median(confidences) if confidences else None,
            'fraction_equal_1': sum(c == 1 for c in confidences)/len(confidences) if confidences else None,
            'not_an_accuracy_estimate': True},
        'accuracy': {'human_gold_pages': 0, 'whole167_true_accuracy': None,
                     'silver_scope': 'existing original37/dev3/previousholdout2 only, separately scored after prediction freeze'},
        'known_model_limitations': [
            'macOS bundled model weights opaque; revision3 does not pin a reproducible weight digest.',
            'Requires local Vision/Metal/XPC access; sandbox invocation failed even on CPU.',
            'API confidence is uncalibrated and can be saturated despite mistakes.',
            'Whole text OCR does not assign table cells, stamps, key-value associations or business conflicts.',
            'Returned order can differ from intended row-major table order.',
            'Small/rotated/stylized/handwritten/QR-like image text may be missed or hallucinated.',
            'Foundation word segmentation is not a linguistic ground truth; substring boxes are actual API outputs.',
            'No character boxes or per-word recognition confidence are exposed by this adapter.',
            'Existing original silver references were initially assisted by previous Vision drafts, so recognition-family correlation can favor Vision.'
        ],
        'production_replacement_admission': False,
        'reason': 'Plain text/layout observations require fusion plus independent quality and full structure/seal/source acceptance.'
    }
    write(OUT/'availability_summary.json', summary)
    print(json.dumps(summary, ensure_ascii=False))

if __name__ == '__main__':
    main()
