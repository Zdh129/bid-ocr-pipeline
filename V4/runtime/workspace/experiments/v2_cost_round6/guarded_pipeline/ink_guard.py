"""Source-ink completeness, using only paid P2 main and new packed coverage.

This is deliberately conservative: QR/noise segments are not silently excluded.
An incomplete result selects an entire real same-input individual response; it
does not claim that the individual will fill the missing source foreground.
"""
from pathlib import Path

from ocr_suite.core import engine as E
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules.retry import _canonical_response
from experiments.v2_cost_round6.paid_anchor_guard.guard import PaidAnchorGuard

PROTOCOL = {
    'name': 'R6_source_ink_existing_coverage_complete:1.0',
    'source': 'actual source raster and actual paid P2 main only',
    'candidate': 'actual new packed P2 coverage response',
    'rule': 'whole same-input fallback if any current P2 missing nonseal segment remains uncovered',
    'coverage_algorithm': 'frozen opt2_scheme_a_call.coverage, native min_frac=0.5 and 5x5 dilation',
    'noise_QR_or_background_exceptions': [],
    'threshold_selected_from_old_single_or_final_answer': False,
    'old_single_or_original_A_reads_for_selection': 0,
    'text_rewritten': False,
    'quality_admission': False,
}


class InkCompleteGuard(PaidAnchorGuard):
    def __init__(self, segment, *, p2_main_requests, B_requests, state_dir):
        super().__init__(segment, p2_main_requests=p2_main_requests,
                         B_requests=B_requests, state_dir=state_dir)
        cache = LedgerReceiptCache(state_dir)
        self._ink_mains = {int(r['page']): _canonical_response(
            cache.get_request(r, verify_input=True), r) for r in p2_main_requests}
        self._ink_source = {}

    def decide(self, request, source, candidate, output=None):
        result = super().decide(request, source, candidate)
        if request['kind'] == 'coverage_retry':
            import opt2_scheme_a_call as A
            from baidu_ocr.blind20_local import load_bgr, text_segments
            q = int(request['page'])
            pg = self.frames[q]
            if q not in self._ink_source:
                image = load_bgr(pg['image_ref'])
                segs, mask = text_segments(image, seal_boxes=pg['route']['seal_boxes'])
                need = [s for s in segs if not s['in_seal']]
                main = self._ink_mains[q].get('words_result') or []
                before = A.coverage(need, mask, main, image.shape)
                missing = [s for s in before if not s['covered']]
                self._ink_source[q] = image.shape, mask, main, missing
            shape, mask, main, missing = self._ink_source[q]
            if missing != source['missing']:
                raise ValueError('Ink guard current paid P2 selector differs from source crop')
            mapped = A.map_back(candidate.get('words_result') or [], source['metas'], source['scale'])
            after = A.coverage(missing, mask, main + mapped, shape)
            remaining = [s for s in after if not s['covered']]
            detail = {'protocol': PROTOCOL['name'], 'source_raster_sha256': E.sha(pg['image_ref']),
                      'actual_P2_main_key': self.anchors[q]['actual_request_key_sha256'],
                      'missing_before': len(missing), 'missing_after': len(remaining),
                      'remaining_segments': remaining,
                      'old_single_target_opened': False, 'original_raw_opened': False}
            result['source_ink_completeness'] = detail
            result['fallback_whole_same_input_request'] |= bool(remaining)
        result['protocol'] += '+' + PROTOCOL['name']
        if output:
            E.write_json(output, result)
        return result
