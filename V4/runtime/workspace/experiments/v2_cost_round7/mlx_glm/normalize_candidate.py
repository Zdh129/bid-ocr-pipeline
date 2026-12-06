"""Metadata-only standard observation contract; never changes model text."""
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    base=ROOT/'test_run/v2_cost_round7/mlx_glm';out=base/'full_v3';summary=json.loads((out/'summary.json').read_text())
    freeze=json.loads((base/'metadata_adapter_before_complete_run.json').read_text());assert sha(__file__)==freeze['adapter_sha256']
    assert summary['pages']==167
    path=out/'candidate.jsonl';rows=[json.loads(l) for l in path.read_text().splitlines()];assert len(rows)==len({r['page_id'] for r in rows})==167
    cp=out/'candidate_observation_contract_v1.jsonl'
    content_checks=[]
    with cp.open('x',encoding='utf8') as f:
        for row in rows:
            old_content={k:row.get(k) for k in ('text','sections','seal','tables','status','provider_finish_reason','length_limited')}
            original_text=row['text'];rawpath=out/'raw'/f'{row["page_id"]}.json';raw=json.loads(rawpath.read_text());s=raw['source']
            row['capabilities']={'page_text':'supported','structure':'unsupported','tables':'unsupported','seals':'unsupported','fields':'unsupported',
                                 'source_provenance':'supported','word_geometry':'unsupported','line_geometry':'unsupported','calibrated_confidence':'unsupported'}
            row['source_identity']={k:s[k] for k in ['cohort','page_id','file_id','source_path','source_sha256','image_path','image_sha256','page_number','original_page_number','raster_dpi']}
            row['source_frame']={'width':raw['original_size_px'][0],'height':raw['original_size_px'][1],'unit':'px','rotation':'original PNG unchanged',
                                 'coordinate_basis_dpi':s['raster_dpi'],'intrinsic_DPI':'not used to invent geometry'}
            row['raw_page_text_contract']='Generated text is preserved verbatim including any markup; no word/cell/seal semantics inferred.'
            row['metadata_adapter_ref']={'path':str(Path(__file__).resolve()),'sha256':sha(__file__)}
            assert row['text']==original_text==raw['text']
            assert old_content=={k:row.get(k) for k in old_content}
            content_checks.append({'page_id':row['page_id'],'text_sections_seal_tables_status_finish_length_exact_original':True,
                                   'content_sha256':hashlib.sha256(json.dumps(old_content,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()})
            f.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
    report={'status':'passed','pages':167,'text_and_sections_unchanged':True,'source_candidate_sha256':sha(path),'adapter_candidate_ref':{'path':str(cp),'sha256':sha(cp)},
            'capability_declarations':'unsupported structure/tables/seals/fields/geometry/confidence; source identity and raw text supported',
            'full_formal_handoff_provided':False,'new_API_calls':0,'human_gold_pages':0,'per_page_content_checks':content_checks,
            'actual_raw_responses_and_original_native_pixel_budget_preserved':True,'metadata_change':'bool capabilities to explicit supported/unsupported enums; adds source identity/frame declarations only'}
    (out/'observation_contract_check.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':main()
