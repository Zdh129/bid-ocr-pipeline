from __future__ import annotations
import builtins,copy,io,math
from pathlib import Path
from contextlib import contextmanager
from ocr_suite.core import engine as E,u_gate as G

PROTOCOL={
    'name':'single_P2_observation_shared_consumer_view:1.0',
    'actual_text_observations':'Retain genuine P2 main and P2 coverage; B,selected U,bounded R,vertical retain their genuine single-request observations',
    'removed':'All original-main and original-coverage requests',
    'derived_view':'P2 main/retry word and character coordinates transformed through common PDF points into original canonical geometry; actual P2 probabilities preserved',
    'original_image_role':'Unmodified source raster and local seal/line geometry only; never represented as an OCR input',
    'independent_P2_observation_count':1,
    'consistency_check':'Remove duplicate P2 text alternatives; original frozen checker sequentially tries candidates and never gains a second independent vote',
    'routing_reads_reference':False,'original_A_raw_and_coverage_runtime_reads':'forbidden',
    'source_rules_modified':False,'new_API_calls':0,'quality_status':'not_yet_validated',
}


@contextmanager
def deny_original_raw(prefixes):
    old_builtin,old_io=builtins.open,io.open
    denied=[]
    roots=[Path(p).resolve() for p in prefixes]
    def checked(path,mode='r'):
        if isinstance(path,(str,bytes,Path)) and not any(c in str(mode) for c in 'wax+'):
            file=Path(path).resolve()
            if any(file.is_relative_to(root) for root in roots):
                denied.append(str(file));raise RuntimeError('Original A raw/retry read forbidden: '+str(file))
    def op(file,mode='r',*a,**k):checked(file,mode);return old_builtin(file,mode,*a,**k)
    def ip(file,mode='r',*a,**k):checked(file,mode);return old_io(file,mode,*a,**k)
    builtins.open,io.open=op,ip
    try:yield denied
    finally:builtins.open,io.open=old_builtin,old_io


def transform(value,sx,sy):
    if isinstance(value,dict):
        out={k:transform(v,sx,sy) for k,v in value.items()}
        if all(k in value for k in ('left','top','width','height')):
            out.update(left=round(value['left']*sx),top=round(value['top']*sy),width=round(value['width']*sx),height=round(value['height']*sy))
        elif 'x' in value and 'y' in value:out.update(x=round(value['x']*sx),y=round(value['y']*sy))
        return out
    if isinstance(value,list):return [transform(v,sx,sy) for v in value]
    return copy.deepcopy(value)


def shared_original_view(sg,observations,work):
    original_summary=E.read_json(Path(sg['orig_scheme_a'])/'call_summary.json')
    p2_summary=E.read_json(Path(sg['p2_scheme_a'])/'call_summary.json');p2_pages={int(p['page']):p for p in p2_summary['pages']}
    folder=work/'derived_original_consumer';(folder/'raw').mkdir(parents=True,exist_ok=True)
    # Renders are genuine original source images, used only for geometry.
    (folder/'renders').symlink_to((Path(sg['orig_scheme_a'])/'renders').resolve(),target_is_directory=True)
    pages=[];audit=[]
    for old_pg in original_summary['pages']:
        page=int(old_pg['page']);source_pg=p2_pages[page];obs=observations[page]
        sx=source_pg['width_pdf']/source_pg['width_px']*old_pg['width_px']/old_pg['width_pdf']
        sy=source_pg['height_pdf']/source_pg['height_px']*old_pg['height_px']/old_pg['height_pdf']
        if not all(math.isfinite(v) and v>0 for v in (sx,sy)):raise ValueError('Unsupported common PDF coordinate transform')
        record={'provider':'Baidu_accurate_P2','source_view':'p2_scheme_a','actual_main_request_id':obs['main_request']['request_id'],
                'actual_main_request_key_sha256':G.identity(obs['main_request'])[0],
                'actual_P2_raw_file':{'path':str(obs['main_file']),'sha256':E.sha(obs['main_file'])},
                'actual_P2_retry_mapped_file':{'path':str(obs['retry_file']),'sha256':E.sha(obs['retry_file'])} if obs['retry_file'] else None,
                'actual_coverage_identity':obs['coverage_identity'],
                'P2_canonical_to_original_canonical':{'scale_x':sx,'scale_y':sy,'translation_x':0,'translation_y':0,'via':'common_PDF_pt','rounding':'nearest integer canonical pixel, same original mapped_response convention'},
                'independent_observation_count':1,'original_image_ref_role':'source_geometry_only_not_OCR_input'}
        main=E.read_json(obs['main_file']);derived={**copy.deepcopy(main),'words_result':transform(main.get('words_result') or [],sx,sy),
                 '_shared_P2_observation':record,'_observation_policy':'derived_P2_consumer_view_not_original_API'}
        E.write_json(folder/'raw'/f'p{page:02d}_main_accurate.json',derived)
        if obs['retry_file']:
            E.write_json(folder/'raw'/f'p{page:02d}_retry_mapped.json',transform(E.read_json(obs['retry_file']),sx,sy))
        # Preserve only source/local geometry metadata from the original view.
        keys=('page','image_ref','width_px','height_px','width_pdf','height_pdf')
        pg={k:copy.deepcopy(old_pg[k]) for k in keys}
        pg.update(route={**copy.deepcopy(old_pg['route']),'api':'accurate','provider':'Baidu_accurate_P2_shared_consumer_view'},
                  main_ok=True,n_words_main=len(derived['words_result']),coverage={'status':'derived_P2_support_not_original_coverage_API','P2_source_coverage':copy.deepcopy(source_pg['coverage'])},
                  shared_observation=record)
        pages.append(pg);audit.append({'page':page,**record})
    E.write_json(folder/'call_summary.json',{'pages':pages,'observation_policy':'derived_P2_consumer_view_not_original_API',
                 'independent_observation_count':1,'original_A_API_requests':0,'original_coverage_API_requests':0,'protocol':PROTOCOL})
    E.write_json(work/'shared_view_audit.json',audit)
    return {**sg,'orig_scheme_a':str(folder)}


@contextmanager
def one_P2_alternative():
    import consistency_check as C
    original=C.check_pred;calls=[]
    def check(pred,alts_of=None,reread=None):
        def unique(page):
            values=alts_of(page) if alts_of else []
            # The third adapter alternative is the same physical P2 observation
            # in another coordinate view. Keep it out of the evidence list.
            kept=list(values[:2]);calls.append({'page':page,'input_alternatives':len(values),'kept_alternatives':len(kept),'shared_P2_not_second_independent_vote':True})
            return kept
        return original(pred,unique,reread)
    C.check_pred=check
    try:yield calls
    finally:C.check_pred=original

