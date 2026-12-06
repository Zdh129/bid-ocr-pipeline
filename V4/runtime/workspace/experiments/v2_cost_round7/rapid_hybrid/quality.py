"""Separate post-inference quality audit; no candidate routing writes or API.

Uses existing model silver only, scores complete scopes with frozen official
NFKC+whitespace normalization, and retains punctuation/order/failed pages.
"""
from __future__ import annotations
import hashlib,json,socket,sys
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from tests.consolidation.acceptance import quality as Q
OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid'
BASE=ROOT/'test_run/v2_cost_round6/promotion_draft/public_cli_full167_v1/recognition'

def references(cohort):
 if cohort=='original':
  frozen=Q.load(ROOT/'test_run/scores/reviewed_20261124_utf8_corrected_v2.freeze.json');selected=set()
  for path in frozen['selections']:
   val=Q.load(path);selected.update(val.get('selected_page_ids',[]));selected.update(val.get('original_easy_full_silver',[]))
  paths=[Path(p) for p in frozen['references'] if Path(p).stem in selected]
 elif cohort=='external':
  frozen=Q.load(Q.R2/'fullpage_reference/reference_frozen.json')
  paths=[Q.R2/'fullpage_reference'/r['path'] for r in frozen['references']]
 else:
  frozen=Q.load(Q.R3/'blind_reference/reference_frozen.json')
  paths=[Path(r['path']) for r in frozen['files'] if r['filename'].startswith('N')]
 return paths

