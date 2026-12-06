"""Pure source metadata hard guard; all uncertainty means source fallback."""
from __future__ import annotations
import math
def page_guard(document,page_number,width_px,height_px):
 reasons=[];pages=[p for p in document['pages'] if p['page_number']==page_number]
 if len(pages)!=1:return {'pass':False,'reasons':['missing_or_ambiguous_B_execution_page'],'invalid_boxes':[]}
 p=pages[0];w,h=p.get('width'),p.get('height')
 if any(type(v) not in (int,float) or not math.isfinite(v) or v<=0 for v in [w,h,width_px,height_px]):return {'pass':False,'reasons':['invalid_page_dimensions'],'invalid_boxes':[]}
 if p.get('unit')!='pt':reasons.append('unverified_B_coordinate_unit')
 if p.get('rotation',0)!=0 or p.get('deskew_applied',False):reasons.append('unverified_rotation_or_deskew_transform')
 if abs((w/h)/(width_px/height_px)-1)>.02:reasons.append('B_to_canonical_aspect_frame_mismatch')
 tolerance=max(.5,max(w,h)*.002);invalid=[]
 for b in document['blocks']:
  if b['page']!=page_number:continue
  items=[('block',b.get('id'),b.get('bbox'))]
  if b['type']=='table':items += [('cell',f"{b.get('id')}:{c.get('row')}:{c.get('col')}",c.get('bbox')) for c in b.get('table',{}).get('cells',[])]
  for kind,identifier,bb in items:
   bad=not isinstance(bb,list) or len(bb)!=4 or any(type(v) not in (int,float) or not math.isfinite(v) for v in bb)
   if not bad:bad=bb[0]<-tolerance or bb[1]<-tolerance or bb[2]>w+tolerance or bb[3]>h+tolerance or bb[2]<bb[0] or bb[3]<bb[1]
   if bad:invalid.append({'kind':kind,'id':identifier,'bbox':bb})
 if invalid:reasons.append('B_geometry_missing_invalid_or_outside_declared_source_frame')
 return {'pass':not reasons,'reasons':reasons,'invalid_boxes':invalid,'B_width_pt':w,'B_height_pt':h,'canonical_width_px':width_px,'canonical_height_px':height_px,
  'uses_OCR_confidence':False,'reads_reference':False}
