#!/usr/bin/env python3
"""Independent geometric sanity and frozen-baseline non-expansion audit.
Bounds/schema checks do not establish source-image alignment. No clipping repairs.
"""
from collections import Counter
import argparse,hashlib,importlib.util,json,math,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];HERE=Path(__file__).resolve().parent;OUT=ROOT/'test_run/v2_cost_round7/acceptance'
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def canonical(v):return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
def numbers(v,n):return isinstance(v,list) and len(v)==n and all(isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) for x in v)
def write(p,v):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('x') as f:json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n')
def check_bbox(box,w,h,eps):
 if not numbers(box,4):return 'nonfinite_or_invalid_bbox',None
 x0,y0,x1,y1=box
 if x1<x0 or y1<y0:return 'inverted_bbox',None
 if x0 < -eps or y0 < -eps or x1>w+eps or y1>h+eps:return 'bbox_outside_declared_frame',max(0,-x0,-y0,x1-w,y1-h)
 return None,None

def audit_page(pid,b,row=None):
 issues=[];unknown=[];checks=0;hp=row.get('handoff_page_ref') if row is not None else b['handoff_page_ref']
 if hp:
  p=Path(hp['path']);p=p if p.is_absolute() else ROOT/p
  if not p.is_file() or sha(p)!=hp.get('sha256'):return [{'page_id':pid,'scope':'handoff','reason':'missing_or_changed_handoff_file'}],[],0
  doc=read(p)
 else:
  # No candidate handoff: use only immutable source dimensions for checking
  # observed px boxes; do not borrow baseline structures/observations.
  doc={'handoff':{'canonical_image':b['corpus']['canonical_image']}}
 image=doc.get('handoff',{}).get('canonical_image',b['corpus']['canonical_image']);cw=image.get('width_px');ch=image.get('height_px');dpi=image.get('coordinate_basis_dpi') or image.get('raster_dpi')
 if dpi is None:
  unknown.append({'page_id':pid,'scope':'canonical','reason':'coordinate_basis_dpi_not_declared_px_valid_pt_alignment_unverified','intrinsic_dpi_not_inferred':True})
  dpi=b['corpus']['canonical_image'].get('coordinate_basis_dpi') or b['corpus']['canonical_image'].get('raster_dpi')
 if not all(isinstance(v,(int,float)) and v>0 for v in (cw,ch,dpi)):return [{'page_id':pid,'scope':'canonical','reason':'unknown_or_invalid_canonical_frame'}],[],0
 cpt=(cw*72/dpi,ch*72/dpi);frames={'px':(cw,ch),'pt':cpt}
 def add(scope,reason,box=None,frame=None,severity=None):issues.append({'page_id':pid,'scope':scope,'reason':reason,'bbox':box,'declared_frame':frame,'overflow':severity})
 def scan(v,path,defaultunit='pt',localframes=None):
  nonlocal checks
  f=localframes or frames
  if isinstance(v,dict):
   for key,x in v.items():
    if key in ('bbox','bbox_px','bbox_pt','source_bbox','canonical_bbox','source_bbox_px','polygon_px','polygon_pt','source_pixel_bbox','source_pixel_polygon','source_bbox_pt','bbox_original_px','polygon_original_px','raw_transformed_bbox','fresh_Vision_bbox') and x is not None:
     unit='px' if key.endswith('_px') or key in ('source_pixel_bbox','source_pixel_polygon','raw_transformed_bbox','fresh_Vision_bbox') else 'pt' if key.endswith('_pt') else v.get('source_bbox_unit') if key=='source_bbox' else v.get('bbox_unit',defaultunit)
     unit=unit or defaultunit
     if unit not in f:unknown.append({'page_id':pid,'scope':path+'.'+key,'reason':'unknown_coordinate_unit','unit':unit});continue
     w,h=f[unit];eps=max(.5,min(w,h)*.0001);box=x
     if 'polygon' in key:
      if not isinstance(x,list) or len(x)<3 or any(not numbers(y,2) for y in x):add(path+'.'+key,'invalid_polygon');continue
      box=[min(y[0] for y in x),min(y[1] for y in x),max(y[0] for y in x),max(y[1] for y in x)]
     checks+=1;reason,severity=check_bbox(box,w,h,eps)
     if reason:add(path+'.'+key,reason,box,{'width':w,'height':h,'unit':unit},severity)
    # Referenced old source coordinate arrays remain explicitly raw evidence.
    if key not in ('bbox','bbox_px','bbox_pt','source_bbox','canonical_bbox','source_bbox_px','polygon_px','polygon_pt'):scan(x,path+'.'+key,v.get('bbox_unit',defaultunit),f)
  elif isinstance(v,list):
   for i,x in enumerate(v):scan(x,path+f'[{i}]',defaultunit,f)
 # Core page dimensions and rotation must conserve the canonical source frame.
 for i,pg in enumerate(doc.get('pages',[])):
  if pg.get('rotation',0) not in (0,90,180,270):add(f'core.pages[{i}]','unsupported_rotation')
  if pg.get('unit','pt')=='pt':
   pw,ph=pg.get('width'),pg.get('height')
   if isinstance(pw,(int,float)) and isinstance(ph,(int,float)) and (abs(pw-cpt[0])>1.5 or abs(ph-cpt[1])>1.5):add(f'core.pages[{i}]','page_dimensions_not_canonical_scale',[0,0,pw,ph],{'width':cpt[0],'height':cpt[1],'unit':'pt'})
 scan(doc.get('blocks',[]),'core.blocks')
 ho=doc.get('handoff',{})
 for key in ('final_output','raw_layout_evidence','table_lineage','ocr_observations','local_table_evidence','local_ownership_audit'):scan(ho.get(key),f'handoff.{key}')
 if row:
  for key in ('regions','tables','seals'):scan(row.get(key),'candidate.'+key,'px')
 # Follow declared normalized intermediate documents, selected execution page
 # only. This exposes historical B boxes beyond their own page dimensions.
 refs=[];raw=ho.get('raw_layout_evidence',{}).get('intermediate_file')
 if raw:refs.append(('upstream_B_document',raw))
 for st in ho.get('structured_stage_evidence',[]):
  if isinstance(st,dict) and st.get('document_file'):refs.append((st.get('source_stage','document'),st['document_file']))
 n=b['source']['execution_page_number'];seen=set()
 for stage,ref in refs:
  rp=Path(ref.get('path',''));rp=rp if rp.is_absolute() else ROOT/rp
  if str(rp) in seen:continue
  seen.add(str(rp))
  if not rp.is_file() or sha(rp)!=ref.get('sha256'):add('reference.'+stage,'referenced_geometry_document_hash_mismatch');continue
  d=read(rp)
  if not isinstance(d,dict) or not d.get('pages') or not isinstance(d.get('blocks'),list):continue
  pg=next((x for x in d['pages'] if x.get('page_number')==n),None)
  if not pg:unknown.append({'page_id':pid,'scope':'reference.'+stage,'reason':'selected_page_frame_missing'});continue
  w,h=pg.get('width'),pg.get('height');unit=pg.get('unit','pt')
  if not all(isinstance(x,(int,float)) and x>0 for x in (w,h)):add('reference.'+stage,'invalid_referenced_page_frame');continue
  lframes={**frames,unit:(w,h)}
  for block in d['blocks']:
   if block.get('page')==n:scan(block,'reference.'+stage+'.block:'+str(block.get('id')),'pt',lframes)
 # Optional explicit affine proof: inspect rotation, four-corner conservation,
 # invertibility and round-trip. A point inside bounds alone proves no alignment.
 proofs=(row or {}).get('geometry_transform_proofs',[])
 if isinstance(proofs,dict):proofs=[proofs]
 proofs=list(proofs)
 def nested_proofs(v):
  if isinstance(v,dict):
   for k,x in v.items():
    if k=='geometry_transform_proof' and isinstance(x,dict):proofs.append(x)
    else:nested_proofs(x)
  elif isinstance(v,list):
   for x in v:nested_proofs(x)
 nested_proofs(ho.get('final_output',{}))
 for i,proof in enumerate(proofs):
  if not isinstance(proof,dict):add(f'transform_proof[{i}]','invalid_proof_object');continue
  scope=f'transform_proof[{i}]';sf=proof.get('source_frame',{});tf=proof.get('target_frame',{});m=proof.get('affine_3x3');rot=proof.get('applied_rotation',sf.get('rotation',sf.get('page_angle')))
  if m is None and proof.get('transform_status')=='uncertain_no_geometry_assignment':
   unknown.append({'page_id':pid,'scope':scope,'reason':'explicit_abstention_no_geometry_assigned','source_page_angle':sf.get('page_angle'),'not_alignment_verified':True})
   continue
  if not isinstance(rot,(int,float)) or not math.isfinite(rot):add(scope,'rotation_missing_or_nonfinite')
  if not isinstance(m,list) or len(m)!=3 or any(not numbers(r,3) for r in m):add(scope,'missing_or_invalid_affine_matrix');continue
  if any(abs(m[2][j]-[0,0,1][j])>1e-9 for j in range(3)):add(scope,'non_affine_last_row');continue
  det=m[0][0]*m[1][1]-m[0][1]*m[1][0]
  if abs(det)<1e-12:add(scope,'noninvertible_transform');continue
  if isinstance(rot,(int,float)) and math.isfinite(rot) and proof.get('rotation_direction') in ('clockwise','counterclockwise'):
   measured=math.degrees(math.atan2(m[1][0],m[0][0]));expected_rot=rot if proof['rotation_direction']=='clockwise' else -rot
   if abs((measured-expected_rot+180)%360-180)>.1:add(scope,'affine_rotation_does_not_match_declared_direction')
  sw,sh=sf.get('width'),sf.get('height');tw,th=tf.get('width'),tf.get('height')
  if not all(isinstance(v,(int,float)) and v>0 for v in (sw,sh,tw,th)):add(scope,'transform_frame_dimensions_missing');continue
  points=[]
  for x,y in [(0,0),(sw,0),(sw,sh),(0,sh)]:points.append([m[0][0]*x+m[0][1]*y+m[0][2],m[1][0]*x+m[1][1]*y+m[1][2]])
  roundtrip_error=0.0
  for (sx0,sy0),(tx0,ty0) in zip([(0,0),(sw,0),(sw,sh),(0,sh)],points):
   ux,uy=tx0-m[0][2],ty0-m[1][2]
   rx=(m[1][1]*ux-m[0][1]*uy)/det;ry=(-m[1][0]*ux+m[0][0]*uy)/det
   roundtrip_error=max(roundtrip_error,abs(rx-sx0),abs(ry-sy0))
  if roundtrip_error>max(1e-5,max(sw,sh)*1e-8):add(scope,'inverse_roundtrip_not_conserved',frame={'max_source_error':roundtrip_error})
  box=[min(x[0] for x in points),min(x[1] for x in points),max(x[0] for x in points),max(x[1] for x in points)];reason,over=check_bbox(box,tw,th,max(.5,min(tw,th)*.0001))
  if reason:add(scope,'transformed_source_corners_outside_target',box,{'width':tw,'height':th,'unit':tf.get('unit')},over)
  expected=abs(tw*th/(sw*sh))
  if abs(abs(det)-expected)>max(1e-6,expected*.005):add(scope,'source_to_target_area_not_conserved',frame={'determinant':det,'expected_abs_area_scale':expected})
  # Full-frame transforms must reach all target edges. Crops require explicit
  # crop contract, not a hidden scale reduction to force coordinates in bounds.
  if not proof.get('crop_contract') and any(abs(x-y)>max(1.5,min(tw,th)*.001) for x,y in zip(box,[0,0,tw,th])):add(scope,'full_source_frame_not_conserved',box,{'width':tw,'height':th})
 return issues,unknown,checks

