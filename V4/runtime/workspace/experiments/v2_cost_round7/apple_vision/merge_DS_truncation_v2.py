"""Frozen page-view selection; parent and rejected crops remain alternatives."""
import argparse,copy,json
from collections import Counter
from pathlib import Path
import merge_DS_truncation as old

def run(purpose,output):
    out=Path(output).resolve();base=old.OUT/('merged_'+old.PURPOSES[purpose]+'_full_v1')
    plan=old.read(old.OUT/f'plan_{purpose}.json');parent=old.rows(plan['parent_candidate_ref']['path'])
    assert old.sha(plan['parent_candidate_ref']['path'])==plan['parent_candidate_ref']['sha256']
    common={r['page_id']:r for r in old.read(old.ROOT/'test_run/v2_cost_round7/source_input_manifest.json')['pages']}
    source=old.rows(base/'candidate.jsonl');assert len(parent)==len(source)==167
    outputs=[];decisions=Counter();switched=[]
    for row,append in zip(parent,source):
        assert row['page_id']==append['page_id'];pid=row['page_id'];new=copy.deepcopy(row)
        new['route']='DS_truncation_pageview_selection_v2_'+purpose
        if append['truncation_fallback'].get('triggered') is False:
            new['truncation_fallback']={'triggered':False,'canonical_view':'parent','parent_text_unchanged':True};outputs.append(new);continue
        original_audit=old.read(base/'merge_audits'/f'{pid}.json')
        views=[old.read(v['raw_view_ref']['path']) for v in original_audit['actual_crop_states']]
        assert len(views)==2
        w=common[pid]['original_manifest_row']['width_px'];h=common[pid]['original_manifest_row']['height_px']
        rects=sorted([v['mapping']['crop_rect_xyxy_original_px'] for v in views],key=lambda r:r[1])
        cover=rects[0]==[0,0,w,h//2+64] and rects[1]==[0,h//2-64,w,h]
        stop=all(v['status']=='success' and v['finish_reason']=='stop' for v in views)
        obs=[o for v in views for o in v['observations']]
        kept,dups,conflicts=old.merge_observations(obs)
        seam=old.intersect(*rects);resolved={d['removed_observation_id'] for d in dups}|{d['retained_observation_id'] for d in dups}
        unboxed=[o['observation_id'] for o in obs if o['text'].strip() and not o.get('boxes_original_px')]
        # A crop region touching the shared band is unresolved unless an exact,
        # spatially supported duplicate explains it. No partial-string splicing.
        boundary=[o['observation_id'] for o in obs if o['text'].strip() and o.get('boxes_original_px') and
                  any(old.area(old.intersect(b,seam))>0 for b in o['boxes_original_px']) and o['observation_id'] not in resolved]
        select=bool(stop and cover and not conflicts and not unboxed and not boundary and any(o['text'].strip() for o in kept))
        reason='crop_views_selected' if select else 'abstain_preserve_parent'
        audit={'page_id':pid,'purpose':purpose,'decision':reason,'all_crop_receipts_success_and_finish_stop':stop,
               'source_window_union_full_page_verified':cover,'source_windows_original_px':rects,
               'unboxed_text_boundary_unknown_ids':unboxed,'unresolved_seam_observation_ids':boundary,
               'crop_only_overlap_conflicts':conflicts,'crop_only_exact_spatial_deduplications':dups,
               'canonical_view':'two_crops' if select else 'parent','parent_alternative':row,
               'all_crop_alternatives':views,'selected_crop_observation_ids':[o['observation_id'] for o in kept] if select else [],
               'all_parent_and_crop_glyphs_retained_in_canonical_or_alternatives':True,
               'complete_source_text_coverage_proven':False,'source_window_coverage_is_not_text_recall':True,
               'all_original_parent_finish_states_retained':True,'no_cross_crop_table_or_partial_string_splicing':True}
        ap=out/'view_selection_audits'/f'{pid}.json';old.write(ap,audit)
        new['source_refs']=append['source_refs']+[{'path':str(ap),'sha256':old.sha(ap)}]
        new['api_request_ids']=append['api_request_ids']
        if select:
            new['text']='\n'.join(o['text'] for o in kept)
            new['sections']=[{'section':'unclassified','text':o['text'],'source_region_id':o['region_id'],'source_view_id':o['source_view_id']} for o in kept]
            new['regions']=kept;new['provider_finish_reason']='stop';switched.append(pid)
        new['truncation_fallback']={k:v for k,v in audit.items() if k not in {'parent_alternative','all_crop_alternatives'}}
        new['truncation_fallback']['audit_ref']={'path':str(ap),'sha256':old.sha(ap)}
        new['warnings']+=['Full parent and crop fees retained; parent remains an alternative, including original length status.',
                         'Canonical crops require both stop, full source-window coverage, and no unknown or unresolved boundary.',
                         'A complete source window is not proof that OCR read every glyph.']
        decisions[reason]+=1;outputs.append(new)
    cp=out/'candidate.jsonl';cp.parent.mkdir(parents=True,exist_ok=True)
    with cp.open('x',encoding='utf8') as f:
        for row in outputs:f.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
    summary=old.read(base/'merge_summary.json')
    summary.update({'status':'frozen_page_view_selection_v2','decisions':dict(decisions),'switched_page_ids':switched,
                    'changed_page_texts':len(switched),'candidate_ref':{'path':str(cp),'sha256':old.sha(cp)},
                    'append_v1_preserved_ref':{'path':str(base/'candidate.jsonl'),'sha256':old.sha(base/'candidate.jsonl')},
                    'canonical_never_appends_parent_and_crops':True,'new_API_calls':0})
    old.write(out/'summary.json',summary);print(json.dumps(summary,ensure_ascii=False))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--purpose',choices=list(old.PURPOSES),required=True);p.add_argument('--output',required=True);a=p.parse_args();run(a.purpose,a.output)
