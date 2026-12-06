"""Explicitly paid raw-B literal observations attached to calibrated geometry.

This module is for paid-B consensus/control diagnostics. It never supplies text
to the separate Vision-only body/table candidate.
"""
from raw_B_geometry import project_item,CACHE
from raw_B_geometry_stats import raw_page

def paid_regions(item):
    s=item['source'];projection=project_item(item,s['width_px'],s['height_px']);page,request,index=raw_page(item,CACHE)
    texts={}
    for b in page.get('layouts') or []:
        if b.get('type') not in {'table','image','seal'}:texts[b['layout_id']]=b.get('text','')
    for table in page.get('tables') or []:
        for i,cell in enumerate(table.get('cells') or []):texts[f'{table["layout_id"]}/cell{i}']=cell.get('text','')
    for image in page.get('images') or []:
        for i,child in enumerate(image.get('content_layouts') or []):
            texts[child.get('layout_id',f'{image["layout_id"]}/image_text{i}')]=child.get('text','')
    result=[]
    for region in projection['body']+projection['cells']:
        result.append({**region,'B_text':texts.get(region['owner_id'],''),'paid_B_literal_source':'actual_raw_B_layout_cell_or_image_content_layout',
                       'source_B_block_id':region.get('source_B_table_id',region['owner_id'])})
    return result,projection,page,request,index
