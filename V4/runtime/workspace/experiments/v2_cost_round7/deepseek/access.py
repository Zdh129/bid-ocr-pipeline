"""Official DeepSeek credentials, never printed or persisted in request records."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import re
import requests

BASE_URL = 'https://api.deepseek.com'

def credential(path=None):
    import os
    value = os.environ.get('DEEPSEEK_API_KEY', '').strip()
    if not value:
        raise ValueError('Set DEEPSEEK_API_KEY locally; this archived helper never reads credential files')
    return value

def headers(path=None):
    return {'Authorization': 'Bearer '+credential()}


def verify():
    result = {'official_host': 'api.deepseek.com', 'new_paid_API_calls': 0}
    session = requests.Session()
    for name, endpoint in [('balance', '/user/balance'), ('models', '/models')]:
        response = session.get(BASE_URL+endpoint, headers=headers(), timeout=(15, 30))
        result[name+'_http_status'] = response.status_code
        if response.status_code != 200:
            raise RuntimeError('Official authentication failed: '+name+' HTTP '+str(response.status_code))
        data = response.json()
        if name == 'balance':
            result['api_available'] = bool(data.get('is_available'))
            result['billing_currencies'] = sorted({r.get('currency') for r in data.get('balance_infos', [])})
        else:
            result['model_ids'] = sorted({r['id'] for r in data.get('data', [])})
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    if args.verify:
        try:
            print(json.dumps(verify(), ensure_ascii=False))
        except Exception as exc:
            # Never include raw HTTP bodies, request headers or key values.
            print(json.dumps({'verification_ok': False, 'error_type': type(exc).__name__}, ensure_ascii=False))
            raise SystemExit(1)
