"""Provider-failure-only actual single-page raw B main text control; no APIs."""
from __future__ import annotations
import argparse,copy,hashlib,json
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_rawB_failure_main_v1'
PARENT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_AB_materialized_v2/full179_v1/candidate.jsonl'
PLAN=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_provider_failure_fallback_v1/conditional_fallback_plan.json'
BPLAN=ROOT/'test_run/v2_cost_round7/conditional_single_B/plan.json'
EXTRACTOR=ROOT/'experiments/v2_cost_round7/raw_B_control.py'
RULES={'version':'singlepage_rawB_provider_failure_main_v1','selection':'Only frozen provider-format failures; no page whitelist or scoring/reference reads.','extraction':'Same preregistered raw-B algorithm: actual layouts in array order, image.content_layouts in array order, unique valid matrix indices row-major then all unplaced cells in source array order. Orphan image/table payloads retained after main layouts. Seals separate.','A_role':'Alternative raw observation only. Keep every original179 receipt and full cold charge2.775738; no new API.','geometry':'Actual provider native positions retained with known frame proof from actual A+B evidence; unknown stays unknown. No invented boxes or probabilities.','admission':'Observation candidate only, not complete business handoff; all changed source text requires source review.','human_gold_pages':0}
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def ref(p):return {'path':str(Path(p).resolve()),'sha256':sha(p)}
def write(p,x):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x',encoding='utf8')as f:json.dump(x,f,ensure_ascii=False,indent=2)
def freeze():write(OUT/'protocol_before_candidate.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'rules':RULES,'code_ref':ref(__file__),'parent_ref':ref(PARENT),'selection_ref':ref(PLAN),'actual_B_plan_ref':ref(BPLAN),'preregistered_extractor_ref':ref(EXTRACTOR),'new_API_calls':0})
def extract(page):
 images={x['layout_id']:x for x in page.get('images',[])};tables={x['layout_id']:x for x in page.get('tables',[])};sections=[];structured=[];used=set();warnings=[];children=0
 def text(t,owner,kind='body'):
  if t:sections.append({'section':kind,'text':t,'actual_raw_B_owner_id':owner})
 def image(x):
  nonlocal children
  for ci,c in enumerate(x.get('content_layouts',[])):
   text(c.get('text',''),c.get('layout_id',x['layout_id']+f'/image_text{ci}'));children+=1
 def table(x):
  cells=x.get('cells',[]);order=[]
  for row in x.get('matrix',[]):
   for ci in row:
    if type(ci)is int and 0<=ci<len(cells)and ci not in order:order.append(ci)
  missing=[i for i in range(len(cells))if i not in order];order+=missing
  if missing:warnings.append('Unplaced raw cells retained after matrix-placed cells.')
  text('\n'.join(cells[i].get('text','')for i in order),x['layout_id'],'table')
  structured.append({'actual_raw_B_layout_id':x['layout_id'],'raw_matrix':copy.deepcopy(x.get('matrix',[])),'cells':copy.deepcopy(cells),'natural_reading_cell_indices':order,'confidence':None,'association_human_verified':False})
 for layout in page.get('layouts',[]):
  rid=layout['layout_id'];used.add(rid);kind=layout.get('type')
  if kind=='seal':continue
  if kind=='image':image(images.get(rid,{'layout_id':rid}))
  elif kind=='table':table(tables.get(rid,{'layout_id':rid}))
  else:text(layout.get('text',''),rid)
 for rid,x in images.items():
  if rid not in used:image(x);warnings.append('Orphan image OCR preserved.')
 for rid,x in tables.items():
  if rid not in used:table(x);warnings.append('Orphan table preserved.')
 return sections,structured,warnings,children
def run():
 frozen=read(OUT/'protocol_before_candidate.json');assert frozen['rules']==RULES
 for k in ['code_ref','parent_ref','selection_ref','actual_B_plan_ref','preregistered_extractor_ref']:
  r=frozen[k];assert sha(r['path'])==r['sha256']
 rows=[json.loads(s)for s in PARENT.read_text().splitlines()if s];byid={r['page_id']:r for r in rows};targets={r['page_id']for r in read(PLAN)['single_page_B_blueprints']};requests=read(BPLAN)['requests'];assert {r['page_id']for r in requests}==targets;audits=[]
 for req in requests:
  pid=req['page_id'];old=byid[pid];raw=read(req['combined_output_raw']);assert len(raw['pages'])==1;page=raw['pages'][0]
  sections,tables,warnings,children=extract(page);old_evidence=read(old['raw_B_review_evidence_ref']['path']);seals=copy.deepcopy(old_evidence['seals'])
  ev=OUT/'evidence'/f'{pid}.json';write(ev,{'actual_raw_B_page':page,'raw_B_ref':ref(req['combined_output_raw']),'sections':sections,'tables':tables,'geometry_proof':old_evidence['geometry_proof'],'A_alternative_canonical':old_evidence['A_actual_canonical_response'],'A_alternative_evidence_ref':old['raw_B_review_evidence_ref'],'primary_source':'actual_new_singlepage_B','field_association_status':'unknown'})
  byid[pid]={**old,'route':'Flash175_provider_failure_raw_singlepage_B_main_A_alternative','text':'\n'.join(s['text']for s in sections),'sections':sections,'tables':tables,'seals':seals,'seal':'\n'.join(s['text']for s in seals),'fields':None,'regions':copy.deepcopy(page.get('layouts',[])),'primary_text_source':'actual_new_singlepage_B_layouts_images_content_layouts_table_matrix','raw_B_image_OCR_retained_in_main':True,'source_refs':old['source_refs']+[ref(ev)],'confidence':None,'handoff_page_ref':None,'capabilities':{'structure':'unknown','tables':'unknown','seals':'supported','fields':'unknown','source_provenance':'supported'},'warnings':old['warnings']+warnings+['A is an alternative only; all179 actual request costs retained. Native B structure is unreviewed; not a formal handoff.']}
  audits.append({'page_id':pid,'image_children_retained_in_main':children,'table_count':len(tables),'API_request_ids_unchanged':old['api_request_ids']==byid[pid]['api_request_ids'],'evidence_ref':ref(ev)})
 with(OUT/'candidate.jsonl').open('x',encoding='utf8')as f:
  for old in rows:f.write(json.dumps(byid[old['page_id']],ensure_ascii=False)+'\n')
 write(OUT/'report.json',{'status':'unreviewed_full167_candidate_ready_for_independent_score','pages':len(rows),'changed_target_pages':audits,'unchanged_parent_pages':sum(r==byid[r['page_id']]for r in rows),'actual_physical_receipts':179,'full_cold_CNY':'2.775738','new_API_calls':0,'human_gold_pages':0,'formal_handoff_complete':False,'candidate_ref':ref(OUT/'candidate.jsonl')});print(OUT/'candidate.jsonl')
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);a=p.parse_args();freeze()if a.action=='freeze'else run()
