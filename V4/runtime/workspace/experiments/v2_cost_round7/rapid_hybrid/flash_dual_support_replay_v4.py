"""Frozen, source-supported one-character CJK/punctuation correction experiment.

No reference labels, historical final output or new cloud API requests are read.
Actual local scores remain uncalibrated and never replace provider confidence.
"""
from __future__ import annotations
import argparse,copy,hashlib,json,math,re,time,unicodedata
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_dual_support_replay_v4'
LOCAL=ROOT/'test_run/v2_cost_round7/rapid_hybrid'
PARENT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_AB_materialized_v2/full179_v1/candidate.jsonl'
SOURCE=ROOT/'test_run/v2_cost_round7/source_input_manifest.json'
RAPID=OUT/'replayed_Rapid_observations.jsonl'
VISION=OUT/'replayed_Vision_observations.jsonl'
ORIGINAL_VISION=ROOT/'test_run/v2_cost_round7/apple_vision'
ORIGINAL_RAPID=ROOT/'test_run/v2_cost_round7/rapid_hybrid'
NUM='〇零一二三四五六七八九十百千万亿兆两壹贰叁肆伍陆柒捌玖拾佰仟萬億'
UNITS='毫米|厘米|分米|千米|公里|平方米|立方米|毫升|微升|千升|千克|毫克|微克|公斤|摄氏|华氏|安培|伏特|欧姆|赫兹|千瓦|毫瓦|瓦特|毫秒|微秒|分钟|小时|人民币|美元|万元|亿元|百分之|千分之|米|克|吨|斤|升|度|秒|时|年|月|日|元|角|分|台|套|件|张|个|组|支|批|次|包'
PROTECT=re.compile(r'[!-~]+|['+NUM+r']+|'+UNITS)
RULES={'version':'frozen_round7_dual_local_unique_geometry_single_substitution_replay_v4_sameclass_guard','all_pages':167,
 'canonical':'NFKC then remove Unicode whitespace, retain case and all other codepoints. Mutation requires one-to-one raw-character NFKC mapping.',
 'local_consensus':'Rapid and Vision nonempty entire-line canonical literals identical, length8..120; canonical box IoU>=0.6; both directions exactly one overlapping line. Repeated canonical line anywhere in either local engine page rejected.',
 'candidate_match':'Search entire page canonical concatenated sections for <=1 substitution equal-length windows; any same or near-matching seal text also rejects the proposal. Exactly one window across whole page, exactly one differing codepoint, wholly one section and one body atom or one proven table cell. Exact or multiple matches rejected.',
 'edits':'Only CJK Unified Ideographs or Unicode punctuation may replace the same class of editable character; preserve every raw codepoint count and newline position; no insertion/deletion/reorder.',
 'critical':'All visible ASCII literal runs, Chinese numeric runs, and frozen Chinese units sequence must remain exactly unchanged in order, at window and complete-page level.',
 'table_sync':'Flash table change only when section rendering equals actual rows, target is wholly one actual cell, rows/cells twins agree and all update together. Unsupported or ambiguous table ownership rejected. No false formal association.',
 'conflicts':'Overlapping proposals rejected together. All proposals determined on original parent before any mutation; no cascading corrections.',
 'evidence':'Original actually fresh round7 full167 observations reused for offline fusion only; no new inference or new E2E timing claim. Both raw observations/source hashes and canonical source boxes retained; original Flash+A+B receipt refs and all179 costs retained. No local-score correctness assumption.',
 'API_receipts':179,'full_cold_CNY':'2.775738','new_API_calls':0,'human_gold_pages':0,'admission':'Changed/unreviewed observation candidate only, not a formal handoff or new blind test.'}
def read(p):return json.loads(Path(p).read_text())
def rows(p):return [json.loads(s)for s in Path(p).read_text().splitlines()if s]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def ref(p):return {'path':str(Path(p).resolve()),'sha256':sha(p)}
def write(p,v):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x',encoding='utf8')as f:json.dump(v,f,ensure_ascii=False,indent=2)
def canon(s):return ''.join(c for c in unicodedata.normalize('NFKC',s)if not c.isspace())
def protected(s):return PROTECT.findall(canon(s))
def editable_class(c):
 if '\u3400'<=c<='\u9fff' or '\U00020000'<=c<='\U000323af':return 'CJK'
 if unicodedata.category(c).startswith('P'):return 'punctuation'
 return None
