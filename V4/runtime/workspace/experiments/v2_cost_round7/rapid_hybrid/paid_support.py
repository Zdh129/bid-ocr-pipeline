"""Reference-free paid-B anchor gate and declared B-text/local-gap mixture.

Freeze first, then run. Actual paid B text is explicitly an anchor/dependency,
never silver truth. No P2/legacy predictions/reference text enters decisions.
"""
from __future__ import annotations
import argparse,copy,hashlib,json,re,sys,unicodedata
from collections import Counter,defaultdict
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from ocr_suite import local as L
OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid'
RULES={'version':'paid_B_same_region_literal_gate_v1','model':'same fresh default_cpu full167 output; no re-inference',
 'body_match':'unique B text bbox containing local line center and >=0.8 local box intersection; B block height <=1.8 local median height',
 'table_match':'unique paid B cell containing local center with >=0.8 local box intersection; aggregate all owned lines in that cell',
 'critical_literal':'NFKC ASCII identifier/number/percent/decimal punctuation tokens plus explicit Chinese measurement/date/count units; exact ordered region list in both directions',
 'body_multiline_without_line_geometry':'unlocated critical literals force whole-source fallback',
 'image_or_signature_blind_spot':'unexplained source ink >0.08 or unmatched local literal forces fallback; retained B seal is paid and not local confidence',
 'score_policy':'local line<0.8 is risk only; high confidence never verifies literal correctness',
 'fallback_unit':'entire source, actual1.2 physical dependency union, paidB deduplicated',
 'B_is_human_truth':False,'P2_read':False,'reference_read_for_decision':False,
 'mixture':'paid B body/table text primary; fill B empty cells with unique local-owned lines; add only spatially unmatched local text outside all nonempty B text/cell/seal boxes; no automatic replacement of conflicting B text',
 'mixture_min_line_score':0.85,'gap_edits_require_source_review':True,
 'deepseek_role':'future adjudication of explicit disagreements only; queue has source raster crop coordinates and both literal observations; this script never calls any API'}

def load(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,v):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def freeze():
 p=OUT/'paid_support_rules_before_scoring.json'
 if p.exists():raise ValueError('Fresh freeze required')
 write(p,{'rules':RULES,'created_utc':datetime.now(timezone.utc).isoformat(),'code_sha256':sha(__file__),
  'base_protocol_sha256':sha(OUT/'protocol_before_inference.json'),'quality_reports_read':False})
 print(json.dumps({'frozen':str(p),'code_sha256':sha(__file__)}))

def literals(s):
 # Preserve decimal/identifier punctuation, case, unit symbols and units. No
 # fuzzy edit distance, transliteration or LLM-generated spelling correction.
 s=unicodedata.normalize('NFKC',s)
 pattern=r'[A-Za-z0-9]+(?:[.,:/+\-_%°μµ][A-Za-z0-9]+)*(?:[%‰])?|万元|亿元|元|年|月|日|个|台|套|人|页|号|次|组|秒|分钟|小时|公斤|千克|毫米|厘米|米|升|毫升|微升|℃|‰|%'
 return re.findall(pattern,s)
def area(b):return max(0,b[2]-b[0])*max(0,b[3]-b[1])
def overlap(a,b):return area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])])/max(area(a),1)
def ordered_lines(lines):return sorted(lines,key=lambda v:(L.rectangle(v['box'])[1],L.rectangle(v['box'])[0]))

