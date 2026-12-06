"""Reference-free loss alarms and deterministic, confidence-independent audits.

Alarms request review; they do not rewrite values or certify correctness.
"""
from __future__ import annotations
from collections import Counter
import hashlib
import math
import re
import unicodedata


def normalize(value):
    return ''.join(c for c in unicodedata.normalize('NFKC', value or '') if not c.isspace())


DATE = re.compile(r'(?:19|20)[0-9]{2}(?:年[0-9]{1,2}月[0-9]{1,2}日|[-/.][0-9]{1,2}[-/.][0-9]{1,2})')
IDENTIFIER = re.compile(r'(?:证书编号|注册编号|注册号|统一社会信用代码)[:：]?([A-Za-z0-9][A-Za-z0-9./_-]{5,})')


def audit_text_change(before, after, source_cells=()):
    b, a = normalize(before), normalize(after)
    missing_dates = sorted(set(DATE.findall(b)) - set(DATE.findall(a)))
    missing_ids = sorted(set(IDENTIFIER.findall(b)) - set(IDENTIFIER.findall(a)))
    fragmented = []
    for cell in source_cells:
        text = normalize(cell.get('text'))
        if len(text) >= 4 and text in b and text not in a:
            fragmented.append({'row': cell.get('row'), 'col': cell.get('col'),
                               'source_cell_text': cell.get('text'), 'bbox': cell.get('bbox'),
                               'reason': 'source-cell sequence existed before edit and is absent after edit'})
    return {'needs_review': bool(missing_dates or missing_ids or fragmented),
            'missing_date_strings': missing_dates, 'missing_identifier_strings': missing_ids,
            'fragmented_source_cells': fragmented,
            'before_characters': len(b), 'after_characters': len(a),
            'same_character_multiset': Counter(b) == Counter(a),
            'interpretation': 'Review alarm only. A date/ID representation change may be legitimate; compare actual source evidence.'}


def fixed_audit_sample(records, fraction=.15, seed='v2-next-audit-v1'):
    """Select complete source files, regardless of confidence or model agreement."""
    if not 0 < fraction <= 1:
        raise ValueError('audit fraction must be in(0,1]')
    by_source = {}
    for record in records:
        digest = record['source_sha256']
        if not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('Exact source SHA is required for audit sampling')
        by_source.setdefault(digest, []).append(record['page_id'])
    ranked = sorted(by_source, key=lambda digest: hashlib.sha256((seed+':'+digest).encode()).hexdigest())
    count = min(len(ranked), math.ceil(len(ranked)*fraction))
    chosen = ranked[:count]
    return {'policy': 'source_SHA_ranked_fixed_sample_independent_of_prediction_and_confidence',
            'seed': seed, 'fraction': fraction, 'source_files_total': len(ranked),
            'selected_source_sha256s': chosen,
            'selected_page_ids': sorted(p for digest in chosen for p in by_source[digest]),
            'quality_approval_implied': False, 'network_calls': 0}
