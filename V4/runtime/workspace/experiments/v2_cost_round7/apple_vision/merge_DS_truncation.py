"""Frozen loss-preserving source-space parent/crop observation merge.

No API or resend. Actual missing/failed/length states remain explicit, and all
167 source pages remain. Unboxed text is never assigned a fabricated OCR bbox.
"""
from collections import Counter
from datetime import datetime,timezone
from decimal import Decimal
from html.parser import HTMLParser
import argparse,copy,hashlib,json,re
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'test_run/v2_cost_round7/apple_vision/deepseek_truncation_fallback_v1'
STATE=ROOT/'test_run/collection'
PURPOSES={'rich_layout_recognition':'rich','text_recognition':'text'}
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def rows(p):return [json.loads(l) for l in Path(p).read_text().splitlines() if l]
def value_sha(v):return hashlib.sha256(json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def write(p,v):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x',encoding='utf8') as f:json.dump(v,f,ensure_ascii=False,indent=2)
def identity(q):
    d={'provider':'deepseek','official_host':'api.deepseek.com','endpoint':q['endpoint'],'input_sha256':q['input_sha256'],'params':q['params']}
    return value_sha(d),d

class VisibleHTML(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.parts=[]
    def handle_starttag(self,t,a):
        if t in {'br','tr','p','div'}:self.parts.append('\n')
    def handle_endtag(self,t):
        if t in {'td','th','tr','p','div'}:self.parts.append('\n')
    def handle_data(self,d):self.parts.append(d)
SPECIAL=re.compile(r'<[｜|]([^<>]*?)[｜|]>')
REGION=re.compile(r'<[｜|]ref[｜|]>(.*?)<[｜|]/ref[｜|]>\s*<[｜|]box[｜|]>(.*?)<[｜|]/box[｜|]>',re.S)
def visible(s):
    p=VisibleHTML();p.feed(SPECIAL.sub('',s));return ''.join(p.parts)
def parse_crop(raw,mapping,view_id):
    matches=list(REGION.finditer(raw));result=[];lead=raw[:matches[0].start()] if matches else raw
    def add(label,text,content,boxes,start,end,suffix):
        mapped=None
        if boxes:
            x,y=mapping['crop_origin_original_px'];w,h=mapping['crop_size_px']
            mapped=[[x+b[0]*w/1000,y+b[1]*h/1000,x+b[2]*w/1000,y+b[3]*h/1000] for b in boxes]
        result.append({'observation_id':view_id+'/'+suffix,'region_id':view_id+'/'+suffix,'provider_label':label,
                       'text':text,'raw_content':content,'provider_bbox_normalized_0_1000':boxes,'boxes_original_px':mapped,
                       'source_view_id':view_id,'source_view_rect_original_px':mapping['crop_rect_xyxy_original_px'],
                       'raw_start':start,'raw_end':end,'confidence':None,
                       'coordinate_transform':mapping['normalized_1000_to_original_px_affine'],
                       'crop_contract':mapping['crop_contract'],'cross_crop_table_topology_merged':False})
    if lead.strip():add('unclassified',visible(lead),lead,None,0,len(lead),'LEAD')
    for i,m in enumerate(matches):
        end=matches[i+1].start() if i+1<len(matches) else len(raw);content=raw[m.end():end];boxes=None
        try:
            boxes=json.loads(m.group(2))
            if not boxes or not isinstance(boxes,list) or any(not isinstance(b,list) or len(b)!=4 or any(type(v) not in (int,float) or not 0<=v<=1000 for v in b) or b[0]>b[2] or b[1]>b[3] for b in boxes):boxes=None
        except (ValueError,TypeError):boxes=None
        add(m.group(1),visible(content),content,boxes,m.start(),end,f'R{i+1:04d}')
    assert lead+''.join(raw[m.start():(matches[i+1].start() if i+1<len(matches) else len(raw))] for i,m in enumerate(matches))==raw
    return result
def area(b):return max(0,b[2]-b[0])*max(0,b[3]-b[1])
def intersect(a,b):return [max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])]
def union(bb):return [min(b[0] for b in bb),min(b[1] for b in bb),max(b[2] for b in bb),max(b[3] for b in bb)]
def iou(a,b):
    overlap=area(intersect(a,b));return overlap/max(area(a)+area(b)-overlap,1e-12)
def inside_center(a,b):return b[0]<=(a[0]+a[2])/2<=b[2] and b[1]<=(a[1]+a[3])/2<=b[3]
def parent_observations(row,source):
    regions={r['region_id']:r for r in row.get('regions') or []};result=[];w=source['original_manifest_row']['width_px'];h=source['original_manifest_row']['height_px']
    for i,s in enumerate(row['sections']):
        r=regions.get(s.get('source_region_id'));rid=f'{row["page_id"]}__PARENT/S{i:04d}'
        result.append({'observation_id':rid,'region_id':rid,'provider_label':r['provider_label'] if r else 'unclassified','text':s['text'],
                       'raw_content':r['raw_content'] if r else s['text'],'boxes_original_px':r.get('boxes_original_px') if r else None,
                       'source_view_id':row['page_id']+'__PARENT','source_view_rect_original_px':[0,0,w,h],
                       'confidence':None,'source_parent_provider_finish_reason':row['provider_finish_reason'],
                       'cross_crop_table_topology_merged':False})
    return result
