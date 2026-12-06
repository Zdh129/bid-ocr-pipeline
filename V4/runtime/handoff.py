"""Portable new-material handoff. Unknown geometry/lineage is never fabricated."""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path
import shutil


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')


def build(run, config, predictions):
    run=Path(run).resolve();out=run/'handoff';out.mkdir()
    pages=read(config['manifest']);contract=read(config['contract']);sgs={r['tag']:r for r in contract['segments']}
    def ref(p):
        p=Path(p).resolve()
        if not p.is_relative_to(run):raise ValueError('Source evidence outside retained run: '+str(p))
        return {'path':p.relative_to(out,walk_up=True).as_posix(),'sha256':sha(p)}
    # Path.relative_to(walk_up=True) is available in required Python3.12.
    entries=[]
    for source in pages:
        pid=source['page_id'];q=source['page_number'];value=predictions[pid];sg=sgs[source['file_id']]
        doc=read(sg['orig_b_doc']);B=[b for b in doc['blocks'] if b['page']==q]
        post=run/'work'/'recognition'/source['file_id']/'postprocess_document.json'
        structured=read(post) if post.exists() else doc
        rec={'schema_version':'new-material-recognition:1.0','page_id':pid,'generation_ready':False,
            'needs_review':True,'human_review_status':'unreviewed','quality_admitted':False,
            'source_file':{'file_id':source['file_id'],'original':ref(source['source_path'])},
            'source_manifest_entry':copy.deepcopy(source),
            'source_page':{'original_page_number':source.get('original_page_number',q),'execution_page_number':q,
                'page_number_basis':source.get('page_number_basis','unknown'),
                'rendered_PDF':ref(source['pdf_path']) if source.get('pdf_path') else None,
                'canonical_image':ref(source['raster_path']),'width_px':source['width_px'],'height_px':source['height_px']},
            'recognition':{'text':value['text'],'sections':value['sections'],'seal':value.get('seal'),
                'final_section_bboxes':None,'final_confidence':None,'original_rule_output':value},
            'structured_provider_observations':{'B_normalized_document':ref(sg['orig_b_doc']),
                'blocks':B,'postprocess_document':ref(post) if post.exists() else None,
                'tables':[b for b in structured['blocks'] if b['page']==q and b['type']=='table'],
                'images':[b for b in B if b['type']=='image'],'seals':[b for b in B if b['type']=='seal'],
                'coordinate_frame':'provider declared page units, retain raw frame metadata; not final fused text coordinates',
                'page_metadata':[p for p in doc['pages'] if p['page_number']==q],
                'final_table_cell_text_lineage':'unknown_not_claimed_by_adapter'},
            'field_associations':{'status':'not_extracted','items':None},
            'final_bid_page_number':None,
            'limitations':['New-material adapter has not passed the167-page quality benchmark.',
                'Provider/source geometry does not verify glyph accuracy or table completeness.',
                'Retained provider scores are uncalibrated; final text word boxes/confidence unknown.']}
        path=out/'pages'/(pid+'.json');write(path,rec);entries.append({'page_id':pid,'path':'pages/'+pid+'.json','sha256':sha(path)})
    shutil.copyfile(Path(__file__),out/'reader.py')
    index={'schema_version':'new-material-recognition-index:1.0','release_version':'V4','page_count':len(entries),'pages':entries,
        'run_evidence_root':'..','generation_ready':False,'quality_admitted':False,
        'reader':{'path':'reader.py','sha256':sha(out/'reader.py')},
        'API_cost_report':ref(run/'cost_report.json'),'route_report':ref(run/'run_report.json')}
    write(out/'index.json',index)
    assert len(list(iter_pages(out/'index.json',verify_assets=True)))==len(entries)
    return out/'index.json'


def iter_pages(index_path,verify_assets=True):
    index_path=Path(index_path).resolve();root=index_path.parent;index=read(index_path)
    if index['schema_version']!='new-material-recognition-index:1.0' or index['generation_ready'] is not False or index['quality_admitted'] is not False:
        raise ValueError('Unsupported or silently promoted research contract')
    allowed=(root/index['run_evidence_root']).resolve()
    def verify(ref):
        path=(root/ref['path']).resolve()
        if not path.is_relative_to(allowed) or sha(path)!=ref['sha256']:raise ValueError('Source evidence escaped or changed')
        return path
    verify(index['reader']);verify(index['API_cost_report']);verify(index['route_report'])
    seen=set()
    for row in index['pages']:
        page_path=verify(row)
        if not page_path.is_relative_to(root):raise ValueError('Page escaped handoff')
        page=read(page_path)
        if page['page_id']!=row['page_id'] or row['page_id'] in seen:raise ValueError('Duplicate/mismatched page')
        if page['generation_ready'] is not False or page['quality_admitted'] is not False or page['final_bid_page_number'] is not None:
            raise ValueError('Unreviewed evidence cannot be promoted')
        if page['recognition']['final_confidence'] is not None or page['recognition']['final_section_bboxes'] is not None:
            raise ValueError('Unknown final frame/confidence cannot be synthesized')
        if verify_assets:
            for item in [page['source_file']['original'],page['source_page']['canonical_image'],page['source_page']['rendered_PDF'],
                         page['structured_provider_observations']['B_normalized_document'],page['structured_provider_observations']['postprocess_document']]:
                if item is not None:verify(item)
        seen.add(row['page_id'])
        yield copy.deepcopy(page)
    if len(seen)!=index['page_count']:raise ValueError('Incomplete pages')
