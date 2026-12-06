#!/usr/bin/env python3
"""Freeze and verify the formal source-code closure and this acceptance toolset."""
import argparse,hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'test_run/v2_cost_round7/acceptance/code_and_policy_freeze.json'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def prepare():
 parent=ROOT/'test_run/v2_cost_round6/promotion_draft/public_cli_full167_v1/input_code_freeze.json';pins=json.loads(parent.read_text())
 for p,d in pins.items():
  if sha(p)!=d:raise ValueError('Formal code closure changed:'+p)
 pins[str(parent)]=sha(parent)
 for p in (ROOT/'ocr_suite').rglob('*'):
  if p.is_file() and '__pycache__' not in str(p):pins[str(p)]=sha(p)
 for p in Path(__file__).resolve().parent.iterdir():
  if p.is_file() and p.suffix in {'.py','.json','.md'}:pins[str(p)]=sha(p)
 with OUT.open('x') as f:json.dump({'schema':'r7-code-and-policy-freeze:1.0','files':pins,'new_API_calls':0},f,ensure_ascii=False,indent=2);f.write('\n')
 print(json.dumps({'status':'frozen','files':len(pins)}))
def verify():
 pins=json.loads(OUT.read_text())['files']
 for p,d in pins.items():
  if sha(p)!=d:raise ValueError('Frozen code/policy changed:'+p)
 print(json.dumps({'status':'code_policy_unchanged','files':len(pins)}))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['prepare','verify']);a=p.parse_args();prepare() if a.action=='prepare' else verify()
