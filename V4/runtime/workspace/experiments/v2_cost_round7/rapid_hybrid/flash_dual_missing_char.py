"""One frozen source-supported missing-CJK recovery rule; offline full167.

Development motivated by source review, not a new blind test. Selection has no
page whitelist, reference access or score dependency. All uncertain cases abstain.
"""
from __future__ import annotations
import argparse,copy,hashlib,importlib.util,json,re,sys,time
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_dual_missing_char_v1'
PARENT=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_rawB_failure_main_v1/candidate.jsonl'
SOURCE=ROOT/'test_run/v2_cost_round7/source_input_manifest.json'
REPLAY=ROOT/'test_run/v2_cost_round7/rapid_hybrid/flash_dual_support_replay_v4'
HELPER=Path(__file__).with_name('flash_dual_support_replay_v4.py')
spec=importlib.util.spec_from_file_location('frozen_dual_local_geometry_helpers',HELPER);H=importlib.util.module_from_spec(spec);spec.loader.exec_module(H)
NUM=H.NUM
QUANTIFIED_UNIT=re.compile(r'(?:[0-9]+(?:[.,][0-9]+)*|['+NUM+r']+)(?:'+H.UNITS+r'|mm|cm|km|ml|mL|kg|mg|Hz|kW|W|V|A|℃|%|％)')
RULES={'version':'one_missing_CJK_exact_dual_local_source_support_v1','only_one_rule':'Insertion of one nonnumeric CJK character supported by a unique complete original-image local line. No order/watermark rule, no substitutions/deletions, no new guesses.',
 'scope':'All167 frozen source PNG identities and current rawB179 parent pages; no page whitelist, score/gold or failure-list input.',
 'support':'Original round7 frozen Rapid/Vision full-line canonical literals identical and nonempty length8..120; both-direction unique bbox IoU>=.6; reject repeated full literal in either engine, including invalid-frame observations. Local confidence not used as correctness proof.',
 'window':'Search complete parent page for exact local-literal or all N-1 strings produced by removing one eligible source CJK. Exactly one (start,gap) match across entire page; any already-exact whole-line match or seal match ambiguity abstains. Require >=2 canonical characters on each side; whole window within one section and one proven table cell/body atom.',
 'character':'Only one Unicode CJK ideograph not in frozen Chinese numeral alphabet may be inserted. No digit, ASCII, Chinese numeral or punctuation insertion. No source line joining or reordering.',
 'critical':'Complete-page and window ASCII literal runs, Arabic/Chinese numeric runs and value-associated unit token sequences must stay unchanged. Temporal source wording may recover a literal such as a nonnumeric operator; this is source transcription, not semantic correction. Any uncertain protected-token interaction abstains the page.',
 'table':'Update section/rows/flat-cell text together only for uniquely proven Flash row/cell twins. Otherwise abstain; actual B table matrix/cell payloads remain unchanged unless a unique derived text twin exists. No invented bbox/probability/association.',
 'conflicts':'Proposals selected on immutable parent. Overlapping supported windows all rejected; apply remaining insertions in reverse original character position. If final invariants fail, entire page abstains unchanged.',
 'provenance':'Keep every original179 API ID/ref and raw body/table/seal alternative. Both local raw refs/source bbox and insertion evidence retained; seals unchanged. All final confidence unknown and fields unsupported.',
 'cost':'179 actual parent requests remain full cold2.775738. No API/new model/new local inference. Offline fusion timing only, compute/human cost unknown.',
 'admission':'No aggregate compensation, no per-page exemption. Same frozen scoring and full stamp/field/table/source contract gates required; all source changes remain unreviewed. Human gold0, directed development not new blind.'}
def read(p):return json.loads(Path(p).read_text())
def rows(p):return [json.loads(s)for s in Path(p).read_text().splitlines()if s]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def ref(p):return {'path':str(Path(p).resolve()),'sha256':sha(p)}
def write(p,v):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x',encoding='utf8')as f:json.dump(v,f,ensure_ascii=False,indent=2)
def numeric_protected(text):
 text=H.canon(text)
 return {'ASCII_literals':re.findall(r'[!-~]+',text),'number_runs':re.findall(r'[0-9]+(?:[.,][0-9]+)*|['+NUM+r']+',text),'value_unit_tokens':QUANTIFIED_UNIT.findall(text)}
def eligible(c):return H.editable_class(c)=='CJK'and c not in NUM
def deletion_windows(page,line):
 matches=[]
 for gap,c in enumerate(line):
  if gap<2 or gap>len(line)-3 or not eligible(c):continue
  needle=line[:gap]+line[gap+1:];start=page.find(needle)
  while start>=0:matches.append((start,gap));start=page.find(needle,start+1)
 return sorted(set(matches))