def fingerprint(issue):
 # Baseline legacy issues may persist but cannot expand in count, geometry or
 # affected coordinate frame. Changed artifacts do not erase inherited defects.
 return canonical({k:issue.get(k) for k in ('page_id','scope','reason','bbox','declared_frame')})
def freeze_baseline():
 base=read(OUT/'baseline_pages.json');issues=[];unknown=[];checks=0
 for pid,b in base.items():i,u,n=audit_page(pid,b);issues+=i;unknown+=u;checks+=n
 value={'schema':'r7-baseline-geometry-issues:1.0','baseline':'formal1.2.0','geometry_checks':checks,'issues':issues,'unknowns':unknown,'issue_count':len(issues),'affected_pages':sorted({i['page_id'] for i in issues}),'baseline_geometry_correct':not issues,'source_gold_or_production_modified':False,'schema_pass_does_not_prove_geometry':True,'new_API_calls':0}
 write(OUT/'baseline_geometry_issues_v2.json',value);print(json.dumps({k:value[k] for k in ('geometry_checks','issue_count','affected_pages')}));return value

def run(candidate,out):
 spec=importlib.util.spec_from_file_location('r7_geom_accept',HERE/'accept.py');acc=importlib.util.module_from_spec(spec);spec.loader.exec_module(acc);acc.offline();acc.verify()
 baseline=read(OUT/'baseline_geometry_issues_v2.json');base=read(OUT/'baseline_pages.json');rows=acc.load_candidate(candidate);issues=[];unknown=[];checks=0
 for pid,b in base.items():
  if pid not in rows:issues.append({'page_id':pid,'scope':'candidate','reason':'page_missing'});continue
  if not rows[pid].get('handoff_page_ref'):
   issues.append({'page_id':pid,'scope':'candidate','reason':'complete_handoff_geometry_not_supplied'})
   # Still inspect explicit candidate px boxes against the source raster.
  i,u,n=audit_page(pid,b,rows[pid]);issues+=i;unknown+=u;checks+=n
 old=Counter(fingerprint(i) for i in baseline['issues']);seen=Counter();new=[];inherited=[]
 for i in issues:
  fp=fingerprint(i);seen[fp]+=1
  (inherited if seen[fp]<=old[fp] else new).append(i)
 value={'schema':'r7-geometry-nonexpansion-audit:1.0','candidate':{'path':str(Path(candidate).resolve()),'sha256':sha(candidate)},'baseline_issue_file':{'path':str((OUT/'baseline_geometry_issues_v2.json').resolve()),'sha256':sha(OUT/'baseline_geometry_issues_v2.json')},'geometry_checks':checks,'geometry_nonexpansion_gate_pass':not new,'all_geometry_known_correct':not issues and not unknown,'inherited_baseline_issue_count':len(inherited),'new_or_expanded_issue_count':len(new),'new_or_expanded_issues':new,'inherited_baseline_issues':inherited,'unknowns':unknown,'scope_limit':'Bounds/rotation/conservation sanity only. In-bounds coordinates can still be wrongly aligned; literal ownership/visual source validation remains necessary. Legacy B geometry is unapproved evidence and cannot become verified through schema pass.','new_API_calls':0}
 write(out,value);print(json.dumps({k:value[k] for k in ('geometry_checks','geometry_nonexpansion_gate_pass','inherited_baseline_issue_count','new_or_expanded_issue_count')}));return value
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=('freeze-baseline','candidate'));p.add_argument('--candidate');p.add_argument('--out');a=p.parse_args();freeze_baseline() if a.action=='freeze-baseline' else run(a.candidate,a.out)