def editable(c):return editable_class(c)is not None
def box_valid(b,w,h):return b and len(b)==4 and all(type(x)in(int,float)and math.isfinite(x)for x in b)and 0<=b[0]<b[2]<=w and 0<=b[1]<b[3]<=h
def iou(a,b):
 inter=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]));return inter/((a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-inter)if inter else 0
def normalize_lines(rapid,vision,w,h):
 rr=[];vv=[]
 for i,b in enumerate(rapid['blocks']):
  poly=b.get('box',[]);bb=[min(p[0]for p in poly),min(p[1]for p in poly),max(p[0]for p in poly),max(p[1]for p in poly)]if poly else None
  rr.append({'index':i,'text':b['txt'],'canonical':canon(b['txt']),'bbox':bb if box_valid(bb,w,h)else None,'raw_score':b.get('score')})
 for i,b in enumerate(vision['lines']):
  pos=b.get('bbox_normalized');bb=[pos[0]*w,(1-pos[1]-pos[3])*h,(pos[0]+pos[2])*w,(1-pos[1])*h]if pos and len(pos)==4 else None
  vv.append({'index':i,'text':b['text'],'canonical':canon(b['text']),'bbox':bb if box_valid(bb,w,h)else None,'raw_score':b.get('candidate_confidence')})
 return rr,vv
def consensus(rr,vv):
 rc=Counter(x['canonical']for x in rr);vc=Counter(x['canonical']for x in vv);pairs=[];reject=Counter()
 links={i:[j for j,v in enumerate(vv)if r['bbox']and v['bbox']and iou(r['bbox'],v['bbox'])>=.6]for i,r in enumerate(rr)}
 reverse={j:[i for i,r in enumerate(rr)if r['bbox']and v['bbox']and iou(r['bbox'],v['bbox'])>=.6]for j,v in enumerate(vv)}
 for i,r in enumerate(rr):
  if not 8<=len(r['canonical'])<=120:reject['length_outside8_120']+=1;continue
  js=links[i]
  if len(js)!=1 or len(reverse[js[0]])!=1:reject['nonunique_geometry']+=1;continue
  v=vv[js[0]]
  if r['canonical']!=v['canonical']:reject['dual_local_literal_disagreement']+=1;continue
  if rc[r['canonical']]!=1 or vc[r['canonical']]!=1:reject['repeated_local_literal']+=1;continue
  pairs.append({'Rapid':r,'Vision':v,'canonical':r['canonical'],'box_IoU':iou(r['bbox'],v['bbox'])})
 return pairs,reject
def canonical_map(s):
 result=[];mapping=[]
 for i,c in enumerate(s):
  normalized=unicodedata.normalize('NFKC',c)
  for ch in normalized:
   if not ch.isspace():result.append(ch);mapping.append(i if len(normalized)==1 else None)
 return ''.join(result),mapping
def near_windows(page,line):
 n=len(line);mid=n//2;starts=set()
 for part,offset in [(line[:mid],0),(line[mid:],mid)]:
  pos=page.find(part)
  while pos>=0:
   start=pos-offset
   if 0<=start<=len(page)-n:starts.add(start)
   pos=page.find(part,pos+1)
 return [(i,[j for j,(a,b)in enumerate(zip(page[i:i+n],line))if a!=b])for i in sorted(starts)if sum(a!=b for a,b in zip(page[i:i+n],line))<=1]
def atom_for(section,r,raw_start,raw_end):
 if section.get('section')!='table':return {'kind':'body'}
 tid=section.get('table_structure_ref');tables=[(i,t)for i,t in enumerate(r.get('tables')or[])if t.get('table_id')==tid]if tid else []
 if len(tables)!=1:return None
 ti,t=tables[0];provider_rows=t.get('rows');cells=t.get('cells')
 if not isinstance(provider_rows,list)or not isinstance(cells,list):return None
 rendered='\n'.join('\t'.join(c.get('text','')for c in row)for row in provider_rows)
 if rendered!=section['text']:return None
 cursor=0;matches=[]
 for ri,row in enumerate(provider_rows):
  for ci,cell in enumerate(row):
   txt=cell.get('text','');end=cursor+len(txt)
   if cursor<=raw_start<raw_end<=end:
    twins=[(i,c)for i,c in enumerate(cells)if c.get('source_row_array_index')==ri and c.get('source_cell_array_index')==ci and c.get('text')==txt]
    if len(twins)==1:matches.append({'kind':'table_cell','table_index':ti,'row_array_index':ri,'cell_array_index':ci,'flat_cell_index':twins[0][0],'cell_start_in_section':cursor})
   cursor=end+(1 if ci<len(row)-1 else 0)
  cursor+=1 if ri<len(provider_rows)-1 else 0
 return matches[0]if len(matches)==1 else None
def freeze():
 write(OUT/'protocol_before_correction.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'rules':RULES,'code_ref':ref(__file__),'parent_ref':ref(PARENT),'source_ref':ref(SOURCE),'fresh_Rapid_driver_ref':ref(Path(__file__).with_name('flash_support_fresh.py')),'original_Rapid_run_ref':ref(ORIGINAL_RAPID/'run_report.json'),'original_Rapid_candidate_ref':ref(ORIGINAL_RAPID/'candidate_A.jsonl'),'original_Vision_freeze_ref':ref(ORIGINAL_VISION/'observations_freeze.json'),'expected_replay_Vision_output':str(VISION),'quality_reference_reads_before_or_during_selection':0})
def prepare_replay():
 frozen=read(OUT/'protocol_before_correction.json')
 for k in ['code_ref','source_ref','original_Rapid_run_ref','original_Rapid_candidate_ref','original_Vision_freeze_ref']:
  x=frozen[k];assert sha(x['path'])==x['sha256']
 source={p['page_id']:p for p in read(SOURCE)['pages']};rapid_original={r['page_id']:r for r in rows(ORIGINAL_RAPID/'candidate_A.jsonl')};vision_original={r['page_id']:r for r in rows(ORIGINAL_VISION/'local_observations.jsonl')};run=read(ORIGINAL_RAPID/'run_report.json');vf=read(ORIGINAL_VISION/'observations_freeze.json')
 assert sha(ORIGINAL_RAPID/'candidate_A.jsonl')==run['candidate_files'][str(ORIGINAL_RAPID/'candidate_A.jsonl')]
 assert sha(ORIGINAL_VISION/'local_observations.jsonl')==vf['local_observations_sha256']
 assert set(source)==set(rapid_original)==set(vision_original)and len(source)==167
 rr=[];vv=[]
 for pid,s in source.items():
  rawR=next(r for r in rapid_original[pid]['source_refs']if r.get('kind')=='fresh_local_observation');rawV=next(r for r in vision_original[pid]['source_refs']if r.get('kind')=='raw_local_OCR')
  assert sha(rawR['path'])==rawR['sha256'] and sha(rawV['path'])==rawV['sha256']==vf['raw_outputs_sha256'][rawV['path']]
  r=read(rawR['path']);v=read(rawV['path']);assert r['image_sha256']==v['source']['raster_sha256_actual']==s['image_sha256'] and v['status']=='success'
  common={'page_id':pid,'cohort':s['cohort'],'document_id':s['file_id'],'source_image_sha256':s['image_sha256'],'observation_replayed_this_run':True,'new_inference_this_run':False}
  rr.append({**common,'raw_ref':rawR,'local_latency_ms':r['wall_seconds_including_first_model_load']*1000})
  vv.append({**common,'raw_ref':rawV,'local_latency_ms':v['elapsed_sec']*1000})
 for path,data in [(RAPID,rr),(VISION,vv)]:
  with path.open('x',encoding='utf8')as f:
   for r in data:f.write(json.dumps(r,ensure_ascii=False)+'\n')
 write(OUT/'observation_replay_audit.json',{'status':'verified_original_round7_frozen167_raws_replayed','pages':167,'Rapid_replay_ref':ref(RAPID),'Vision_replay_ref':ref(VISION),'original_Rapid_run_ref':frozen['original_Rapid_run_ref'],'original_Vision_freeze_ref':frozen['original_Vision_freeze_ref'],'new_local_inference_this_fusion_run':0,'new_API_calls':0,'fresh_complete_pipeline_latency_claimed':False})
def correct():
 frozen=read(OUT/'protocol_before_correction.json');assert frozen['rules']==RULES
 for key in ['code_ref','parent_ref','source_ref','fresh_Rapid_driver_ref']:
  x=frozen[key];assert sha(x['path'])==x['sha256']
 parent=rows(PARENT);rapid={r['page_id']:r for r in rows(RAPID)};vision={r['page_id']:r for r in rows(VISION)};sources={r['page_id']:r for r in read(SOURCE)['pages']};assert set(rapid)==set(vision)==set(sources)and len(parent)==167
 started=time.perf_counter();output=[];audit=[];total_reject=Counter()
 for original in parent:
  pid=original['page_id'];s=sources[pid];rp=rapid[pid];vp=vision[pid];assert rp['source_image_sha256']==vp['source_image_sha256']==s['image_sha256']
  for row in [rp,vp]:assert sha(row['raw_ref']['path'])==row['raw_ref']['sha256']
  rawR=read(rp['raw_ref']['path']);rawV=read(vp['raw_ref']['path']);assert rawV['status']=='success';w=s['original_manifest_row']['width_px'];h=s['original_manifest_row']['height_px'];assert rawV['analysis_width_px']==w and rawV['analysis_height_px']==h
  rr,vv=normalize_lines(rawR,rawV,w,h);pairs,rejected=consensus(rr,vv);r=copy.deepcopy(original)
  section_text='\n'.join(x['text']for x in r['sections']);assert section_text==r['text']
  canonical='';where=[]
  for si,section in enumerate(r['sections']):
   c,mp=canonical_map(section['text']);assert c==canon(section['text']);canonical+=c;where.extend((si,pos)for pos in mp)
  proposals=[]
  for pair in pairs:
   local=pair['canonical'];windows=near_windows(canonical,local)
   if near_windows(canon(original.get('seal')or''),local):rejected['seal_text_match_ambiguity']+=1;continue
   if len(windows)!=1:rejected['nonunique_or_missing_page_window']+=1;continue
   start,diffs=windows[0]
   if len(diffs)!=1:rejected['already_exact_no_edit']+=1;continue
   owners=where[start:start+len(local)]
   if any(p is None for si,p in owners)or len({si for si,p in owners})!=1:rejected['cross_section_or_nonbijective_NFKC']+=1;continue
   si=owners[0][0];raw_start=owners[0][1];raw_end=owners[-1][1]+1;atom=atom_for(r['sections'][si],r,raw_start,raw_end)
   if atom is None:rejected['unknown_or_cross_table_cell']+=1;continue
   d=diffs[0];old=canonical[start+d];new=local[d];window=canonical[start:start+len(local)]
   if editable_class(old)is None or editable_class(old)!=editable_class(new)or protected(window)!=protected(local):rejected['protected_literal_or_noneditable_change']+=1;continue
   raw_pos=where[start+d][1];raw_old=r['sections'][si]['text'][raw_pos]
   if unicodedata.normalize('NFKC',raw_old)!=old or len(new)!=1:rejected['raw_character_not_bijective']+=1;continue
   proposals.append({'section_index':si,'raw_position':raw_pos,'old_raw_character':raw_old,'new_character':new,'canonical_page_start':start,'canonical_window_length':len(local),'canonical_old_window':window,'canonical_supported_window':local,'atom':atom,'source_support':pair})
  conflicts={i for i,a in enumerate(proposals)for j,b in enumerate(proposals)if i!=j and max(a['canonical_page_start'],b['canonical_page_start'])<min(a['canonical_page_start']+a['canonical_window_length'],b['canonical_page_start']+b['canonical_window_length'])}
  edits=[p for i,p in enumerate(proposals)if i not in conflicts];rejected['overlapping_proposals']+=len(conflicts)
  for edit in edits:
   si=edit['section_index'];pos=edit['raw_position'];old=r['sections'][si]['text'];assert old[pos]==edit['old_raw_character'];r['sections'][si]['text']=old[:pos]+edit['new_character']+old[pos+1:]
   atom=edit['atom']
   if atom['kind']=='table_cell':
    table=r['tables'][atom['table_index']];cell=table['rows'][atom['row_array_index']][atom['cell_array_index']];flat=table['cells'][atom['flat_cell_index']];ci=pos-atom['cell_start_in_section'];assert cell['text']==flat['text'] and cell['text'][ci]==edit['old_raw_character'];txt=cell['text'];cell['text']=txt[:ci]+edit['new_character']+txt[ci+1:];flat['text']=cell['text'];table['local_support_correction_unreviewed']=True
  r['text']='\n'.join(x['text']for x in r['sections']);assert len(r['text'])==len(original['text']);assert protected(r['text'])==protected(original['text']);assert [i for i,c in enumerate(r['text'])if c=='\n']==[i for i,c in enumerate(original['text'])if c=='\n']
  for si,section in enumerate(r['sections']):
   if section.get('table_structure_ref'):
    table=next(t for t in r['tables']if t.get('table_id')==section['table_structure_ref']);assert section['text']=='\n'.join('\t'.join(c['text']for c in row)for row in table['rows'])
  ev=OUT/'correction_evidence'/f'{pid}.json';write(ev,{'page_id':pid,'source_image_ref':{'path':s['image_path'],'sha256':s['image_sha256']},'source_original_ref':{'path':s['source_path'],'sha256':s['source_sha256']},'fresh_Rapid_ref':rp['raw_ref'],'fresh_Vision_ref':vp['raw_ref'],'consensus_lines':len(pairs),'edits':edits,'rejected_counts':dict(rejected),'parent_text_sha256':hashlib.sha256(original['text'].encode()).hexdigest(),'output_text_sha256':hashlib.sha256(r['text'].encode()).hexdigest(),'local_confidence_calibrated':False,'formal_cell_association_verified':False})
  r.update({'route':original['route']+'__frozen_round7_dual_local_single_character_support','source_refs':original['source_refs']+[rp['raw_ref'],vp['raw_ref'],ref(ev)],'confidence':None,'local_latency_ms':None,'original_observation_latency_ms':rp['local_latency_ms']+vp['local_latency_ms'],'local_inference_performed_this_fusion_run':False,'local_support_edit_count':len(edits),'local_support_correction_evidence_ref':ref(ev),'handoff_page_ref':None})
  if edits:r['warnings']=original['warnings']+['Frozen round7 Rapid+Vision observation replay supports unreviewed one-character corrections. Numeric/ASCII/Chinese-number/unit sequences and original receipt costs unchanged.']
  assert r['api_request_ids']==original['api_request_ids'];output.append(r);audit.append({'page_id':pid,'edits':len(edits),'consensus_lines':len(pairs),'evidence_ref':ref(ev)});total_reject.update(rejected)
 with(OUT/'candidate.jsonl').open('x',encoding='utf8')as f:
  for row in output:f.write(json.dumps(row,ensure_ascii=False)+'\n')
 report={'status':'frozen_full167_source_supported_candidate_ready_for_score','pages':len(output),'changed_pages':sum(a['edits']>0 for a in audit),'edits':sum(a['edits']for a in audit),'page_audit':audit,'rejected_counts':dict(total_reject),'materialization_wall_seconds':time.perf_counter()-started,'original_Rapid_stage_ref':ref(ORIGINAL_RAPID/'run_report.json'),'original_Vision_freeze_ref':ref(ORIGINAL_VISION/'observations_freeze.json'),'observation_replay_ref':ref(OUT/'observation_replay_audit.json'),'actual_physical_API_receipts':179,'full_cold_CNY':'2.775738','new_API_calls':0,'human_gold_pages':0,'complete_formal_handoff':False,'candidate_ref':ref(OUT/'candidate.jsonl'),'new_local_inference_this_fusion_run':0,'timing_scope':'Offline fusion of same-round frozen actually fresh original167 observations only. Original inference times are historical stage observations; this materialization wall is not new fresh inference, live-cloud or complete OCR pipeline latency.'}
 write(OUT/'correction_report.json',report);print(json.dumps({k:v for k,v in report.items()if k!='page_audit'},ensure_ascii=False))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','prepare','correct']);a=p.parse_args();{'freeze':freeze,'prepare':prepare_replay,'correct':correct}[a.action]()
