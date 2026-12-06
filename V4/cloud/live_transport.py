"""Portable budgeted transport for the unchanged V2 request contract.

No import-time authentication. Keys are environment-only. Each new run owns an
explicit ledger; an existing ledger's cap or unresolved attempts cannot reset.
"""
from __future__ import annotations
import copy
from decimal import Decimal
import fcntl
import hashlib
import json
import os
from pathlib import Path
import time
from . import collector_base as C


def mapped_response(response, transform):
    data = json.loads(json.dumps(response))
    sx, sy = transform['scale_to_canonical']['x'], transform['scale_to_canonical']['y']
    def loc(value):
        return {**value, 'left': round(value['left'] * sx), 'top': round(value['top'] * sy),
                'width': round(value['width'] * sx), 'height': round(value['height'] * sy)}
    for word in data.get('words_result') or []:
        if word.get('location'):
            word['location'] = loc(word['location'])
        if word.get('vertexes_location'):
            word['vertexes_location'] = [{'x': round(p['x'] * sx), 'y': round(p['y'] * sy)} for p in word['vertexes_location']]
        for char in word.get('chars') or []:
            if char.get('location'):
                char['location'] = loc(char['location'])
    data['_input_coordinate_transform'] = transform
    return data


class EnvironmentTokens:
    def __init__(self):
        self.value, self.expires_at = None, 0

    def get(self):
        if self.value is not None and time.monotonic() < self.expires_at - 60:
            return self.value
        key = os.environ.get('BAIDU_OCR_API_KEY') or os.environ.get('BAIDU_API_KEY')
        secret = os.environ.get('BAIDU_OCR_SECRET_KEY') or os.environ.get('BAIDU_SECRET_KEY')
        if not key or not secret:
            raise C.CollectionError('Set BAIDU_OCR_API_KEY and BAIDU_OCR_SECRET_KEY locally')
        import requests
        try:
            with requests.Session() as session:
                session.mount('https://', requests.adapters.HTTPAdapter(max_retries=0))
                response = session.post(C.API_ROOT + '/oauth/2.0/token',
                    data={'grant_type': 'client_credentials', 'client_id': key, 'client_secret': secret}, timeout=(20, 60))
                response.raise_for_status()
                payload = response.json()
            value, lifetime = payload.get('access_token'), payload.get('expires_in')
            if not isinstance(value, str) or not value or not isinstance(lifetime, (int, float)) or lifetime <= 0:
                raise ValueError('Invalid authentication response')
            self.value, self.expires_at = value, time.monotonic() + lifetime
            return self.value
        except Exception as exc:
            raise C.CollectionError('Authentication failed: ' + type(exc).__name__) from None


class PortableCollector(C.Collector):
    def __init__(self, ledger, **kwargs):
        # Base TokenManager does not authenticate during construction; replace
        # it before any API work, without changing the vendored source.
        super().__init__(ledger, **kwargs)
        self.tokens = EnvironmentTokens()

    def materialize(self, req, rec):
        payload = rec['payload']
        if req['kind'] == 'docparser':
            C.atomic_json(req['output_raw_part'], payload)
        else:
            if req.get('api_raw_output'):
                C.atomic_json(req['api_raw_output'], payload)
            if req.get('canonical_raw_output'):
                C.atomic_json(req['canonical_raw_output'], mapped_response(payload, req))


def checked_requests(plan_path):
    requests = C.checked_plan(plan_path)
    forbidden = {'access_token', 'apikey', 'api_key', 'secret_key', 'secretkey', 'authorization',
                 'client_secret', 'client_id', 'image', 'file_data', 'pdf_file'}
    for req in requests:
        if any(str(k).lower() in forbidden for k in req.get('params', {})):
            raise C.CollectionError('Credentials/input data cannot appear in OCR params')
        if req['kind'] == 'docparser':
            import pymupdf
            with pymupdf.open(req['pdf_path']) as pdf:
                if type(req['page_count']) is not int or len(pdf) != req['page_count']:
                    raise C.CollectionError('Submitted PDF page count differs from billing plan')
    return requests


