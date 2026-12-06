"""Reread packing guarded only by the actually paid B and P2 main anchors."""
import re
from pathlib import Path

from ocr_suite.core import engine as E
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules.retry import _canonical_response
from experiments.v2_cost_round6.paid_anchor_guard.guard import PaidAnchorGuard, overlap_area
from experiments.v2_cost_round6.paid_anchor_guard.lexical import (
    norm, protected_spans, box, union, contained, compare,
)

PROTOCOL = {
    'name': 'R6_paid_B_P2_reread_operator_model_latin_literal:1.0',
    'anchors': 'actually paid B and P2 main, each actual physical key charged once',
    'derived_P2_original_view': 'never a second independent anchor',
    'protected': 'numbers, units, models, mathematical operators and ASCII letter labels/words',
    'operator_values': 'exact NFKC glyph strings; >=, ≥, ≧ and ≌ are not treated as interchangeable',
    'mapping': 'frozen A.map_back actual new R crop through current verified src/dst/scale',
    'fallback': 'whole same-input individual for missing/conflicting same-location protected token, contained unresolvable anchor geometry, or any B image intersection/unknown geometry',
    'source_QR_background_or_page_exceptions': [],
    'target_read': 'only after per-request decision JSON/SHA, actual parent probe always charged',
    'never_read_for_selection': ['old original A raw', 'old individual R response', 'old final output', 'reference/gold'],
    'text_rewritten': False,
    'new_API_calls': 0,
    'quality_admission': False,
}


def literal_tokens(word, sx=1, sy=1, provider='candidate'):
    original = word.get('words', word.get('text', ''))
    text = norm(original)
    spans = protected_spans(original)
    # Preserve actual mathematical glyph identity, without equivalence folding.
    for span in spans:
        if span['kind'] == 'operator':
            span['value'] = text[span['span'][0]:span['span'][1]]
    for match in re.finditer(r'[A-Za-z]+', text):
        spans.append({'kind': 'latin_literal', 'value': match.group(), 'span': match.span()})
    if not spans:
        return []
    chars = []
    joined = ''
    for ch in word.get('chars') or []:
        value = norm(ch.get('char'))
        if not ch.get('location'):
            continue
        joined += value
        chars.extend([box(ch['location'], sx, sy)] * len(value))
    exact = joined == text and len(chars) == len(text)
    bounds = box(word['location'], sx, sy)
    counts = {kind: sum(t['kind'] == kind for t in spans) for kind in {t['kind'] for t in spans}}
    return [{**t, 'bbox_pt': union(chars[t['span'][0]:t['span'][1]]) if exact else bounds,
             'provider': provider, 'source_text': text, 'precise_character_geometry': exact,
             'geometry_resolvable': exact or counts[t['kind']] == 1} for t in spans]


class RereadGuard(PaidAnchorGuard):
    def __init__(self, segment, *, p2_main_requests, B_requests, state_dir):
        super().__init__(segment, p2_main_requests=p2_main_requests, B_requests=B_requests, state_dir=state_dir)
        self.r_tokens = {}
        cache = LedgerReceiptCache(state_dir)
        for req in p2_main_requests:
            q = int(req['page'])
            pg = self.frames[q]
            sx, sy = pg['width_pdf']/pg['width_px'], pg['height_pdf']/pg['height_px']
            actual = _canonical_response(cache.get_request(req, verify_input=True), req)
            self.r_tokens[q] = [t for word in actual.get('words_result') or []
                                for t in literal_tokens(word, sx, sy, 'actual_paid_P2_main')]
        for block in E.read_json(Path(segment['orig_b_doc']))['blocks']:
            if block['type'] in ('image', 'seal'):
                continue
            for item in block.get('table', {}).get('cells', []) if block['type'] == 'table' else [block]:
                text = item.get('text') or ''
                bbox = item.get('bbox')
                if not bbox or not text or '\n' in text:
                    continue
                word = {'text': text, 'location': {'left': bbox[0], 'top': bbox[1],
                                                  'width': bbox[2]-bbox[0], 'height': bbox[3]-bbox[1]}}
                self.r_tokens.setdefault(int(block['page']), []).extend(literal_tokens(word, provider='actual_paid_B_singleline_or_cell'))

    def decide(self, request, source, candidate, output=None):
        if request['kind'] != 'reread':
            return super().decide(request, source, candidate, output)
        import opt2_scheme_a_call as A
        q = int(request['page'])
        pg = self.frames[q]
        sx, sy = pg['width_pdf']/pg['width_px'], pg['height_pdf']/pg['height_px']
        rois = [[m['src'][0]*sx, m['src'][1]*sy, m['src'][2]*sx, m['src'][3]*sy] for m in source['metas']]
        mapped = A.map_back(candidate.get('words_result') or [], source['metas'], source['scale'])
        new = [t for word in mapped for t in literal_tokens(word, sx, sy)]
        conflicts = compare(self.r_tokens[q], new, rois)
        unknown = [{'reason': 'retained_literal_without_independent_character_geometry', 'reference': t}
                   for t in self.r_tokens[q] if not t['geometry_resolvable'] and any(contained(t['bbox_pt'], roi) for roi in rois)]
        images = []
        for block in self.images.get(q, []):
            bbox = block.get('bbox')
            if not bbox or block.get('bbox_unit', 'pt') != 'pt':
                unknown.append({'reason': 'paid_B_image_unknown_geometry', 'block_id': block.get('id')})
                continue
            for i, roi in enumerate(rois):
                area = overlap_area(roi, bbox)
                if area > 0:
                    images.append({'block_id': block.get('id'), 'ROI_index': i, 'overlap_area_pt2': area,
                                   'full_page_background_not_ignored': True})
        result = {'protocol': PROTOCOL['name'], 'request_id': request['request_id'], 'page': q, 'kind': 'reread',
                  'source_ROIs_pt': rois, 'numeric_and_latin_literal_conflicts': conflicts,
                  'unknown_geometry': unknown, 'image_intersections': images,
                  'fallback_whole_same_input_request': bool(conflicts or unknown or images),
                  'provenance': self.provenance, 'source_input_sha256': self.source_inputs,
                  'old_single_target_opened_for_selection': False, 'original_raw_opened': False,
                  'new_API_calls': 0, 'text_rewritten': False}
        if output:
            E.write_json(output, result)
        return result