def merge_observations(observations):
    kept=[];duplicates=[];conflicts=[]
    for order,o in enumerate(observations):
        o={**o,'input_observation_order':order};box=union(o['boxes_original_px']) if o.get('boxes_original_px') else None;duplicate=None
        if box and o['text'].strip():
            for prev in kept:
                if prev['source_view_id']==o['source_view_id'] or not prev.get('boxes_original_px'):continue
                common=intersect(prev['source_view_rect_original_px'],o['source_view_rect_original_px'])
                if area(common)<=0 or not all(inside_center(b,common) for b in o['boxes_original_px']+prev['boxes_original_px']):continue
                piou=iou(box,union(prev['boxes_original_px']));same=o['text']==prev['text'] and o['provider_label']==prev['provider_label']
                if o['provider_label'].strip().lower()=='table':same=bool(same and o['raw_content']==prev['raw_content'])
                if same and piou>=.7:duplicate=prev;break
                if piou>=.2 and o['text']!=prev['text']:
                    conflicts.append({'left':prev['observation_id'],'right':o['observation_id'],'bbox_IoU':piou,
                                      'left_text':prev['text'],'right_text':o['text'],'decision':'both_retained_no_partial_string_or_table_splice'})
        if duplicate:
            duplicates.append({'removed_observation_id':o['observation_id'],'retained_observation_id':duplicate['observation_id'],
                               'literal':o['text'],'provider_label':o['provider_label'],'removed_boxes_original_px':o['boxes_original_px'],
                               'reason':'same_exact_Unicode_literal_label_and_source_overlap_bbox_IoU_ge0.7'})
        else:kept.append(o)
    kept.sort(key=lambda o:(0,*union(o['boxes_original_px'])[:2][::-1],o['input_observation_order']) if o.get('boxes_original_px') else (1,0,0,o['input_observation_order']))
    before=Counter(c for o in observations for c in o['text'] if not c.isspace())
    after=Counter(c for o in kept for c in o['text'] if not c.isspace())+Counter(c for d in duplicates for c in d['literal'] if not c.isspace())
    assert before==after and len(kept)+len(duplicates)==len(observations)
    return kept,duplicates,conflicts

