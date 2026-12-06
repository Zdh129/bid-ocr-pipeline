"""Read-only census of actual B raw page frames against the same167 rasters."""
from collections import Counter
from pathlib import Path
import json
from paid_B_geometry import inputs,read,sha,write,BASE
OUT=BASE/'raw_B_geometry_v2'

def raw_page(item,cache):
    pid=item['source']['page_id'];found=[]
    for request in item['B_requests']:
        path=request['output_raw_part']
        if path not in cache:cache[path]=read(path)
        for index,page in enumerate(cache[path].get('pages',[])):
            relative=str(page.get('page_num',index))
            source_number=request.get('response_page_map',{}).get(relative)
            if source_number is None:source_number=sorted(request['page_map'],key=int)[index]
            if request['page_map'].get(str(source_number))==pid:
                found.append((page,request,index))
    assert len(found)==1,(pid,len(found))
    return found[0]

def rectangles(page):
    values=[]
    for kind in ['layouts','tables','images','seals']:
        for index,region in enumerate(page.get(kind) or []):
            if region.get('position'):values.append((kind,str(region.get('layout_id',index)),region['position']))
            for subkind in ['cells','content_layouts']:
                for ci,child in enumerate(region.get(subkind) or []):
                    if child.get('position'):values.append((kind+'/'+subkind,str(child.get('layout_id',ci)),child['position']))
    return values

def main():
    cache={};rows=[];counts=Counter()
    for item in inputs():
        src=item['source'];page,request,index=raw_page(item,cache);meta=page.get('meta') or {}
        w,h=meta.get('page_width'),meta.get('page_height');angle=meta.get('page_angle',page.get('page_angle'))
        invalid=[];valid=0
        for kind,rid,pos in rectangles(page):
            if len(pos)!=4 or not w or not h:invalid.append({'kind':kind,'id':rid,'position':pos,'reason':'invalid_position_or_frame'});continue
            x,y,rw,rh=pos
            if min(x,y,rw,rh)<0 or x+rw>w or y+rh>h:
                invalid.append({'kind':kind,'id':rid,'position':pos,'reason':'outside_raw_meta_page_frame'})
            else:valid+=1
        ratio_direct=(src['width_px']/src['height_px'])/(w/h) if w and h else None
        ratio_swapped=(src['width_px']/src['height_px'])/(h/w) if w and h else None
        rows.append({'cohort':src['cohort'],'page_id':src['page_id'],'source_width_px':src['width_px'],'source_height_px':src['height_px'],
                     'raw_meta':meta,'raw_page_angle':page.get('page_angle'),'direct_aspect_ratio':ratio_direct,
                     'swapped_aspect_ratio':ratio_swapped,'raw_valid_rectangles':valid,'raw_out_of_frame_rectangles':invalid,
                     'raw_source':{'path':request['output_raw_part'],'sha256':sha(request['output_raw_part']),
                                   'request_id':request['request_id'],'raw_page_array_index':index,'raw_page_num':page.get('page_num')},
                     'source_raster':{'path':src['raster_path_absolute'],'sha256':src['raster_sha256_actual']}})
        counts.update({'pages':1,'angle_'+str(angle):1,'pages_raw_out_of_frame':bool(invalid),'raw_out_of_frame_rectangles':len(invalid)})
    write(OUT/'raw_frame_census.json',{'counts':dict(counts),'pages':rows,'no_clipping_applied':True,'production_normalized_untouched':True})
    print(json.dumps(dict(counts)));print([(r['page_id'],r['raw_meta'].get('page_angle'),r['direct_aspect_ratio'],r['swapped_aspect_ratio']) for r in rows if r['raw_meta'].get('page_angle')])
if __name__=='__main__':main()
