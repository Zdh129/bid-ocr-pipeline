"""Conservative source foreground / actual character-box gate for V crops."""
from pathlib import Path
import cv2
import numpy as np

from ocr_suite.core import engine as E
from experiments.v2_cost_round6.paid_anchor_guard.guard import PaidAnchorGuard

PROTOCOL = {
    'name': 'R6_vertical_source_character_foreground:1.0',
    'inputs': 'same-input canonical crop pixels, new real packed chars geometry only',
    'foreground': 'OpenCV Otsu binary inverse, 8-connected components with area >=4 pixels',
    'support': 'union of actual nonempty chars axis-aligned boxes, dilated 5x5; never whole-word boxes',
    'fallback': 'whole same-input single if any eligible source component has <0.5 ink overlap with character support',
    'high_probability_exemption': False,
    'noise_or_page_identity_exceptions': [],
    'original_A_or_old_single_target_for_selection': False,
    'reference_or_final_prediction_for_selection': False,
    'fixed_before_target_reads': True,
    'quality_admission': False,
}


def character_ink_decision(image, candidate):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    _, fg = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    support = np.zeros(gray.shape, np.uint8)
    chars = 0
    for word in candidate.get('words_result') or []:
        for ch in word.get('chars') or []:
            loc = ch.get('location') or {}
            if not str(ch.get('char') or '').strip() or not all(k in loc for k in ('left', 'top', 'width', 'height')):
                continue
            x, y, w, h = (int(round(loc[k])) for k in ('left', 'top', 'width', 'height'))
            if w <= 0 or h <= 0:
                continue
            cv2.rectangle(support, (x, y), (x + w, y + h), 255, -1)
            chars += 1
    support = cv2.dilate(support, np.ones((5, 5), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(fg, 8)
    remaining = []
    eligible = 0
    for k in range(1, n):
        x, y, w, h, area = [int(v) for v in stats[k]]
        if area < 4:
            continue
        eligible += 1
        local = labels[y:y+h, x:x+w] == k
        cov = int((local & (support[y:y+h, x:x+w] > 0)).sum())
        if cov / area < .5:
            remaining.append({'bbox': [x, y, x+w, y+h], 'area': area,
                              'covered_ink': cov, 'covered_fraction': cov / area})
    return {'protocol': PROTOCOL['name'], 'eligible_components': eligible,
            'actual_character_boxes': chars, 'unsupported_components': remaining,
            'fallback_whole_same_input_request': bool(remaining),
            'old_single_target_opened': False, 'source_pixels_rewritten': False}


class VerticalInkGuard(PaidAnchorGuard):
    def decide(self, request, source, candidate, output=None):
        result = super().decide(request, source, candidate)
        if request['kind'] == 'vertical':
            path = Path(request['canonical_image_path'])
            if E.sha(path) != request['canonical_sha256']:
                raise ValueError('V ink gate same-input canonical crop changed')
            image = cv2.imread(str(path))
            if image is None:
                raise ValueError('V ink gate source crop unreadable')
            detail = character_ink_decision(image, candidate)
            detail['canonical_image_sha256'] = request['canonical_sha256']
            result['vertical_source_character_foreground'] = detail
            result['fallback_whole_same_input_request'] |= detail['fallback_whole_same_input_request']
        result['protocol'] += '+' + PROTOCOL['name']
        if output:
            E.write_json(output, result)
        return result
