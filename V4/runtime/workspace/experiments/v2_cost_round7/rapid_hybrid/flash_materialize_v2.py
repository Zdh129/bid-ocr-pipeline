"""Loss-preserving offline materializer for the frozen Flash vision JSON plan.

No provider calls, reference reads, text correction or invented coordinates.
Original actual receipt bytes and exact model content are retained verbatim.
"""
from __future__ import annotations
import argparse,copy,hashlib,json,shutil,sys
from collections import Counter
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];STATE=ROOT/'test_run/collection'
PLAN=ROOT/'test_run/v2_cost_round7/deepseek/flash_vision_v1/plan.json'
BASE=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_materialized_v2'
RULES={'version':'Flash_actual_JSON_loss_preserving_materializer_v2','body':'preserve exact returned section order and strings; no normalization/correction/deduplication',
 'tables':'preserve original rows/cells/spans JSON; serialize actual row order with tabs/newlines; inferred indexes labelled JSON topology only',
 'seals':'separate actual provider-declared seal strings; no body borrowing','bbox':'null; Flash JSON contract exposes no verified coordinates',
 'confidence':'null; absent final probability is not fabricated','fields':'null/unknown unless separately supported, no extraction by regex',
 'unhandled_fields':'retain in exact raw JSON/content and flag incomplete, never discard unnoticed',
 'invalid_or_truncated':'retain exact raw response; no invented repair; no complete-page admission',
 'scope':'all fixed167 pages, missing receipts explicit; zero new API calls; human0; not a production handoff'}
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def digest(v):return hashlib.sha256(json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def write(p,v):p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def identity(r):
 v={'provider':'deepseek','official_host':'api.deepseek.com','endpoint':r['endpoint'],'input_sha256':r['input_sha256'],'params':r['params']};return digest(v),v

def parse_table(section,pointer):
 warnings=[];rows=section.get('rows');cells=[];rendered=[];occupied=set();ncols=0;topology_valid=True
 if not isinstance(rows,list):return None,'',['table_rows_not_array']
 for ri,row in enumerate(rows):
  if not isinstance(row,list):warnings.append(f'{pointer}/rows/{ri}: row_not_array');topology_valid=False;continue
  output=[];col=0
  for ci,raw in enumerate(row):
   if isinstance(raw,str):text=raw;rs=cs=None;topology_valid=False;warnings.append(f'{pointer}/rows/{ri}/{ci}: string_cell_missing_declared_spans')
   elif isinstance(raw,dict) and isinstance(raw.get('text'),str):text=raw['text'];rs=raw.get('rowspan');cs=raw.get('colspan')
   else:warnings.append(f'{pointer}/rows/{ri}/{ci}: unsupported_cell_preserved_only_in_raw');topology_valid=False;continue
   spans=type(rs) is int and type(cs) is int and 1<=rs<=512 and 1<=cs<=512
   if isinstance(raw,dict) and set(raw)-{'text','rowspan','colspan'}:
    topology_valid=False;warnings.append(f'{pointer}/rows/{ri}/{ci}: unhandled_cell_fields_retained_in_raw:'+','.join(sorted(set(raw)-{'text','rowspan','colspan'})))
   if spans and ri+rs>len(rows):
    topology_valid=False;warnings.append(f'{pointer}/rows/{ri}/{ci}: rowspan_outside_provider_row_arrays')
   while (ri,col) in occupied:col+=1
   if spans:
    for rr in range(ri,ri+rs):
     for cc in range(col,col+cs):
      if (rr,cc) in occupied:topology_valid=False;warnings.append(f'{pointer}/rows/{ri}/{ci}: span_collision')
      occupied.add((rr,cc))
   else:topology_valid=False;warnings.append(f'{pointer}/rows/{ri}/{ci}: missing_or_invalid_spans_not_defaulted')
   cells.append({'row':ri,'col':col,'source_row_array_index':ri,'source_cell_array_index':ci,'text':text,
    'row_span':rs if type(rs) is int else None,'col_span':cs if type(cs) is int else None,
    'bbox':None,'confidence':None,'source_json_pointer':f'{pointer}/rows/{ri}/{ci}',
    'position_source':'provider_row_array_plus_declared_merge_topology' if spans else 'provider_array_order_only_unverified_topology'})
   output.append(text);col+=cs if spans else 1;ncols=max(ncols,col)
  rendered.append('\t'.join(output))
 text='\n'.join(rendered)
 expected=''.join(c['text'] for c in cells);observed=''.join(''.join(s.split()) for s in rendered)
 assert ''.join(expected.split())==observed
 return {'rows':copy.deepcopy(rows),'cells':cells,'n_rows_from_provider_arrays':len(rows),'n_cols_from_declared_spans':ncols if topology_valid else None,
  'structure_status':'provider_JSON_topology_unverified_against_image' if topology_valid else 'provider_JSON_partial_or_ambiguous_topology',
  'bbox':None,'confidence':None,'source_json_pointer':pointer,'human_review_status':'unreviewed','needs_review':True},text,warnings

def parse(content):
 issues=[];sections=[];tables=[];seals=[];regions=[];consumed=[]
 try:value=json.loads(content)
 except (ValueError,TypeError) as e:return {'parse_status':'invalid_JSON','provider_JSON':None,'sections':[],'tables':None,'seal':None,'seals':None,'regions':[],
  'warnings':['invalid_JSON_exact_content_retained:'+str(e)],'complete_rendered_scope':False,'characters_conserved':False}
 if not isinstance(value,dict):return {'parse_status':'JSON_not_object','provider_JSON':value,'sections':[],'tables':None,'seal':None,'seals':None,'regions':[],
  'warnings':['JSON_top_level_not_object'],'complete_rendered_scope':False,'characters_conserved':False}
 source_sections=value.get('sections')
 if not isinstance(source_sections,list):issues.append('sections_missing_or_not_array');source_sections=[]
 for i,section in enumerate(source_sections):
  ptr=f'/sections/{i}'
  if not isinstance(section,dict):issues.append(ptr+': section_not_object');continue
  kind=section.get('kind')
  allowed={'kind','rows'} if kind=='table' else {'kind','text'}
  unknown_section=sorted(set(section)-allowed)
  if unknown_section:issues.append(ptr+': unhandled_section_fields_retained_in_raw:'+','.join(unknown_section))
  if kind=='table':
   table,text,flags=parse_table(section,ptr);issues.extend(flags)
   if table is None:continue
   table['table_id']=f'table_{len(tables)+1:03d}';tables.append(table);consumed.extend(c['text'] for c in table['cells'])
   if isinstance(section.get('text'),str) and section['text']:
    issues.append(ptr+': additional_table_text_preserved_as_raw_alternative_not_silently_dropped')
   sections.append({'section':'table','text':text,'provider_JSON_pointer':ptr,'table_structure_ref':table['table_id']})
  elif isinstance(section.get('text'),str):
   text=section['text'];consumed.append(text);sections.append({'section':kind if isinstance(kind,str) and kind not in {'seal','stamp'} else 'unclassified','text':text,'provider_JSON_pointer':ptr})
   if kind in {'seal','stamp'}:issues.append(ptr+': seal_misplaced_in_sections_scope_unknown')
  else:issues.append(ptr+': unsupported_section_preserved_only_in_raw');continue
  regions.append({'text':sections[-1]['text'],'bbox':None,'polygon':None,'confidence':None,'source_json_pointer':ptr,'source':'actual_Flash_returned_JSON_unverified_image_transcription'})
 raw_seals=value.get('seals');seal_supported=isinstance(raw_seals,list)
 if not seal_supported:issues.append('seals_missing_or_not_array');raw_seals=[]
 for i,seal in enumerate(raw_seals):
  if isinstance(seal,dict) and isinstance(seal.get('text'),str):text=seal['text']
  elif isinstance(seal,str):text=seal
  else:issues.append(f'/seals/{i}: unsupported_seal_preserved_only_in_raw');continue
  if isinstance(seal,dict) and set(seal)-{'text'}:issues.append(f'/seals/{i}: unhandled_seal_fields_retained_in_raw:'+','.join(sorted(set(seal)-{'text'})))
  seals.append({'text':text,'bbox':None,'confidence':None,'source_json_pointer':f'/seals/{i}','human_review_status':'unreviewed'})
 unknown=sorted(set(value)-{'sections','seals','warnings'})
 if unknown:issues.append('unhandled_top_level_fields_retained_in_raw:'+','.join(unknown))
 provider_warnings=value.get('warnings',[])
 if not isinstance(provider_warnings,list):issues.append('provider_warnings_not_array_preserved_in_raw');provider_warnings=[]
 # Strings are preserved exactly; whitespace separators are serialization only.
 expected=''.join(c for s in consumed for c in s if not c.isspace());actual=''.join(c for s in sections for c in s['text'] if not c.isspace());assert expected==actual
 return {'parse_status':'parsed_JSON','provider_JSON':value,'sections':sections,'tables':tables,'seal':'\n'.join(s['text'] for s in seals) if seal_supported else None,
  'seals':seals if seal_supported else None,'regions':regions,'warnings':provider_warnings+issues,
  'complete_rendered_scope':not issues,'characters_conserved_for_supported_body_cells':True,'unhandled_top_level_fields':unknown}

def freeze(plan):
 target=BASE/'protocol_before_materialization.json'
 if target.exists():raise ValueError('Materializer protocol already frozen')
 write(target,{'created_utc':datetime.now(timezone.utc).isoformat(),'rules':RULES,'code_sha256':sha(__file__),'plan':{'path':str(Path(plan).resolve()),'sha256':sha(plan)},'quality_reference_reads':False})
 print(json.dumps({'frozen':str(target)}))

def materialize(plan,out,require_complete=False):
 protocol=read(BASE/'protocol_before_materialization.json');assert protocol['rules']==RULES and protocol['code_sha256']==sha(__file__);assert protocol['plan']['sha256']==sha(plan)
 out=Path(out).resolve()
 if out.exists():raise ValueError('Use a fresh immutable materialization output')
 out.mkdir(parents=True);source={p['page_id']:p for p in read(ROOT/'test_run/v2_cost_round7/source_input_manifest.json')['pages']};ledger=read(STATE/'ledger.json')['requests'];rows=[];missing=[];invalid=[];truncated=[];receipt_refs=[];amount=Decimal(0)
 for req in read(plan)['requests']:
  pid=req['page_id'];original=source[pid];key,ident=identity(req);entry=ledger.get(key);base={'cohort':req['cohort'],'page_id':pid,'document_id':original['file_id'],'page_number':original['original_page_number'],
   'route':'actual_DeepSeek_Flash_vision_JSON','fields':None,'source_refs':[{'path':original['image_path'],'sha256':original['image_sha256'],'role':'source_raster'},
    {'path':original['source_path'],'sha256':original['source_sha256'],'role':'original_file'}],'api_request_ids':[],'handoff_page_ref':None,'confidence':None,'local_latency_ms':None,'new_API_calls':0}
  if not entry or entry['status']!='success':
   missing.append(pid);rows.append({**base,'text':'','sections':[],'regions':None,'tables':None,'seal':None,'seals':None,'capabilities':{'structure':'unknown','tables':'unknown','seals':'unknown','fields':'unknown','source_provenance':'supported'},'observation_status':'missing_success_receipt','warnings':['No actual success response is available; no empty-page correctness claim.']});continue
  path=STATE/'responses'/f'{key}.json';assert sha(path)==entry['response_sha256'];receipt=read(path);assert receipt['identity']==ident and receipt['key']==key
  raw=out/'raw_receipts'/f'{pid}.json';raw.parent.mkdir(exist_ok=True);shutil.copyfile(path,raw);assert sha(raw)==sha(path)
  response=receipt['response'];choices=response.get('choices',[])
  if len(choices)!=1:content='';choice={};invalid.append(pid);parsed={'parse_status':'unsupported_choice_count','sections':[],'tables':None,'seal':None,'seals':None,'regions':[],'warnings':['Multiple/missing choices preserved in raw receipt; no arbitrary choice selected.'],'complete_rendered_scope':False}
  else:
   choice=choices[0];content=choice.get('message',{}).get('content');parsed=parse(content)
   if parsed['parse_status']!='parsed_JSON':invalid.append(pid)
  finish=choice.get('finish_reason');complete=finish=='stop' and parsed.get('complete_rendered_scope',False)
  if finish!='stop':truncated.append(pid)
  cp=out/'exact_content'/f'{pid}.txt';cp.parent.mkdir(exist_ok=True);cp.write_text(content if isinstance(content,str) else json.dumps(content,ensure_ascii=False),encoding='utf-8')
  pp=out/'parsed_JSON'/f'{pid}.json';write(pp,parsed)
  usage=response.get('usage',{});pt=usage.get('prompt_tokens');ct=usage.get('completion_tokens');assert type(pt) is int and type(ct) is int
  cost=(Decimal(pt)*2+Decimal(ct)*8)/1_000_000;assert cost==Decimal(receipt['modeled_peak_uncached_cost_CNY']);amount+=cost
  rr={'path':str(raw),'sha256':sha(raw),'request_id':req['request_id'],'physical_key':key};receipt_refs.append(rr)
  tables=parsed.get('tables');tables_valid=tables is not None and all(t['structure_status']=='provider_JSON_topology_unverified_against_image' for t in tables)
  rows.append({**base,'text':'\n'.join(s['text'] for s in parsed['sections']),'sections':parsed['sections'],'tables':tables,'seal':parsed.get('seal'),'seals':parsed.get('seals'),'regions':parsed['regions'],
   'capabilities':{'structure':'unknown','tables':'supported' if tables_valid else 'unknown','seals':'supported' if parsed.get('seals') is not None else 'unknown','fields':'unknown','source_provenance':'supported'},
   'source_refs':base['source_refs']+[rr,{'path':str(cp),'sha256':sha(cp),'role':'exact_model_message_content'},{'path':str(pp),'sha256':sha(pp),'role':'loss_preserving_parsed_view'}],
   'api_request_ids':[req['request_id']],'provider_finish_reason':finish,'provider_model':response.get('model'),'provider_usage':usage,
   'cold_peak_uncached_CNY':str(cost),'actual_model_cost_CNY':entry.get('actual_model_cost_CNY_decimal'),'raw_receipt_sha256':sha(raw),
   'observation_status':'complete_provider_JSON_unverified' if complete else 'incomplete_or_unhandled_provider_output','complete_provider_rendered_scope':complete,
   'warnings':parsed['warnings']+([] if finish=='stop' else ['provider_nonstop_output_may_be_truncated'])+['Model JSON structure/transcription is not human truth or a complete generation handoff.']})
 with (out/'candidate.jsonl').open('x',encoding='utf-8') as f:
  for row in rows:f.write(json.dumps(row,ensure_ascii=False)+'\n')
 report={'status':'materialized_actual_Flash_receipts','plan':{'path':str(Path(plan).resolve()),'sha256':sha(plan)},'scope_pages':len(rows),'success_receipts':len(receipt_refs),'missing_page_ids':missing,
  'invalid_JSON_page_ids':invalid,'nonstop_or_truncated_page_ids':truncated,'complete_provider_rendered_pages':sum(r.get('complete_provider_rendered_scope',False) for r in rows),
  'actual_receipt_refs':receipt_refs,'known_cold_uncached_API_CNY':str(amount),'all_attempts_billing':'Root shared ledger/attempt accounting remains authoritative, including failed/retried requests; this subtotal covers successful parsed-plan receipts only.',
  'source_geometry':'null; not invented','fields':'unknown','human_gold_pages':0,'new_blind_test':False,'new_API_calls':0,'quality_references_read':False,
  'candidate_sha256':sha(out/'candidate.jsonl'),'materializer_code_sha256':sha(__file__)}
 report['incomplete_provider_page_ids']=[r['page_id'] for r in rows if not r.get('complete_provider_rendered_scope',False)]
 write(out/'materialization_report.json',report);print(json.dumps({k:report[k] for k in ['scope_pages','success_receipts','complete_provider_rendered_pages','known_cold_uncached_API_CNY','invalid_JSON_page_ids','nonstop_or_truncated_page_ids']},ensure_ascii=False))
 if require_complete and report['incomplete_provider_page_ids']:raise ValueError('Require-complete failed after preserving all167 candidate rows, raw responses and report; incomplete pages:'+','.join(report['incomplete_provider_page_ids']))

def selfcheck():
 value={'sections':[{'kind':'body','text':'甲文\nA-01 2.50mg ≥3℃'},{'kind':'table','rows':[[{'text':'合并','rowspan':2,'colspan':1},{'text':'1.00','rowspan':1,'colspan':1}],[{'text':'乙值','rowspan':1,'colspan':1}]]}],
  'seals':[{'text':'原印章090'}],'warnings':['不确定文字保留']};r=parse(json.dumps(value,ensure_ascii=False));assert r['seal']=='原印章090';assert r['tables'][0]['cells'][2]['col']==1;assert r['tables'][0]['rows']==value['sections'][1]['rows'];assert r['sections'][0]['text']==value['sections'][0]['text'];assert all(b['bbox'] is None for b in r['regions']);assert r['complete_rendered_scope'];assert parse('{broken')['parse_status']=='invalid_JSON'
 print(json.dumps({'constructed_engineering_selfcheck':'passed','human_gold_pages':0,'provider_calls':0}))
 # Nested fields and unsupported topology must never silently pass strict mode.
 body_extra={'sections':[{'kind':'body','text':'保留正文','extra_text':'不得静默遗漏'}],'seals':[],'warnings':[]}
 nested_cell={'sections':[{'kind':'table','rows':[[{'text':'甲','rowspan':1,'colspan':1,'extra':'保留raw'}]],'caption':'表标题'}],'seals':[],'warnings':[]}
 overflow={'sections':[{'kind':'table','rows':[[{'text':'甲','rowspan':2,'colspan':1}]]}],'seals':[],'warnings':[]}
 for v in [body_extra,nested_cell,overflow]:
  parsed=parse(json.dumps(v,ensure_ascii=False));assert not parsed['complete_rendered_scope'];assert parsed['provider_JSON']==v
 assert parse(json.dumps(body_extra,ensure_ascii=False))['sections'][0]['text']=='保留正文'
 print(json.dumps({'strict_unhandled_section_cell_span_selfchecks':'passed','scope_rows_not_filtered_before_strict_failure':True,'new_API_calls':0}))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','materialize','selfcheck']);p.add_argument('--plan',default=str(PLAN));p.add_argument('--out');p.add_argument('--require-complete',action='store_true');a=p.parse_args()
 if a.action=='freeze':freeze(a.plan)
 elif a.action=='selfcheck':selfcheck()
 else:
  if not a.out:p.error('--out required')
  materialize(a.plan,a.out,a.require_complete)
