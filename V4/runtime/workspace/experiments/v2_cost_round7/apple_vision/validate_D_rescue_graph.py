"""Independent relocated rescue graph and exact333 dependency closure audit."""
from collections import Counter
from datetime import datetime,timezone
import hashlib,json,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
RUN=ROOT/'test_run/v2_cost_round7/rapid_hybrid/runtime_rescue_v1'
OUT=ROOT/'test_run/v2_cost_round7/apple_vision/portable_D_rescue_validation'
B=OUT/'换目录 stdlib 独立副本'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text())
def main():
    suite=read(B/'suite_index.json');graph_path=B/suite['evidence_graph']['path'];assert sha(graph_path)==suite['evidence_graph']['sha256']
    g=read(graph_path);ids={n['id']:n for n in g['nodes']};assert len(ids)==len(g['nodes'])==12292
    assert len(g['edges'])==12622
    for e in g['edges']:assert e['from'] in ids and e['to'] in ids
    expected={r['page_id']:r for r in (json.loads(l) for l in (RUN/'working_full_records.jsonl').read_text().splitlines())}
    kinds=Counter(n['kind'] for n in g['nodes']);relations=Counter(e['relation'] for e in g['edges'])
    assert kinds['source_page']==167 and kinds['source_file']==48 and kinds['actual_paid_API_request']==333
    refs={}
    def verify_refs(v):
        if isinstance(v,dict):
            if isinstance(v.get('path'),str) and isinstance(v.get('sha256'),str):
                p=(B/v['path']).resolve() if not Path(v['path']).is_absolute() else Path(v['path']).resolve()
                assert p.is_relative_to(B.resolve())
                if str(p) not in refs:refs[str(p)]=sha(p)
                assert refs[str(p)]==v['sha256']
            for x in v.values():verify_refs(x)
        elif isinstance(v,list):
            for x in v:verify_refs(x)
    verify_refs(g)
    base_manifest=read(ROOT/'test_run/v2_cost_round7/rapid_hybrid/runtime_v1/actual_physical_request_manifest.json')
    actual=read(RUN/'actual_physical_request_manifest.json');assert {r['physical_key'] for r in actual['requests']}=={r['physical_key'] for r in base_manifest['requests']}
    portable=read(B/'physical_request_manifest.json');portable_bykey={r['physical_key']:r for r in portable['requests']}
    api={n['id'].removeprefix('api:'):n for n in g['nodes'] if n['kind']=='actual_paid_API_request'}
    assert set(api)==set(portable_bykey)=={r['physical_key'] for r in actual['requests']}
    assert sum(n['fee_fen'] for n in api.values())==1985 and g['cold_API_CNY']==19.85
    for key,node in api.items():
        req=portable_bykey[key];assert node['fee_fen']==req['fee_fen'] and node['input_ref']==req['input_ref'] and node['receipt_ref']==req['receipt_ref']
    for pid,r in expected.items():
        page=ids['page:'+pid];assert page['source_sha256']==r['source_sha256']
        assert page['original_page']==r['source_page']['source_page_number']
        assert page['final_text_sha256']==hashlib.sha256(r['final_text'].encode()).hexdigest() and page['seal_text']==r['seal_text']
        incoming=[e for e in g['edges'] if e['to']=='page:'+pid and e['relation']=='has_original_page'];assert len(incoming)==1
        assert ids[incoming[0]['from']]['source_sha256']==r['source_sha256']
        for i,section in enumerate(r['sections']):
            n=ids[f'page:{pid}:section:{i}'];assert n['text']==section['text'] and n['section']==section['section']
    for n in g['nodes']:
        if n['kind']!='aligned_source_cell':continue
        m=re.fullmatch(r'page:(F\d+_P\d+):table:(\d+):r(-?\d+):c(-?\d+)',n['id'])
        if not m:
            m=re.fullmatch(r'page:(F\d+_P\d+):table:(\d+):r(-?\d+)c(-?\d+)',n['id'])
        assert m,n['id']
        pid,ti,row,col=m.groups();table=expected[pid]['tables'][int(ti)]['table'];matches=[c for c in table['cells'] if c['row']==int(row) and c['col']==int(col)]
        assert len(matches)==1 and matches[0]['text']==n['text'] and matches[0].get('bbox')==n.get('bbox')
    result={'status':'passed','checked_utc':datetime.now(timezone.utc).isoformat(),'node_count':len(ids),'edge_count':len(g['edges']),
            'node_kinds':dict(kinds),'edge_relations':dict(relations),'all_edges_resolve_existing_unique_nodes':True,
            'all_graph_typed_file_references_relative_confined_SHA_verified':True,'unique_graph_reference_files_checked':len(refs),
            'source_pages_original_numbers_SHA_text_seals_sections_cells_exact_working':True,
            'physical_keys_exact_base_D':333,'cold_modeled_API_CNY':19.85,'new_paid_key_count':0,'new_API_calls':0,
            'graph_ref':{'path':str(graph_path),'sha256':sha(graph_path)},'human_gold_pages':0,
            'scope_limit':'Graph identity/reference/content parity, not proof of true OCR accuracy or calibrated confidence.'}
    with (OUT/'graph_and_333_closure_independent.json').open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2)
    print({k:result[k] for k in ['status','node_count','edge_count','unique_graph_reference_files_checked','physical_keys_exact_base_D','cold_modeled_API_CNY']})
if __name__=='__main__':main()
