"""Loss-preserving observations from actual official OCR receipts, never a gold reader.

Provider layout labels and boxes remain source evidence, not calibrated confidence
or a promise of a complete generation handoff. Unparsed output is retained.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from html.parser import HTMLParser
from pathlib import Path
import re

from .collect import ROOT, STATE, identity, settle_cost


def read(path):
    return json.loads(Path(path).read_text())


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class VisibleHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {'br', 'tr', 'p', 'div'}:
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in {'td', 'th', 'tr', 'p', 'div'}:
            self.parts.append('\n')

    def handle_data(self, data):
        self.parts.append(data)


SPECIAL = re.compile(r'<[｜|]([^<>]*?)[｜|]>')
REGION = re.compile(
    r'<[｜|]ref[｜|]>(.*?)<[｜|]/ref[｜|]>\s*'
    r'<[｜|]box[｜|]>(.*?)<[｜|]/box[｜|]>', re.S)


def visible(text):
    """Remove provider control markers, not the content following a marker."""
    parser = VisibleHTML()
    parser.feed(SPECIAL.sub('', text))
    return ''.join(parser.parts)


def parse(raw, width, height):
    # Interpret only the documented tag grammar. Everything else remains raw.
    matches = list(REGION.finditer(raw))
    regions = []
    warnings = []
    lead = raw[:matches[0].start()] if matches else raw
    sections = []
    if lead.strip():
        sections.append({'section': 'unclassified', 'text': visible(lead),
                         'raw_start': 0, 'raw_end': len(lead)})
    for index, match in enumerate(matches):
        stop = matches[index+1].start() if index+1 < len(matches) else len(raw)
        label = match.group(1)
        content = raw[match.end():stop]
        boxes = None
        try:
            boxes = json.loads(match.group(2))
            if not isinstance(boxes, list) or not boxes:
                raise ValueError('empty boxes')
            if any(not isinstance(b, list) or len(b) != 4 or
                   any(type(v) not in (int, float) or not 0 <= v <= 1000 for v in b)
                   or b[0] > b[2] or b[1] > b[3] for b in boxes):
                raise ValueError('invalid normalized geometry')
        except (ValueError, TypeError):
            boxes = None
            warnings.append('unparsed_provider_box_'+str(index))
        region = {
            'region_id': f'DS_R{index+1:04d}', 'provider_label': label,
            'provider_box_raw': match.group(2),
            'bbox_normalized_0_1000': boxes,
            'boxes_original_px': [[b[0]*width/1000, b[1]*height/1000,
                                   b[2]*width/1000, b[3]*height/1000]
                                  for b in boxes] if boxes else None,
            'text': visible(content), 'raw_content': content,
            'raw_start': match.start(), 'raw_content_start': match.end(),
            'raw_end': stop, 'confidence': None,
            'confidence_status': 'provider exposes no calibrated recognition confidence',
        }
        regions.append(region)
        # A class named "text" or "table" is evidence. It is not enough to
        # declare all body/seal scopes complete; score this as combined output.
        sections.append({'section': 'unclassified', 'text': region['text'],
                         'source_region_id': region['region_id']})
    rebuilt = lead + ''.join(raw[m.start():(matches[i+1].start() if i+1 < len(matches) else len(raw))]
                              for i, m in enumerate(matches))
    if rebuilt != raw:
        raise AssertionError('raw conservation failed')
    return regions, sections, warnings


def materialize(plan_path, output):
    plan_path = Path(plan_path).resolve()
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    if (output/'candidate.jsonl').exists():
        raise ValueError('Use a fresh immutable output directory')
    source = {p['page_id']: p for p in read(ROOT/'test_run/v2_cost_round7/source_input_manifest.json')['pages']}
    ledger = read(STATE/'ledger.json')['requests']
    result = []
    missing = []
    truncated = []
    receipts = {}
    exact_total = 0
    for request in read(plan_path)['requests']:
        key, expected_identity = identity(request)
        record = ledger.get(key)
        if not record or record['status'] != 'success':
            missing.append(request['request_id'])
            continue
        receipt_path = STATE/'responses'/(key+'.json')
        if sha(receipt_path) != record['response_sha256']:
            raise ValueError('actual receipt SHA mismatch')
        receipt = read(receipt_path)
        if receipt['identity'] != expected_identity:
            raise ValueError('actual request identity mismatch')
        response = receipt['response']
        if response['purpose'] != request['params']['purpose']:
            raise ValueError('actual purpose mismatch')
        exact, _ = settle_cost(request, response)
        exact_total += exact
        receipts[key] = {'path': str(receipt_path), 'sha256': sha(receipt_path),
                         'request_id': request['request_id'], 'physical_key': key,
                         'actual_page_count': response['page_count'],
                         'cold_modeled_API_CNY': str(exact)}
        for actual_page in response['pages']:
            pid = request['page_map'][str(actual_page['index'])]
            original = source[pid]
            row = original['original_manifest_row']
            raw = actual_page['text']
            regions, sections, warnings = parse(raw, row['width_px'], row['height_px'])
            if actual_page['finish_reason'] != 'stop':
                warnings.append('provider_output_truncated_no_complete_page_claim')
                truncated.append(pid)
            warnings.extend(['Body and seal scope separation is not yet established.',
                             'This observation is not a generation handoff.'])
            raw_path = output/'raw_pages'/(pid+'.json')
            raw_path.parent.mkdir(exist_ok=True)
            raw_path.write_text(json.dumps({'page_id': pid, 'actual_page': actual_page,
                                           'receipt_ref': receipts[key]}, ensure_ascii=False, indent=2))
            result.append({
                'cohort': original['cohort'], 'page_id': pid,
                'document_id': original['file_id'], 'page_number': original['original_page_number'],
                'route': 'DeepSeek_official_OCR_'+response['purpose'],
                'text': '\n'.join(s['text'] for s in sections), 'sections': sections,
                'combined_text_contract': True, 'regions': regions,
                'tables': None, 'seal': None, 'seals': None, 'fields': None,
                'capabilities': {'structure': 'unknown', 'tables': 'unknown',
                                 'seals': 'unsupported', 'fields': 'unsupported',
                                 'source_provenance': 'supported'},
                'source_refs': [receipts[key], {'path': str(raw_path), 'sha256': sha(raw_path)},
                                {'path': original['image_path'], 'sha256': original['image_sha256'],
                                 'role': 'canonical_source_raster'},
                                {'path': original['source_path'], 'sha256': original['source_sha256'],
                                 'role': 'original_file'}],
                'api_request_ids': [request['request_id']], 'handoff_page_ref': None,
                'provider_finish_reason': actual_page['finish_reason'],
                'warnings': warnings,
            })
    if len({r['page_id'] for r in result}) != len(result):
        raise ValueError('duplicate page observations')
    (output/'candidate.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False)+'\n' for r in result))
    summary = {'plan_path': str(plan_path), 'plan_sha256': sha(plan_path),
               'pages': len(result), 'physical_receipts': len(receipts),
               'missing_request_ids': missing, 'truncated_pages': truncated,
               'cold_modeled_API_CNY': str(exact_total),
               'provider_invoice_verified': False, 'new_API_calls': 0,
               'raw_output_preserved': True, 'human_gold_pages': 0}
    (output/'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    materialize(args.plan, args.output)