def run(purpose,output):
    output=Path(output).resolve();plan_path=OUT/f'plan_{purpose}.json';plan=read(plan_path);freeze=read(OUT/'rules_before_preparation_and_provider.json')
    for p,v in freeze['files_sha256'].items():assert sha(p)==v,p
    parent_ref=plan['parent_candidate_ref'];assert sha(parent_ref['path'])==parent_ref['sha256']
    parent=rows(parent_ref['path']);assert len(parent)==len({r['page_id'] for r in parent})==167
    common={r['page_id']:r for r in read(ROOT/'test_run/v2_cost_round7/source_input_manifest.json')['pages']};ledger=read(STATE/'ledger.json')['requests']
    bypid={};view_statuses=[];success_price=Decimal(0);uncertain_price=Decimal(0);receipt_refs={};status_counts=Counter()
    for q in plan['requests']:
        assert sha(q['input_file'])==q['input_sha256'];key,ident=identity(q);entry=ledger.get(key);status=entry['status'] if entry else 'not_submitted'
        vr={'view_id':q['view_id'],'original_page_id':q['original_page_id'],'request_id':q['request_id'],'physical_key':key,'status':status,
            'mapping':q['source_page_mapping'],'observations':[],'finish_reason':None,'receipt_ref':None,'attempt_ref':None}
        if status=='success':
            rp=STATE/'responses'/f'{key}.json';assert sha(rp)==entry['response_sha256'];receipt=read(rp);assert receipt['identity']==ident
            response=receipt['response'];assert response['purpose']==purpose and response['page_count']==1 and len(response['pages'])==1 and response['pages'][0]['index']==0
            actual=response['pages'][0];assert Decimal(receipt['modeled_peak_uncached_cost_CNY'])==Decimal('.0015')
            success_price+=Decimal('.0015');ref={'path':str(rp),'sha256':sha(rp),'request_id':q['request_id'],'physical_key':key,'cold_modeled_API_CNY':'0.0015'}
            receipt_refs[key]=ref;vr['receipt_ref']=ref;vr['finish_reason']=actual['finish_reason'];vr['actual_page']=actual
            vr['observations']=parse_crop(actual['text'],q['source_page_mapping'],q['view_id'])
        elif entry:
            uncertain_price+=Decimal('.0015')
            if entry.get('attempt_response_file'):
                p=Path(entry['attempt_response_file']);vr['attempt_ref']={'path':str(p),'sha256':sha(p)}
        status_counts[status]+=1;view_statuses.append(vr);bypid.setdefault(q['original_page_id'],[]).append(vr)
        path=output/'actual_view_states'/f'{q["view_id"]}.json';write(path,vr);vr['raw_view_ref']={'path':str(path),'sha256':sha(path)}
    result=[];audits=[];changed=0;duplicate_count=0;conflict_count=0
    for row in parent:
        pid=row['page_id'];new=copy.deepcopy(row);new['route']='DS_frozen_truncation_fallback_'+purpose
        if pid not in bypid:
            new['truncation_fallback']={'triggered':False,'parent_provider_finish_reason':row['provider_finish_reason'],'parent_text_unchanged':True};result.append(new);continue
        assert row['provider_finish_reason']=='length';views=bypid[pid];assert len(views)==2
        original_obs=parent_observations(row,common[pid]);observations=original_obs+[o for v in views for o in v['observations']]
        kept,duplicates,conflicts=merge_observations(observations);duplicate_count+=len(duplicates);conflict_count+=len(conflicts)
        new['text']='\n'.join(o['text'] for o in kept);new['sections']=[{'section':'unclassified','text':o['text'],'source_region_id':o['region_id'],'source_view_id':o['source_view_id']} for o in kept];new['regions']=kept
        new['provider_finish_reason']=row['provider_finish_reason']
        audit={'page_id':pid,'purpose':purpose,'parent_original_observation_ref':{'path':parent_ref['path'],'sha256':parent_ref['sha256']},
               'parent_provider_finish_reason':row['provider_finish_reason'],'all_source_observations':observations,'retained_observation_ids':[o['observation_id'] for o in kept],
               'deduplications':duplicates,'overlap_conflicts':conflicts,'unboxed_observation_ids':[o['observation_id'] for o in kept if not o.get('boxes_original_px')],
               'table_topologies_spliced':False,'all_visible_glyphs_accounted_for_in_kept_or_exact_spatial_duplicates':True,
               'actual_crop_states':[{'view_id':v['view_id'],'status':v['status'],'finish_reason':v['finish_reason'],'raw_view_ref':v['raw_view_ref']} for v in views],
               'all_crop_receipts_success':all(v['status']=='success' for v in views),'all_crops_finish_stop':all(v['status']=='success' and v['finish_reason']=='stop' for v in views),
               'complete_source_text_coverage_proven':False}
        ap=output/'merge_audits'/f'{pid}.json';write(ap,audit);audits.append(audit)
        new['source_refs']+=[{'path':str(ap),'sha256':sha(ap)}]
        for v in views:
            new['source_refs'].append(v['raw_view_ref'])
            if v['receipt_ref']:new['source_refs'].append(v['receipt_ref'])
            if v['attempt_ref']:new['source_refs'].append(v['attempt_ref'])
            if v['status']!='not_submitted':new['api_request_ids'].append(v['request_id'])
        new['truncation_fallback']={k:v for k,v in audit.items() if k not in {'all_source_observations','deduplications','overlap_conflicts'}}
        new['warnings']+=['Parent length state and fees retained; supplemental success is not proof of full text.','No unboxed text-only or partial-string deduplication; unresolved duplicate insertions may remain.','Cross-crop HTML tables remain independent fragments, never forced into one grid.']
        changed+=new['text']!=row['text'];result.append(new)
    assert len(result)==len({r['page_id'] for r in result})==167
    cp=output/'candidate.jsonl'
    with cp.open('x',encoding='utf8') as f:
        for r in result:f.write(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n')
    write(output/'view_status_summary.json',{'statuses':dict(status_counts),'views':[{'view_id':v['view_id'],'status':v['status'],'finish_reason':v['finish_reason'],'raw_view_ref':v['raw_view_ref']} for v in view_statuses]})
    summary={'status':'actual_views_merged_with_all_failure_states','purpose':purpose,'pages':167,'triggered_original_pages':len(bypid),'planned_crop_views':len(plan['requests']),
             'view_statuses':dict(status_counts),'actual_crop_finish_reasons':dict(Counter(v['finish_reason'] for v in view_statuses if v['status']=='success')),
             'changed_page_texts':changed,'exact_spatial_literal_deduplications':duplicate_count,'overlap_conflicts_retained':conflict_count,
             'parent167_model_API_CNY':'0.2505','actual_success_supplement_model_API_CNY':str(success_price),
             'attempt_uncertain_supplier_upper_CNY':str(uncertain_price),'parent_plus_confirmed_success_model_API_CNY':str(Decimal('.2505')+success_price),
             'planned_full_parent_plus_all_supplement_CNY':plan['full_parent_plus_supplement_model_API_CNY'],
             'candidate_ref':{'path':str(cp),'sha256':sha(cp)},'plan_ref':{'path':str(plan_path),'sha256':sha(plan_path)},
             'all_parent_failure_reasons_retained':True,'all_visible_glyphs_accounted_for':True,'new_API_calls':0,'human_gold_pages':0,'whole167_real_accuracy':None,
             'source_tables_or_partial_strings_force_merged':False}
    write(output/'merge_summary.json',summary)
    print(json.dumps(summary,ensure_ascii=False))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--purpose',choices=list(PURPOSES),required=True);p.add_argument('--output',required=True);a=p.parse_args();run(a.purpose,a.output)
