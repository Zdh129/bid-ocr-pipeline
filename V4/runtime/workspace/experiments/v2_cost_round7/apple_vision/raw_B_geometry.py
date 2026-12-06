"""Actual raw B frame adapter; no legacy normalized geometry is consumed.

Rotation direction is empirically established by the new known four-rotation
provider probe. Non-quarter deskew/padding and malformed raw rectangles remain
unassigned. No clipping, squeeze-to-page, or OCR-reference correction occurs.
"""
from collections import defaultdict
import math
from pathlib import Path
from paid_B_geometry import BASE,ROOT,read,sha,norm
from raw_B_geometry_stats import raw_page
from calibrate_raw_B import affine,point,polygon_box,box_points

CACHE={}
CALIBRATION=BASE/'raw_B_geometry_v2/synthetic_rotation_calibration.json'
ASPECT_TOLERANCE=.005

def inverse(m):
    a,b,tx=m[0];c,d,ty=m[1];det=a*d-b*c
    return [[d/det,-b/det,(b*ty-d*tx)/det],[-c/det,a/det,(c*tx-a*ty)/det],[0,0,1]]

def project_item(item,width,height):
    src=item['source'];page,request,page_index=raw_page(item,CACHE);meta=page.get('meta') or {}
    rw,rh=meta.get('page_width'),meta.get('page_height');angle=meta.get('page_angle',page.get('page_angle'))
    calibration=read(CALIBRATION)
    quarter=angle in calibration['validated_angles']
    corrected_aspect=(width/height)/((rh/rw) if angle in (90,270) else (rw/rh)) if rw and rh else None
    supported=bool(rw and rh and quarter and corrected_aspect is not None and abs(corrected_aspect-1)<=ASPECT_TOLERANCE)
    m=affine(angle,rw,rh,width,height) if supported else None
    proof={
        'source_frame':{'width':rw,'height':rh,'unit':'actual_B_raw_meta_page_units','rotation':angle,
                        'page_angle':angle,'position_format':'x,y,width,height','origin':'top-left'},
        'target_frame':{'width':width,'height':height,'unit':'original_source_raster_pixels','origin':'top-left'},
        'source_raster_ref':{'path':src['raster_path_absolute'],'sha256':src['raster_sha256_actual']},
        'raw_page_ref':{'path':request['output_raw_part'],'sha256':sha(request['output_raw_part']),
                        'request_id':request['request_id'],'page_array_index':page_index,'page_num':page.get('page_num')},
        'rotation_calibration_ref':{'path':str(CALIBRATION),'sha256':sha(CALIBRATION)},
        'affine_3x3':m,'corrected_aspect_ratio':corrected_aspect,'aspect_tolerance':ASPECT_TOLERANCE,
        'applied_rotation':angle if supported else None,
        'rotation_direction':'counterclockwise' if supported else None,
        'rotation_convention':'raw auto-uprighted frame -> original submitted image',
        'transform_status':'provider_probe_calibrated_quarter_frame' if supported else 'uncertain_no_geometry_assignment',
        'not_a_source_content_or_table_accuracy_verification':True,'legacy_normalized_geometry_used':False,
        'clipping_applied':False,'nonquarter_deskew_padding_inferred':False,
    }
    if supported:
        corners=box_points([0,0,rw,rh]);mapped=[point(m,p) for p in corners];inv=inverse(m)
        returned=[point(inv,p) for p in mapped]
        proof.update({'source_frame_corners':corners,'target_frame_mapped_corners':mapped,
                      'inverse_affine_3x3':inv,'four_corner_roundtrip_max_error':max(math.dist(a,b) for a,b in zip(corners,returned)),
                      'area_scale':abs(m[0][0]*m[1][1]-m[0][1]*m[1][0])})
    invalid=[]
    def region(rid,kind,pos):
        result={'id':rid,'owner_id':rid,'kind':kind,'type':kind,'raw_position':pos,
                'raw_position_format':'x,y,width,height','bbox_original_px':None}
        valid=bool(pos and len(pos)==4 and rw and rh)
        if valid:
            x,y,w,h=pos;valid=min(x,y,w,h)>=0 and x+w<=rw and y+h<=rh and w>0 and h>0
        if not valid:
            result['geometry_status']='invalid_raw_rectangle_not_clipped';invalid.append({'id':rid,'kind':kind,'position':pos})
        elif m is None:result['geometry_status']='unproven_frame_no_assignment'
        else:
            poly=[point(m,p) for p in box_points([pos[0],pos[1],pos[0]+pos[2],pos[1]+pos[3]])]
            result.update({'polygon_original_px':poly,'bbox_original_px':polygon_box(poly),
                           'bbox':polygon_box(poly),'bbox_unit':'px',
                           'geometry_status':'provider_probe_calibrated_frame_unreviewed_content'})
        return result
    blocks=[];cells=[];body=[];seals=[];images=[];text_anchors=[]
    table_raw={t['layout_id']:t for t in page.get('tables') or []}
    image_raw={t['layout_id']:t for t in page.get('images') or []}
    seen=set()
    for index,b in enumerate(page.get('layouts') or []):
        rid=b.get('layout_id',f'layout{index}');kind=b.get('type','body');seen.add(rid)
        if kind=='seal':continue
        projected=region(rid,kind,b.get('position'));projected['block_index']=index;projected['reading_order']=index
        if kind=='table' and rid in table_raw:
            table=table_raw[rid];matrix=table.get('matrix') or [];positions=defaultdict(list)
            for row,line in enumerate(matrix):
                for col,value in enumerate(line):
                    if isinstance(value,int) and value>=0:positions[value].append((row,col))
            projected['table']={'n_rows':len(matrix),'n_cols':max((len(v) for v in matrix),default=0),'cells':[],
                                'raw_matrix':matrix,'matrix_source':'actual_B_raw'}
            for ci,cell in enumerate(table.get('cells') or []):
                cr=region(f'{rid}/cell{ci}','cell',cell.get('position'));cr['source_B_table_id']=rid
                if ci not in positions:
                    cr['geometry_status']='raw_cell_missing_matrix_location_no_assignment';cr['bbox_original_px']=None
                    cr.update(row=-1,col=ci,rowspan=None,colspan=None)
                else:
                    rs=[v[0] for v in positions[ci]];cs=[v[1] for v in positions[ci]]
                    cr.update(row=min(rs),col=min(cs),rowspan=max(rs)-min(rs)+1,colspan=max(cs)-min(cs)+1)
                projected['table']['cells'].append(cr);cells.append(cr)
                if cell.get('text') and cr.get('bbox_original_px'):text_anchors.append((norm(cell['text']),cr['bbox_original_px']))
        elif kind=='image':
            # Do not copy signed image URLs or embedded OCR text into artifacts.
            projected['image_source']='actual_B_raw image geometry + original source raster'
            images.append(projected)
            for ci,child in enumerate(image_raw.get(rid,{}).get('content_layouts') or []):
                ir=region(child.get('layout_id',f'{rid}/image_text{ci}'),'body',child.get('position'))
                ir['block_index']=index+ci/10000;ir['reading_order']=index+ci/10000;ir['type']='image_text'
                blocks.append(ir);body.append(ir)
                if child.get('text') and ir.get('bbox_original_px'):text_anchors.append((norm(child['text']),ir['bbox_original_px']))
        else:
            projected['kind']='body';body.append(projected)
            if b.get('text') and projected.get('bbox_original_px'):text_anchors.append((norm(b['text']),projected['bbox_original_px']))
        blocks.append(projected)
    offset=len(blocks)
    for index,s in enumerate(page.get('seals') or []):
        rid=s.get('layout_id',f'rawseal{index}');sr=region(rid,'seal',s.get('position'))
        text=' '.join([s.get('major_str','')]+[v for v in s.get('minor_strs') or [] if isinstance(v,str)])
        sr.update(text=text,type='seal',block_index=offset+index,reading_order=offset+index,
                  seal_text_source='actual_B_raw_major_str_plus_minor_strs')
        seals.append(sr);blocks.append(sr)
    # Cross-check unique, nontrivial raw/local literals without reading gold.
    rawcounts=defaultdict(list)
    for text,bbox in text_anchors:
        if len(text)>=2:rawcounts[text].append(bbox)
    vision=read(BASE/'raw/pages'/f'{src["page_id"]}.json');localcounts=defaultdict(list)
    from paid_B_geometry import px
    for line in vision['lines']:
        text=norm(line['text'])
        if len(text)>=2:localcounts[text].append(px(line['bbox_normalized'],width,height))
    cross=[]
    for text,boxes in rawcounts.items():
        if len(boxes)==1 and len(localcounts.get(text,[]))==1:
            a,b=boxes[0],localcounts[text][0]
            distance=math.dist([(a[0]+a[2])/2,(a[1]+a[3])/2],[(b[0]+b[2])/2,(b[1]+b[3])/2])
            cross.append({'literal_sha256':__import__('hashlib').sha256(text.encode()).hexdigest(),
                          'literal_chars':len(text),'raw_transformed_bbox':a,'fresh_Vision_bbox':b,
                          'center_error_px':distance,'center_error_fraction_diagonal':distance/math.hypot(width,height)})
    proof['independent_local_literal_crosscheck']={'unique_nonrepeated_anchor_count':len(cross),
          'anchors':cross,'within_0_02_diagonal':sum(c['center_error_fraction_diagonal']<=.02 for c in cross),
          'status':'at_least_three_source_local_anchors_corrobated' if sum(c['center_error_fraction_diagonal']<=.02 for c in cross)>=3 else 'insufficient_or_mismatched_anchors_not_upgraded_to_verified'}
    proof['invalid_raw_rectangles_not_clipped']=invalid
    return {'page':meta,'blocks':blocks,'cells':cells,'body':body,'seals':seals,'images':images,'assets':[],
            'geometry_scale':None,'geometry_transform_proofs':proof,
            'geometry_warnings':['Legacy normalized B geometry bypassed.',
                                 'Unsupported non-quarter deskew and invalid raw rectangles remain unassigned.',
                                 'A calibrated affine does not verify provider OCR, cells or source content.']}
