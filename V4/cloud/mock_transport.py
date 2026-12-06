"""Explicit, isolated offline transport for public synthetic integration tests."""
from __future__ import annotations
import copy
from pathlib import Path
from . import live_transport as L


def collect_plan_fixture(plan_path, state_dir, max_cost_cny, fixture):
    if isinstance(fixture, dict):
        data = copy.deepcopy(fixture)
        digest = L.C.json_hash(data)
    else:
        data = L.C.load(fixture)
        digest = L.C.sha(fixture)
    state = Path(state_dir).resolve()
    marker = state / 'simulation.json'
    if marker.exists():
        if L.C.load(marker)['fixture_sha256'] != digest:
            raise L.C.CollectionError('Use fresh state for a different synthetic fixture')
    elif (state / 'ledger.json').exists():
        raise L.C.CollectionError('Never add synthetic responses to an existing non-synthetic ledger')
    else:
        L.C.atomic_json(marker, {'mode': 'synthetic_only_no_cloud', 'fixture_sha256': digest,
                                'actual_supplier_API_calls': 0, 'actual_supplier_cost_CNY': '0'})

    class SyntheticCollector(L.PortableCollector):
        synthetic_mode = True

        def post(self, endpoint, suffix, body):
            payload = data.get('responses', {}).get(endpoint, data.get('default_image'))
            if payload is None:
                raise L.C.CollectionError('Synthetic fixture missing image endpoint')
            return copy.deepcopy(payload)

        def collect_doc(self, key, identity, req, record, fresh):
            source = data.get('responses', {}).get(req['endpoint'], data.get('docparser_template'))
            if source is None:
                raise L.C.CollectionError('Synthetic fixture missing document endpoint')
            payload = copy.deepcopy(source)
            examples = payload.get('pages') or [data.get('default_document_page', {})]
            payload['pages'] = []
            for index in range(req['page_count']):
                page = copy.deepcopy(examples[index % len(examples)])
                page['page_num'] = index
                payload['pages'].append(page)
            return self.save_receipt(key, identity, payload)

        def save_receipt(self, key, identity, payload):
            result = super().save_receipt(key, identity, payload)
            self.ledger.update(key, provider='synthetic_fixture', actual_supplier_cost_CNY='0')
            return result

    result = L.collect_plan(plan_path, state, max_cost_cny, True, _collector_factory=SyntheticCollector)
    result['actual_supplier_API_calls'] = 0
    return result