def main():
 def deny(*args,**kwargs):raise RuntimeError('Offline quality audit')
 socket.socket.connect=deny;socket.create_connection=deny
 official=Q.imported(Q.OFFICIAL,'rapid_r7_official');reviewed=Q.imported(ROOT/'test_run/score_reviewed_samples.py','rapid_r7_scope')
 report={'created_utc':datetime.now(timezone.utc).isoformat(),'new_human_gold_pages':0,'new_blind_test':False,
  'truth_kind':'reused_preexisting_model_silver','gate_frozen_before_scoring_sha256':Q.digest(OUT/'fallback_plan_before_scoring.json'),
  'official_score_sha256':Q.digest(Q.OFFICIAL),'normalization':'NFKC; ignore whitespace; preserve punctuation and order',
  'complete_body_scored_pages_expected':{'original':37,'external':3,'holdout':2},
  'limitations':['Complete37/dev3/priorholdout2 scopes do not represent full167 accuracy.',
   'A pure local text includes any detected stamp text, hence A body scores are scope mismatch diagnostics.',
   'A lacks business seal/structure classification and is not whole pipeline replacement.',
   'B body/table text is local-only; B seals and all table/image geometry are paid dependencies.',
   'Literal critical-value presence is not field pairing, business correctness, or structured table cell accuracy.',
   'N08 incomplete source reference stays excluded from whole-page CER; conflicting visible values remain a business review requirement.',
   'Recognizer high scores do not establish correctness; fallback source gate uses no reference text.'],
  'cohorts':{},'input_sha256':{str(Path(__file__).resolve()):Q.digest(__file__)},'new_API_calls':0}
 for cohort,meta in Q.COHORTS.items():
  manifest=Q.load(meta['manifest']);by_id={r['page_id']:r for r in manifest};paths=references(cohort)
  inputs={'baseline':BASE/cohort/'coverage/prediction.json',
          'A':OUT/'A'/cohort/'prediction.json','B':OUT/'B'/cohort/'prediction.json'}
  preds={k:Q.load(p)['pages'] for k,p in inputs.items()}
  assert all(set(p)==set(by_id) for p in preds.values())
  report['input_sha256'].update({str(p):Q.digest(p) for p in [*inputs.values(),*paths,meta['manifest']]})
  scopes=['body_and_tables','all_visible_text'] if cohort=='original' else ['body_and_tables']
  rows={scope:{k:[] for k in preds} for scope in scopes};excluded=[]
  for path in paths:
   ref=Q.load(path);Q.source_check(ref,meta['manifest'],by_id);pid=ref['page_id']
   for scope in scopes:
    if cohort=='original':target,reason=reviewed.scope_reference(ref,scope)
    else:
     target=ref['reference_text'] if ref.get('complete_for_scope') is True else None
     reason='incomplete_reference_scope' if target is None else None
    if target is None:excluded.append({'page_id':pid,'scope':scope,'reason':reason});continue
    for route,pages in preds.items():
     row=official.score_text(reviewed.prediction_text(pages[pid],scope),target,section=scope)
     rows[scope][route].append({'page_id':pid,**row})
  assert len(rows['body_and_tables']['B'])==report['complete_body_scored_pages_expected'][cohort]
  keyfields=None
  if cohort in {'external','holdout'}:
   keypath=Q.R2/'context_holdout/keyfields_model_silver_frozen.json' if cohort=='external' else Q.R3/'blind_reference/keyfields_silver_frozen.json'
   report['input_sha256'][str(keypath)]=Q.digest(keypath)
   keyfields={k:Q.score_keyfields(Q.load(keypath),pages,reviewed,by_id,fresh=cohort=='holdout') for k,pages in preds.items()}
  regressions={};lost={}
  for route in ['A','B']:
   base={r['page_id']:r for r in rows['body_and_tables']['baseline']}
   regressions[route]=[{'page_id':r['page_id'],'baseline_errors':base[r['page_id']]['edit_distance'],'candidate_errors':r['edit_distance']}
    for r in rows['body_and_tables'][route] if r['edit_distance']>base[r['page_id']]['edit_distance']]
   if keyfields:
    before={r['field_id']:r for r in keyfields['baseline']['details']}
    lost[route]=[r for r in keyfields[route]['details'] if before[r['field_id']]['all_values_present'] and not r['all_values_present']]
  seals={route:[pid for pid in by_id if preds[route][pid].get('seal','')!=preds['baseline'][pid].get('seal','')] for route in ['A','B']}
  report['cohorts'][cohort]={'dataset_pages':len(by_id),'aggregate':{s:{r:Q.aggregate(v) for r,v in values.items()} for s,values in rows.items()},
   'per_page':rows,'excluded_reference_scopes':excluded,'keyfields':keyfields,
   'body_CER_regressions_vs_1_2':regressions,'previously_present_keyfields_lost':lost,'seal_text_differences_vs_1_2':seals,
   'complete_reference_is_not_total_dataset':True}
 run=Q.load(OUT/'run_report.json');plan=Q.load(OUT/'fallback_plan_before_scoring.json')
 report['fresh_inference']=run
 report['risk']={'page_reason_counts':dict(Counter(x for g in plan['gate_pages'] for x in g['reasons'])),
   'fallback_page_count_after_entire_source_closure':len(plan['fallback_page_ids']),
   'source_files_requiring_fallback':len(plan['fallback_source_files']),
   'not_a_quality_admission':True}
 report['promotion']={'A':'ineligible_missing_structure_seal_partition','B':'ineligible_pending_source_review_and_paid_fallback_closure',
  'production_files_changed':False,'full167_quality_verified':False}
 for p,d in report['input_sha256'].items():assert Q.digest(p)==d,p
 Q.write_new(OUT/'independent_quality_report.json',report)
 text=[]
 for cohort,data in report['cohorts'].items():
  for route,score in data['aggregate']['body_and_tables'].items():
   text.append(f"{cohort} {route}: pages={score['pages']} readout={score['readout']:.6f} CER={score['CER']:.6f}")
  if data['keyfields']:
   for route,s in data['keyfields'].items():text.append(f"{cohort} {route}: critical presence={s['matched']}/{s['fields']}")
 text.append(f"Conservative source closure fallback pages: {len(plan['fallback_page_ids'])}/167")
 (OUT/'independent_quality_summary.txt').write_text('\n'.join(text)+'\n',encoding='utf-8')
 print('\n'.join(text))

if __name__=='__main__':main()