def freeze():
 write(OUT/'protocol_before_selection.json',{'frozen_utc':datetime.now(timezone.utc).isoformat(),'rules':RULES,'code_ref':ref(__file__),'helper_ref':ref(HELPER),'parent_ref':ref(PARENT),'source_ref':ref(SOURCE),'Rapid_replay_ref':ref(REPLAY/'replayed_Rapid_observations.jsonl'),'Vision_replay_ref':ref(REPLAY/'replayed_Vision_observations.jsonl'),'replay_audit_ref':ref(REPLAY/'observation_replay_audit.json'),'quality_reference_reads_before_or_during_selection':0,'new_API_calls':0})
def run():
 frozen=read(OUT/'protocol_before_selection.json');assert frozen['rules']==RULES
 for k in ['code_ref','helper_ref','parent_ref','source_ref','Rapid_replay_ref','Vision_replay_ref','replay_audit_ref']:
  r=frozen[k];assert sha(r['path'])==r['sha256']
 opened=[]
 def audit(event,args):
  if event=='open'and args and isinstance(args[0],str):opened.append({'path':str(Path(args[0]).absolute()),'mode':args[1]})
 sys.addaudithook(audit);start=time.perf_counter();parent=rows(PARENT);rr={r['page_id']:r for r in rows(frozen['Rapid_replay_ref']['path'])};vv={r['page_id']:r for r in rows(frozen['Vision_replay_ref']['path'])};sources={p['page_id']:p for p in read(SOURCE)['pages']};assert len(parent)==167 and set(rr)==set(vv)==set(sources)
 output=[];page_audit=[];reject_all=Counter()
 for original in parent:
  pid=original['page_id'];s=sources[pid];rp=rr[pid];vp=vv[pid];assert rp['source_image_sha256']==vp['source_image_sha256']==s['image_sha256']
  for row in [rp,vp]:assert sha(row['raw_ref']['path'])==row['raw_ref']['sha256']
  rawR=read(rp['raw_ref']['path']);rawV=read(vp['raw_ref']['path']);assert rawV['status']=='success'and rawR['image_sha256']==s['image_sha256'];w=s['original_manifest_row']['width_px'];h=s['original_manifest_row']['height_px'];assert rawV['analysis_width_px']==w and rawV['analysis_height_px']==h
  a,b=H.normalize_lines(rawR,rawV,w,h);pairs,reject=H.consensus(a,b);canonical='';where=[]
  assert original['text']=='\n'.join(t['text']for t in original['sections'])
  for si,section in enumerate(original['sections']):
   text,mapping=H.canonical_map(section['text']);assert text==H.canon(section['text']);canonical+=text;where.extend((si,pos)for pos in mapping)
  proposed=[]
  for pair in pairs:
   literal=pair['canonical']
   if literal in canonical:reject['already_complete_source_literal']+=1;continue
   windows=deletion_windows(canonical,literal)
   if len(windows)!=1:reject['missing_or_ambiguous_single_insertion_window']+=1;continue
   offset,gap=windows[0];needle=literal[:gap]+literal[gap+1:]
   if literal in H.canon(original.get('seal')or'')or deletion_windows(H.canon(original.get('seal')or''),literal):reject['seal_match_ambiguity']+=1;continue
   owners=where[offset:offset+len(needle)]
   if any(pos is None for si,pos in owners)or len({si for si,pos in owners})!=1:reject['cross_section_or_nonbijective_NFKC']+=1;continue
   si=owners[0][0];raw_start=owners[0][1];raw_end=owners[-1][1]+1;atom=H.atom_for(original['sections'][si],original,raw_start,raw_end)
   if atom is None:reject['unknown_or_cross_table_cell']+=1;continue
   insertion_position=owners[gap][1];character=literal[gap]
   if numeric_protected(needle)!=numeric_protected(literal):reject['protected_window_literal_change']+=1;continue
   canonical_after=canonical[:offset+gap]+character+canonical[offset+gap:]
   if numeric_protected(canonical_after)!=numeric_protected(canonical):reject['protected_page_literal_change']+=1;continue
   proposed.append({'section_index':si,'raw_insertion_position':insertion_position,'inserted_character':character,'canonical_parent_start':offset,'canonical_parent_window_length':len(needle),'canonical_parent_window':needle,'source_supported_complete_line':literal,'source_gap_position':gap,'atom':atom,'source_support':pair})
  conflicts={i for i,a in enumerate(proposed)for j,b in enumerate(proposed)if i!=j and max(a['canonical_parent_start'],b['canonical_parent_start'])<min(a['canonical_parent_start']+a['canonical_parent_window_length'],b['canonical_parent_start']+b['canonical_parent_window_length'])};edits=[e for i,e in enumerate(proposed)if i not in conflicts];reject['overlapping_proposals']+=len(conflicts);r=copy.deepcopy(original)
  for edit in sorted(edits,key=lambda e:(e['section_index'],e['raw_insertion_position']),reverse=True):
   si=edit['section_index'];pos=edit['raw_insertion_position'];text=r['sections'][si]['text'];r['sections'][si]['text']=text[:pos]+edit['inserted_character']+text[pos:];atom=edit['atom']
   if atom['kind']=='table_cell':
    table=r['tables'][atom['table_index']];cell=table['rows'][atom['row_array_index']][atom['cell_array_index']];flat=table['cells'][atom['flat_cell_index']];assert cell['text']==flat['text'];ci=pos-atom['cell_start_in_section'];text=cell['text'];cell['text']=text[:ci]+edit['inserted_character']+text[ci:];flat['text']=cell['text'];table['source_supported_missing_character_recovery_unreviewed']=True
  r['text']='\n'.join(t['text']for t in r['sections'])
  valid=len(r['text'])==len(original['text'])+len(edits)and numeric_protected(r['text'])==numeric_protected(original['text'])and r['text'].count('\n')==original['text'].count('\n')
  for section in r['sections']:
   if section.get('table_structure_ref'):
    tables=[t for t in r['tables']if t.get('table_id')==section['table_structure_ref']];valid=valid and len(tables)==1 and section['text']=='\n'.join('\t'.join(c['text']for c in row)for row in tables[0]['rows'])
  if not valid:reject['whole_page_invariant_conflict_abstain']+=len(edits);r=copy.deepcopy(original);edits=[]
  evidence=OUT/'evidence'/f'{pid}.json';write(evidence,{'page_id':pid,'source_image_ref':{'path':s['image_path'],'sha256':s['image_sha256']},'Rapid_raw_ref':rp['raw_ref'],'Vision_raw_ref':vp['raw_ref'],'complete_consensus_lines':len(pairs),'insertions':edits,'rejected_counts':dict(reject),'protected_before':numeric_protected(original['text']),'protected_after':numeric_protected(r['text']),'parent_text_SHA256':hashlib.sha256(original['text'].encode()).hexdigest(),'output_text_SHA256':hashlib.sha256(r['text'].encode()).hexdigest(),'no_business_fact_or_source_accuracy_proof_claimed':True})
  r.update({'route':original['route']+'__source_supported_one_missing_CJK_recovery','source_refs':original['source_refs']+[rp['raw_ref'],vp['raw_ref'],ref(evidence)],'confidence':None,'local_latency_ms':None,'new_local_inference_this_fusion':0,'source_supported_insertion_count':len(edits),'insertion_evidence_ref':ref(evidence),'handoff_page_ref':None})
  if edits:r['warnings']=original['warnings']+['One missing nonnumeric CJK recovered from unique exact dual-local source line; unreviewed, not semantic correction or verified field association.']
  assert r['api_request_ids']==original['api_request_ids']and r['seal']==original['seal']and r['seals']==original['seals'];output.append(r);page_audit.append({'page_id':pid,'insertions':len(edits),'evidence_ref':ref(evidence)});reject_all.update(reject)
 with(OUT/'candidate.jsonl').open('x',encoding='utf8')as f:
  for row in output:f.write(json.dumps(row,ensure_ascii=False)+'\n')
 write(OUT/'selection_open_log.json',opened);report={'status':'full167_single_rule_source_supported_insertion_candidate_ready_for_independent_score','pages':len(output),'changed_pages':sum(x['insertions']>0 for x in page_audit),'insertions':sum(x['insertions']for x in page_audit),'page_audit':page_audit,'rejected_counts':dict(reject_all),'materialization_wall_seconds':time.perf_counter()-start,'physical_API_requests':179,'fullcold_API_CNY':'2.775738','new_API_calls':0,'new_local_inference':0,'all_parent_seals_unchanged':True,'formal_handoff_complete':False,'human_gold_pages':0,'directed_development_not_new_blind':True,'candidate_ref':ref(OUT/'candidate.jsonl'),'protocol_ref':ref(OUT/'protocol_before_selection.json'),'selection_open_log_ref':ref(OUT/'selection_open_log.json'),'timing_scope':'Offline frozen-observation replay/fusion only; no complete fresh cold E2E timing.'};write(OUT/'materialization_report.json',report);print(json.dumps({k:v for k,v in report.items()if k!='page_audit'},ensure_ascii=False))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);a=p.parse_args();freeze()if a.action=='freeze'else run()
