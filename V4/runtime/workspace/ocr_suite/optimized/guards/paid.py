"""Use only physically paid B/P2 anchors, never the derived original view."""
from __future__ import annotations
from pathlib import Path

from ocr_suite.core import engine as E,u_gate as G
from ocr_suite.core.request_cache import LedgerReceiptCache
from ocr_suite.rules.retry import _canonical_response
from .lexical import tokens_for_word,compare,contained

PROTOCOL=E.read_json(Path(__file__).with_name('protocol.json'))


def overlap_area(a,b):
    return max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))


class PaidAnchorGuard:
    def __init__(self,segment,*,p2_main_requests,B_requests,state_dir):
        self.segment=segment;self.tokens={};self.images={};self.anchors={};self.paid_keys=set();self.source_inputs={}
        self.frames={int(p['page']):p for p in E.read_json(Path(segment['p2_scheme_a'])/'call_summary.json')['pages']}
        cache=LedgerReceiptCache(state_dir);expected=set(segment['page_map'].values());B_pages=set()
        for request in B_requests:
            if request['endpoint']!='docparser_standard' or request.get('file_id',request.get('segment'))!=segment['tag']:
                raise ValueError('Paid B anchor must be the actual source-file standardB request')
            cache.get_request(request,verify_input=True)
            key,_=G.identity(request);self.paid_keys.add(key);B_pages|=set(request['page_map'].values())
        if not expected<=B_pages:raise ValueError('Paid B closure does not cover configured source pages')
        seen_pages=set()
        for request in p2_main_requests:
            q=int(request['page'])
            if request['endpoint']!='accurate' or request.get('file_id',request.get('segment'))!=segment['tag'] or q in seen_pages:
                raise ValueError('P2 anchor request identity or page occurrence is unsupported')
            pg=self.frames[q]
            if E.sha(pg['image_ref'])!=request['canonical_sha256']:
                raise ValueError('Paid P2 canonical raster differs from actual staged view')
            actual=_canonical_response(cache.get_request(request,verify_input=True),request)
            path=Path(segment['p2_scheme_a'])/'raw'/f'p{q:02d}_main_accurate.json'
            staged=E.read_json(path)
            if staged.get('words_result')!=actual.get('words_result'):
                raise ValueError('Staged P2 main differs from actual paid receipt words/coordinates/confidences')
            key,_=G.identity(request);seen_pages.add(q);self.paid_keys.add(key);self.source_inputs[str(path)]=E.sha(path)
            self.anchors[q]={'actual_request_id':request['request_id'],'actual_request_key_sha256':key,
                             'source_role':'paid_P2_main','original_logical_view_is_independent_vote':False}
            sx,sy=pg['width_pdf']/pg['width_px'],pg['height_pdf']/pg['height_px']
            self.tokens[q]=[t for word in actual.get('words_result') or [] for t in tokens_for_word(word,sx,sy,'actual_paid_P2_main')]
        if seen_pages!={int(q) for q in segment['page_map']}:
            raise ValueError('Every configured P2main occurrence needs an actual paid anchor')
        B_path=Path(segment['orig_b_doc']);self.source_inputs[str(B_path)]=E.sha(B_path)
        for block in E.read_json(B_path)['blocks']:
            q=int(block['page'])
            if block['type']=='image':self.images.setdefault(q,[]).append(block);continue
            if block['type']=='seal':continue
            for item in block.get('table',{}).get('cells',[]) if block['type']=='table' else [block]:
                text=item.get('text') or '';bbox=item.get('bbox')
                if not bbox or not text or '\n' in text:continue
                word={'text':text,'location':{'left':bbox[0],'top':bbox[1],'width':bbox[2]-bbox[0],'height':bbox[3]-bbox[1]}}
                self.tokens.setdefault(q,[]).extend(tokens_for_word(word,provider='actual_paid_B_singleline_or_cell'))
        self.provenance={'paid_anchor_keys':sorted(self.paid_keys),'paid_anchor_occurrences':self.anchors,
                         'derived_original_view_opened':False,'derived_original_view_counts_as_second_vote':False,
                         'normalized_B_conversion_requires_upstream_verification':True}

    def decide(self,request,source,candidate,output=None):
        q=int(request['page']);pg=self.frames[q];sx,sy=pg['width_pdf']/pg['width_px'],pg['height_pdf']/pg['height_px']
        kind=request['kind'];conflicts=[];unknown=[];image_hits=[];rois=[]
        if kind=='coverage_retry':
            if source.get('scheme_a')!='p2_scheme_a':raise ValueError('R6 has no paid original-main/coverage anchor or second vote')
            import opt2_scheme_a_call as A
            rois=[[m['src'][0]*sx,m['src'][1]*sy,m['src'][2]*sx,m['src'][3]*sy] for m in source['metas']]
            mapped=A.map_back(candidate.get('words_result') or [],source['metas'],source['scale'])
            new=[t for word in mapped for t in tokens_for_word(word,sx,sy)]
            conflicts=compare(self.tokens.get(q,[]),new,rois)
            unknown=[{'reason':'retained_critical_token_without_independent_character_geometry','reference':t}
                     for t in self.tokens.get(q,[]) if not t['geometry_resolvable'] and any(contained(t['bbox_pt'],roi) for roi in rois)]
        elif kind=='vertical':
            rois=[[v*72/200 for v in source['unit']['box_px']]]
            unknown=[{'reason':'vertical_critical_anchor_requires_single_request_or_piecewise_review','reference':t}
                     for t in self.tokens.get(q,[]) if any(contained(t['bbox_pt'],roi) for roi in rois)]
        elif kind!='reread':
            raise ValueError('Unsupported R6 supplemental role')
        for image in self.images.get(q,[]):
            bbox=image.get('bbox')
            if not bbox or image.get('bbox_unit','pt')!='pt':
                if rois:unknown.append({'reason':'paid_B_image_unknown_geometry','block_id':image.get('id')})
                continue
            fraction=(bbox[2]-bbox[0])*(bbox[3]-bbox[1])/(pg['width_pdf']*pg['height_pdf'])
            for i,roi in enumerate(rois):
                area=overlap_area(roi,bbox)
                if area>0:image_hits.append({'block_id':image.get('id'),'ROI_index':i,'overlap_area_pt2':area,
                                             'image_page_area_fraction':fraction,'full_page_background_not_ignored':fraction>=.95})
        result={'protocol':PROTOCOL['name'],'request_id':request['request_id'],'page':q,'kind':kind,
                'fallback_whole_same_input_request':bool(conflicts or unknown or image_hits),'numeric_conflicts':conflicts,
                'unknown_geometry':unknown,'image_intersections':image_hits,'source_ROIs_pt':rois,
                'reread_policy':'actual_original_single_request_kept_no_new_reread_pack',
                'provenance':self.provenance,'source_input_sha256':self.source_inputs,
                'old_supplemental_target_opened_for_selection':False,'original_raw_opened':False,
                'text_rewritten':False,'new_API_calls':0}
        if output:E.write_json(output,result)
        return result
