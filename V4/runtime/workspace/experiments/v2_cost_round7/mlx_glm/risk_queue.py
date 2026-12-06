"""No-mutation, source-only three-local literal anchor and risk queue."""
import hashlib,json,time,unicodedata
from collections import Counter,defaultdict
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'test_run/v2_cost_round7/mlx_glm'
OUT=BASE/'three_local_risk_queue_v1'
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def canon(s):return ''.join(c for c in unicodedata.normalize('NFKC',s) if not c.isspace())
def area(b):return max(0,b[2]-b[0])*max(0,b[3]-b[1])
def iou(a,b):
    n=area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])]);return n/max(area(a)+area(b)-n,1e-12)
def mapping(lines,textkey):
    d=defaultdict(list)
    for i,line in enumerate(lines):d[canon(line[textkey])].append((i,line))
    return d
def main():
    protocol=read(OUT/'protocol_before_queue.json');assert sha(__file__)==protocol['code_sha256']
    for p,s in protocol['input_sha256'].items():assert sha(p)==s
    source=read(ROOT/'test_run/v2_cost_round7/source_input_manifest.json')['pages'];rows=[];allanchors=0;flags=Counter()
    for s in source:
        pid=s['page_id'];gp=BASE/'full_v3/raw'/f'{pid}.json';rp=ROOT/'test_run/v2_cost_round7/rapid_hybrid/raw'/f'{pid}.json';vp=ROOT/'test_run/v2_cost_round7/apple_vision/raw/pages'/f'{pid}.json'
        g=read(gp);r=read(rp);v=read(vp);assert g['source']['image_sha256']==r['image_sha256']==v['source']['raster_sha256_actual']==s['image_sha256']
        glines=[{'text':x} for x in g['text'].splitlines() if canon(x)];gm=mapping(glines,'text');rm=mapping(r['blocks'],'txt');vm=mapping(v['lines'],'text')
        anchors=[]
        for literal,gl in gm.items():
            if not 8<=len(literal)<=120 or len(gl)!=1 or len(rm.get(literal,[]))!=1 or len(vm.get(literal,[]))!=1:continue
            ri,rr=rm[literal][0];vi,vv=vm[literal][0];rb=rr['box'];rbox=[min(p[0] for p in rb),min(p[1] for p in rb),max(p[0] for p in rb),max(p[1] for p in rb)]
            x,y,w,h=vv['bbox_normalized'];W=r['width_px'];H=r['height_px'];vbox=[x*W,(1-y-h)*H,(x+w)*W,(1-y)*H]
            overlap=iou(rbox,vbox)
            if overlap<.6:continue
            anchors.append({'canonical_literal':literal,'GLM_line_index':gl[0][0],'Rapid_line_index':ri,'Vision_line_index':vi,
                            'Rapid_actual_quadrilateral_original_px':rb,'Vision_actual_bbox_original_px':vbox,'local_box_IoU':overlap,
                            'GLM_bbox':None,'geometry_owner':'Actual Rapid/Vision only; GLM has no geometry',
                            'agreement_is_not_correctness_or_full_source_recall':True})
        repeated=[{'canonical_literal':t,'count':len(ls)} for t,ls in gm.items() if len(t)>=8 and len(ls)>=3]
        risk=[]
        if g['length_limited']:risk.append('actual_GLM_finish_length')
        if repeated:risk.append('repeated_literal_lines_ge3_inspection_only')
        if not anchors:risk.append('no_unique_triple_literal_line_anchor')
        for flag in risk:flags[flag]+=1
        allanchors+=len(anchors)
        rows.append({'cohort':s['cohort'],'page_id':pid,'original_page_number':s['original_page_number'],'source_image_sha256':s['image_sha256'],
                     'actual_GLM_status':g['status'],'actual_GLM_finish_reason':g['finish_reason'],'whole_page_equal_after_NFKC_whitespace_only':canon(g['text'])==canon('\n'.join(x['txt'] for x in r['blocks']))==canon(v['page_text']),
                     'unique_three_local_line_anchors':anchors,'repeated_GLM_lines':repeated,'risk_flags':risk,
                     'unchanged_complete_GLM_output_ref':{'path':str(gp),'sha256':sha(gp)},
                     'source_refs':[{'path':str(p),'sha256':sha(p)} for p in (rp,vp)],'canonical_output_changed':False,'new_API_calls':0})
    assert len(rows)==167
    cp=OUT/'queue.jsonl'
    with cp.open('x',encoding='utf8') as f:
        for r in rows:f.write(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n')
    summary={'status':'source_only_no_mutation_queue_complete','pages':167,'unique_three_local_line_anchors':allanchors,'risk_flag_pages':dict(flags),
             'whole_page_triple_literal_equal_pages':sum(r['whole_page_equal_after_NFKC_whitespace_only'] for r in rows),'queue_ref':{'path':str(cp),'sha256':sha(cp)},
             'all_GLM_glyphs_and_failure_states_retained':True,'new_API_calls':0,'no_new_inference':True,'no_paid_provider_inputs':True,
             'not_a_route_or_full_quality_pass':True,'human_gold_pages':0}
    (OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2));print(json.dumps(summary,ensure_ascii=False))
if __name__=='__main__':main()