def collect_plan(plan_path, state_dir, max_cost_cny, allow_source_upload=False, *, _collector_factory=None):
    """Collect a frozen plan or reuse successful receipts; serial, no POST retry.

    allow_source_upload explicitly authorizes this invocation to send the actual
    plan inputs to the official Baidu service. Without it, cache-only work can
    proceed; any request needing network fails before authentication.
    Tariffs retain the original research model, not an invoice guarantee.
    """
    plan_path, state = Path(plan_path).resolve(), Path(state_dir).resolve()
    amount = Decimal(str(max_cost_cny)) * 100
    if not amount.is_finite() or amount <= 0 or amount != amount.to_integral_value():
        raise C.CollectionError('Explicit positive budget in whole fen required')
    requests = checked_requests(plan_path)
    frozen = C.sha(plan_path)
    state.mkdir(parents=True, exist_ok=True)
    simulated = bool(getattr(_collector_factory, 'synthetic_mode', False))
    if (state / 'simulation.json').exists() and not simulated:
        raise C.CollectionError('Synthetic state cannot be used as a live/cloud receipt cache')
    with (state / 'collector.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ledger = C.Ledger(state, int(amount))
        collector = (_collector_factory or PortableCollector)(ledger)
        grouped = {}
        for req in requests:
            grouped.setdefault(C.request_identity(req)[0], []).append(req)
        new_fen, needs_network = 0, False
        for key, aliases in grouped.items():
            identity = C.request_identity(aliases[0])[1]
            old = ledger.get(key)
            if old and old.get('provider') == 'synthetic_fixture' and not simulated:
                raise C.CollectionError('Synthetic receipt cannot be reused by a live collector')
            if old is None:
                new_fen += C.charge_fen(aliases[0])[0]
                needs_network = True
            elif old['status'] == 'success':
                if any(old.get(k) != v for k, v in identity.items()):
                    raise C.CollectionError('Existing ledger identity mismatch')
                receipt = collector.load_receipt(key, identity)
                if receipt is None or receipt['payload_sha256'] != old.get('response_sha256'):
                    raise C.CollectionError('Existing receipt/ledger SHA mismatch')
            elif aliases[0]['kind'] == 'docparser' and old.get('task_id') and old['status'] != 'failed':
                needs_network = True
            else:
                raise C.CollectionError('Existing unresolved request cannot be resubmitted')
        totals = ledger.totals()
        current_fen = sum(r.get('committed_fen', 0) + r.get('reserved_fen', 0) for r in ledger.data['requests'].values())
        if current_fen + new_fen > int(amount):
            raise C.CollectionError('Whole-plan reservation exceeds this run ledger cap; no new request sent')
        if needs_network and not allow_source_upload:
            raise C.CollectionError('Explicit --allow-source-upload required before authentication or source transfer')
        C.atomic_json(state / ('authorization_' + frozen + '.json'), {
            'plan_sha256': frozen, 'budget_cap_fen': int(amount), 'official_host': 'aip.baidubce.com',
            'allow_source_upload': bool(allow_source_upload), 'new_maximum_modeled_fen': new_fen,
            'existing_budget': totals, 'no_automatic_POST_retry': True,
            'collector_base_sha256': C.sha(Path(C.__file__)), 'transport_sha256': C.sha(__file__)})
        records = []
        for key, aliases in grouped.items():
            if C.sha(plan_path) != frozen:
                raise C.CollectionError('Frozen request plan changed')
            result = collector.process(aliases[0])
            records.append(result)
            if result['status'] not in {'success', 'cache_hit'}:
                C.atomic_json(state / ('completion_' + frozen + '.json'), {'records': records, 'budget': ledger.totals()})
                raise C.CollectionError('Collection stopped; unknown reservation retained, no automatic retry')
            receipt = collector.load_receipt(key, C.request_identity(aliases[0])[1])
            for req in aliases[1:]:
                ledger.alias(key, req)
                collector.materialize(req, receipt)
        C.merge_part_results(requests, strict=True)
        summary = {'records': records, 'logical_requests': len(requests), 'unique_requests': len(grouped),
                   'budget': ledger.totals(), 'plan_sha256': frozen, 'invoice_verified': False,
                   'simulated': simulated, 'actual_supplier_cost_CNY': '0' if simulated else None}
        C.atomic_json(state / ('completion_' + frozen + '.json'), summary)
        return summary
