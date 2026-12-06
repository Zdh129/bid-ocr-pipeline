"""Prepare only provider-format failure fallbacks; no paid calls or gold reads.

Freeze targets from joined provider status first, then verify actual original-A
receipts. Single-page B requests are blueprints until root submits real bytes.
All175 earlier Flash receipts/fees remain part of this new conditional route.
"""
from __future__ import annotations
import argparse,hashlib,json,sys
from decimal import Decimal
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from ocr_suite.core import u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
JOINED=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_joined_v1/full175_v1'
OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_provider_failure_fallback_v1'
PLANS={'original':ROOT/'test_run/request_plan.json','external':ROOT/'test_run/v2_round2/new_materials/request_plan.json','holdout':ROOT/'test_run/v2_round3/holdout/materials/request_plan.json'}
RULES={'version':'remaining_provider_failure_original_A_plus_new_single_page_B_v1','selection':'all remaining complete_provider_rendered_scope=false rows in the joined167 provider view, independent of quality references',
 'A':'actual original-image main accurate API, full physical request cold tariff retained even when response already exists',
 'B':'new actual one-page standard-parser PDF per target; no per-page prorating of a preexisting multipage document response',
 'text':'original-A words/chars/probabilities preserved; final probability unknown; no automatic normalization of numeric/model/name values',
 'raw_B':'retain entire new response including pages/images/content_layouts text/rectangles/angles/table/seal raw JSON, no inner image OCR loss',
 'output':'new isolated full167 variant, leave original175 view/cost unchanged; source-bound tables/cell spans only when actually provided; absent bbox/probability null/unknown',
 'paid_calls_from_this_program':False,'reference_or_gold_reads':False,'quality_admission':False}
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def ref(p):return {'path':str(Path(p).resolve()),'sha256':sha(p)}
def prepare(joined,out):
 if out.exists():raise ValueError('Fresh provider-failure branch output required')
 out.mkdir(parents=True);report=read(joined/'join_report.json');rows=[json.loads(s) for s in (joined/'candidate.jsonl').read_text().splitlines() if s]
 selected=[r for r in rows if not r.get('complete_provider_rendered_scope',False)];source={p['page_id']:p for p in read(ROOT/'test_run/v2_cost_round7/source_input_manifest.json')['pages']}
 if set(r['page_id'] for r in selected)!=set(report['incomplete_provider_page_ids']):raise ValueError('Provider-failure selection mismatch')
 # Persist route selection before opening either target A or B response data.
 write(out/'selection_before_A_B_target_read.json',{'rules':RULES,'code_sha256':sha(__file__),'joined_candidate_ref':ref(joined/'candidate.jsonl'),'joined_report_ref':ref(joined/'join_report.json'),
  'selected_page_ids':[r['page_id'] for r in selected],'source_only_provider_failure':True,'quality_reference_reads':0,'new_API_calls':0})
 cache=LedgerReceiptCache(ROOT/'test_run/collection');actual=[];blueprints=[];Afen=0
 for row in selected:
  pid=row['page_id'];s=source[pid];known=G.load_request_plan(PLANS[row['cohort']]);options=[r for r in known if r.get('page_id')==pid and r['kind']=='scheme_a_main' and '_orig_scheme_a_' in r['request_id'] and r['endpoint']=='accurate']
  if len(options)!=1:raise ValueError('No unique actual original accurate main request for provider failure:'+pid)
  r=options[0]
  if r['canonical_sha256']!=s['image_sha256']:raise ValueError('Original A canonical source pixel identity differs')
  key,ident=G.identity(r);cache.get_request(r,verify_input=True);receipt=ROOT/'test_run/collection/responses'/f'{key}.json';fee=G.price_fen(r);Afen+=fee
  actual.append({'page_id':pid,'cohort':row['cohort'],'request_id':r['request_id'],'physical_key':key,'endpoint':r['endpoint'],'params':r['params'],
   'input_ref':{'path':r['image_path'],'sha256':r['input_sha256']},'input_sha256':r['input_sha256'],'canonical_source_ref':{'path':s['image_path'],'sha256':s['image_sha256']},
   'original_source_ref':{'path':s['source_path'],'sha256':s['source_sha256']},'original_page_number':s['original_page_number'],'execution_page_number':s['original_manifest_row']['page_number'],
   'request_definition':r,'actual_success_receipt_ref':ref(receipt),'fee_fen':fee,'reused_receipt_is_not_free_in_cold_route':True})
  blueprints.append({'page_id':pid,'cohort':row['cohort'],'source_id':s['file_id'],'original_page_number':s['original_page_number'],
   'execution_page_number':s['original_manifest_row']['page_number'],'input_source_raster':{'path':s['image_path'],'sha256':s['image_sha256'],'width_px':s['original_manifest_row']['width_px'],'height_px':s['original_manifest_row']['height_px']},
   'original_source_file':{'path':s['source_path'],'sha256':s['source_sha256']},'desired_endpoint':'docparser_standard','params':{'detect_seal':'True','recognize_seal':'True'},
   'desired_physical_page_count':1,'fee_fen_if_real_single_page_success':5,'actual_new_input_PDF_ref':None,'actual_new_request_id':None,'actual_new_physical_key':None,
   'status':'root_prepare_and_submit_real_single_page_B_required','requirements':['Exactly one actual submitted PDF page, bind PDF byte SHA and input source raster SHA.','Keep complete actual raw B JSON including images[*].content_layouts.','Map returned model execution page1 to the genuine source original page; do not relabel source pages or fake cell boxes.','If source frame is rotated/unknown, preserve raw box/angle and explicit transform uncertainty; no clipping or invented coordinates.']})
 parent=Decimal(report['known_all_successful_cold_subtotal_CNY']);Bfen=sum(r['fee_fen_if_real_single_page_success'] for r in blueprints);projected=parent+Decimal(Afen+Bfen)/100
 plan={'schema':'provider_failure_conditional_original_A_single_B_fallback_plan_v1','selection_ref':ref(out/'selection_before_A_B_target_read.json'),
  'joined_parent_view':ref(joined/'candidate.jsonl'),'parent_Flash_successful_physical_receipts':report['all_successful_receipts_count'],'parent_Flash_cold_CNY':str(parent),
  'actual_original_A_requests':actual,'single_page_B_blueprints':blueprints,'A_full_cold_CNY':str(Decimal(Afen)/100),'new_B_conditional_CNY':str(Decimal(Bfen)/100),
  'conditional_route_full_cold_CNY_before_real_B_receipts':str(projected),'conditional_receipt_count_if_B_success':report['all_successful_receipts_count']+len(actual)+len(blueprints),
  'quality_admission':False,'B_actual_success_verified':False,'no_old_multipage_B_proration':True,'new_API_calls':0,
  'typed_output_requirements':{'scope':'all167 retained; replace only provider-failure targets, all175 previous Flash costs and raw responses retained',
   'source_binding':['source file SHA','genuine original page number','render/execution page number','canonical raster SHA','actual A request input SHA and transform','actual new one-page B PDF SHA, page_count, receipt and parser page mapping'],
   'primary_text':'actual original-A words, true API word/char geometry and raw probabilities, never an inferred business probability',
   'tables':'retain actual B row/column/rowspan/colspan and cell boxes when present; any A-cell assignment must have unique complete geometric owner, otherwise preserve outside text with unresolved mapping',
   'B_image_text':'entire images/content_layouts retained as separately labelled actual raw-B review evidence, including text/rect/angles; no discarded inner-image OCR',
   'seals':'actual new B seal transcription and source geometry independent from body; unprovided boxes remain null',
   'fields':'unknown unless actually exposed with sufficient source association','confidence':'final null, local/LLM uncalibrated and API probability only raw observations',
   'gate':'same full167 strict format/structure/source/geometry/quality acceptance; lower fee does not imply admitted quality'}}
 write(out/'conditional_fallback_plan.json',plan);print(json.dumps({'targets':[r['page_id'] for r in selected],'actual_A_physical_keys':[r['physical_key'] for r in actual],
  'A_cold_CNY':plan['A_full_cold_CNY'],'new_B_conditional_CNY':plan['new_B_conditional_CNY'],'conditional_full_route_CNY':str(projected),'new_API_calls':0},ensure_ascii=False))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--joined',default=str(JOINED));p.add_argument('--out',default=str(OUT));a=p.parse_args();prepare(Path(a.joined).resolve(),Path(a.out).resolve())