def run():
 frozen=load(OUT/'paid_support_rules_before_scoring.json');assert frozen['rules']==RULES and frozen['code_sha256']==sha(__file__)
 protocol=load(OUT/'protocol_before_inference.json');inputs={p['page_id']:p for p in protocol['inputs']}
 base_rows=[json.loads(s) for s in (OUT/'candidate_B.jsonl').read_text(encoding='utf-8').splitlines()]
 partial_gate={g['page_id']:g for g in load(OUT/'fallback_plan_before_scoring.json')['gate_pages']}
 audits=[];mixed=[];queues=[];raw_B=[]
 for row in base_rows:
  pid=row['page_id'];info=inputs[pid];obs=load(OUT/'raw'/f'{pid}.json');doc=load(info['B_normalized_path']);q=info['execution_page_number']
  page=next(p for p in doc['pages'] if p['page_number']==q);sx,sy=obs['width_px']/page['width'],obs['height_px']/page['height']
  def px(bb):return [bb[0]*sx,bb[1]*sy,bb[2]*sx,bb[3]*sy]
  B=[b for b in doc['blocks'] if b['page']==q];seals=[px(b['bbox']) for b in B if b['type']=='seal' and b.get('bbox')]
  local=[(i,b) for i,b in enumerate(obs['blocks']) if not any(L.inside(L.center(L.rectangle(b['box'])),s) for s in seals)]
  line_heights=sorted(L.rectangle(b['box'])[3]-L.rectangle(b['box'])[1] for _,b in local)
  median_h=line_heights[len(line_heights)//2] if line_heights else 1
  regions=[];all_B_nonempty=[]
  for b in B:
   if b['type']=='table' and b.get('table'):
    for cell in b['table']['cells']:
     if not cell.get('bbox'):continue
     reg={'id':f"{b['id']}:r{cell['row']}c{cell['col']}",'kind':'cell','bbox':px(cell['bbox']),'text':cell.get('text',''),'members':[]}
     regions.append(reg)
   elif b['type'] not in {'image','seal'} and b.get('bbox') and b.get('text',''):
    reg={'id':b['id'],'kind':'line' if px(b['bbox'])[3]-px(b['bbox'])[1]<=1.8*median_h else 'multiline_unlocated',
      'bbox':px(b['bbox']),'text':b['text'],'members':[]};regions.append(reg)
   if b.get('text','') and b.get('bbox'):all_B_nonempty.append(px(b['bbox']))
  all_B_nonempty += [r['bbox'] for r in regions if r['kind']=='cell' and r['text']]
  reasons=[];unmatched=[]
  for i,b in local:
   bb=L.rectangle(b['box']);point=L.center(bb)
   candidates=[r for r in regions if r['kind']!='multiline_unlocated' and L.inside(point,r['bbox']) and overlap(bb,r['bbox'])>=.8]
   cells=[r for r in candidates if r['kind']=='cell'];candidates=cells or candidates
   if len(candidates)==1:candidates[0]['members'].append((i,b))
   elif literals(b['txt']):unmatched.append({'local_block_index':i,'text':b['txt'],'bbox_px':bb,'literal_tokens':literals(b['txt'])})
  if unmatched:reasons.append('critical_local_literal_has_no_unique_same_region_B_anchor')
  mismatches=[]
  for r in regions:
   local_text=''.join(b['txt'] for _,b in sorted(r['members'],key=lambda ib:(L.rectangle(ib[1]['box'])[1],L.rectangle(ib[1]['box'])[0])))
   bt,lt=literals(r['text']),literals(local_text)
   if bt!=lt:
    mismatches.append({'B_region_id':r['id'],'kind':r['kind'],'bbox_px':r['bbox'],'B_text':r['text'],'local_text':local_text,
      'B_literals':bt,'local_literals':lt,'local_block_indices':[i for i,_ in r['members']]})
  if mismatches:reasons.append('critical_literals_differ_or_missing_in_same_region')
  if any(b['score']<.8 for _,b in local):reasons.append('local_uncalibrated_score_below_risk_floor')
  if not local:reasons.append('no_local_body_lines')
  if partial_gate[pid]['unexplained_ink_fraction']>.08:reasons.append('unexplained_source_ink_or_image_signature_blindspot')
  audit={'cohort':row['cohort'],'page_id':pid,'file_id':row['document_id'],'candidate_allow_without_1_2_fallback':not reasons,
   'reasons':reasons,'region_count':len(regions),'B_regions_with_unlocated_multiline_geometry':sum(r['kind']=='multiline_unlocated' for r in regions),
   'same_region_literal_mismatches':mismatches,'unmatched_local_critical_literals':unmatched,
   'paid_B_text_dependency':True,'anchor_is_truth':False,'new_API_calls':0}
  audits.append(audit)
  # B-text primary with explicit source-owned local empty-cell/gap additions.
  hybrid=load(OUT/'hybrid_evidence'/f'{pid}.json');cells_by_table={t['source_B_table_id']:{(c['row'],c['col']):c for c in t['cells']} for t in hybrid['tables']}
  sections=[];raw_sections=[];used_local=set();edits=[]
  for b in B:
   if b['type'] in {'seal','image'}:continue
   text=b.get('text','');plain=text
   if b['type']=='table' and b.get('table'):
    vals=[];original=[]
    for cell in sorted(b['table']['cells'],key=lambda c:(c['row'],c['col'])):
     val=cell.get('text','');original.append(val);owned=cells_by_table.get(b['id'],{}).get((cell['row'],cell['col']),{})
     local_val=owned.get('local_text','')
     inds=[x['local_block_index'] for x in hybrid['hybrid_ownership_audit']['ownership'] if x['source_B_table_id']==b['id'] and x.get('row')==cell['row'] and x.get('col')==cell['col']]
     if not L.norm(val) and L.norm(local_val) and inds and all(obs['blocks'][i]['score']>=.85 for i in inds):
      val=local_val;used_local.update(inds);edits.append({'kind':'B_empty_cell_local_fill','B_table_id':b['id'],'row':cell['row'],'col':cell['col'],'local_indices':inds,'text':val,'review_required':True})
     vals.append(val)
    text='\n'.join(vals);plain='\n'.join(original)
   if text:sections.append((b.get('bbox',[0,0])[1]*sy,b.get('bbox',[0,0])[0]*sx,{'section':'table' if b['type']=='table' else 'body','text':text,'source_B_block_id':b['id']}))
   if plain:raw_sections.append({'section':'table' if b['type']=='table' else 'body','text':plain,'source_B_block_id':b['id']})
  for i,b in local:
   bb=L.rectangle(b['box']);point=L.center(bb)
   if i in used_local or b['score']<.85 or len(L.norm(b['txt']))<2:continue
   if any(L.inside(point,box) or overlap(bb,box)>.2 for box in all_B_nonempty):continue
   # Empty table-cell text is only filled by unique cell ownership above.
   if any(r['kind']=='cell' and L.inside(point,r['bbox']) for r in regions):continue
   sections.append((bb[1],bb[0],{'section':'body','text':b['txt'],'source_local_block_index':i}));used_local.add(i)
   edits.append({'kind':'spatial_unmatched_local_gap','local_indices':[i],'bbox_px':bb,'text':b['txt'],'review_required':True})
  sections=[v for _,_,v in sorted(sections,key=lambda t:(t[0],t[1]))]
  mixedrow=copy.deepcopy(row);mixedrow.update({'route':'E_paid_B_text_primary_local_spatial_gap_mix','text':'\n'.join(s['text'] for s in sections),
   'sections':sections,'B_body_or_table_text_borrowed':True,'body_text_source':'paid_B_primary_plus_explicit_local_gaps','gap_edits':edits,
   'warnings':['Paid B text is an actual full167 dependency, not human gold.','Every local gap edit requires independent source review.'],
   'fields':{'status':'unsupported_semantic_field_extraction','items':[]}})
  mixed.append(mixedrow)
  rawrow=copy.deepcopy(row);rawrow.update({'route':'B0_paid_B_text_control','text':'\n'.join(s['text'] for s in raw_sections),'sections':raw_sections,'B_body_or_table_text_borrowed':True});raw_B.append(rawrow)
  if mismatches or unmatched or edits:
   queues.append({'cohort':row['cohort'],'page_id':pid,'source_refs':row['source_refs'],'canonical_raster':info['raster_path'],
    'B_local_literal_disagreements':mismatches,'unmatched_local_literals':unmatched,'proposed_gap_edits':edits,
    'policy':'adjudicate source disagreement only; preserve literal tokens and conflicting source values; no full-paragraph rewrite',
    'new_API_calls':0,'decision':'unresolved_source_review_required'})
 bad_sources={(g['cohort'],g['file_id']) for g in audits if not g['candidate_allow_without_1_2_fallback']}
 closure=[{'cohort':g['cohort'],'page_id':g['page_id'],'file_id':g['file_id']} for g in audits if (g['cohort'],g['file_id']) in bad_sources]
 plan={'schema':'paid_B_literal_source_gate_v1','rules_freeze_sha256':sha(OUT/'paid_support_rules_before_scoring.json'),
   'gate_pages':audits,'fallback_page_ids':closure,'fallback_source_files':[{'cohort':c,'file_id':f} for c,f in sorted(bad_sources)],
   'paid_B_full167_CNY':8.35,'B_anchor_is_truth':False,'reference_reads':0,'P2_free_anchor':False,'new_API_calls':0}
 write(OUT/'paid_B_literal_fallback_plan_before_scoring.json',plan)
 for name,values in [('candidate_E_Bmain_local_gap.jsonl',mixed),('candidate_B0_paid_B_text_control.jsonl',raw_B)]:
  with (OUT/name).open('x',encoding='utf-8') as f:
   for r in values:f.write(json.dumps(r,ensure_ascii=False)+'\n')
 write(OUT/'source_disagreement_adjudication_queue.json',queues)
 write(OUT/'paid_support_run_report.json',{'pages':len(audits),'page_gate_risks':sum(bool(g['reasons']) for g in audits),
  'fallback_source_closure_pages':len(closure),'fallback_source_files':len(bad_sources),'mixed_local_gap_edits':sum(len(r['gap_edits']) for r in mixed),
  'queue_pages':len(queues),'rules_unchanged':frozen['code_sha256']==sha(__file__),'gold_reads':0,'new_API_calls':0})
 print(json.dumps(load(OUT/'paid_support_run_report.json'),ensure_ascii=False))

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);a=p.parse_args();freeze() if a.action=='freeze' else run()
