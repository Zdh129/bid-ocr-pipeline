from __future__ import annotations
import copy,hashlib,json,math,threading,unicodedata
from pathlib import Path
ROOT=Path.cwd().resolve()
OUT=ROOT/'test_run/v2_cost_round6/export_adapter'
POLICY='derived_P2_consumer_view_not_original_API'
_LOCK=threading.RLock()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def ref(path):return {'path':str(Path(path).resolve()),'sha256':sha(path)}

def checked_ref(value):
    if not isinstance(value,dict) or set(value)!={'path','sha256'} or sha(value['path'])!=value['sha256']:
        raise ValueError('Shared P2 source reference SHA mismatch')
    return Path(value['path']).resolve()

def transformed(value,sx,sy):
    if isinstance(value,dict):
        result={k:transformed(v,sx,sy) for k,v in value.items()}
        if all(k in value for k in ('left','top','width','height')):
            for key,scale in [('left',sx),('top',sy),('width',sx),('height',sy)]:result[key]=round(value[key]*scale)
        elif 'x' in value and 'y' in value:
            result.update(x=round(value['x']*sx),y=round(value['y']*sy))
        return result
    if isinstance(value,list):return [transformed(v,sx,sy) for v in value]
    return copy.deepcopy(value)

def validate_page(original_folder,p2_folder,q):
    """Verify declaration, real source SHA, geometry and every derived word."""
    original_folder,p2_folder=Path(original_folder).resolve(),Path(p2_folder).resolve()
    original=read(original_folder/'call_summary.json');p2=read(p2_folder/'call_summary.json')
    if original.get('observation_policy')!=POLICY or type(original.get('independent_observation_count')) is not int or original.get('independent_observation_count')!=1:
        raise ValueError('Derived original view must declare exactly one real observation')
    if original.get('original_A_API_requests')!=0 or original.get('original_coverage_API_requests')!=0:
        raise ValueError('Derived consumer view must not declare original API requests')
    page=next(p for p in original['pages'] if int(p['page'])==q)
    source=next(p for p in p2['pages'] if int(p['page'])==q)
    declaration=page.get('shared_observation') or {}
    if type(declaration.get('independent_observation_count')) is not int or declaration.get('independent_observation_count')!=1 or declaration.get('source_view')!='p2_scheme_a' or declaration.get('provider')!='Baidu_accurate_P2':
        raise ValueError('Invalid shared P2 observation declaration')
    if declaration.get('original_image_ref_role')!='source_geometry_only_not_OCR_input':
        raise ValueError('Original source image must not be represented as an OCR input')
    mapping=declaration.get('P2_canonical_to_original_canonical') or {}
    sx,sy=mapping.get('scale_x'),mapping.get('scale_y')
    if any(type(v) not in (int,float) or not math.isfinite(v) or v<=0 for v in (sx,sy)) or mapping.get('via')!='common_PDF_pt' or mapping.get('translation_x')!=0 or mapping.get('translation_y')!=0:
        raise ValueError('Unsupported common-PDF coordinate transform')
    expected=(source['width_pdf']/source['width_px']*page['width_px']/page['width_pdf'],
              source['height_pdf']/source['height_px']*page['height_px']/page['height_pdf'])
    if not math.isclose(sx,expected[0],rel_tol=1e-12) or not math.isclose(sy,expected[1],rel_tol=1e-12):
        raise ValueError('Declared transform differs from the two real PDF coordinate frames')
    source_main=checked_ref(declaration['actual_P2_raw_file'])
    expected_main=p2_folder/'raw'/f'p{q:02d}_main_{source["route"]["api"]}.json'
    if source_main!=expected_main.resolve() or source['route']['api']!='accurate':raise ValueError('Shared source is not the actual P2 main file')
    actual=read(source_main)
    derived_main=original_folder/'raw'/f'p{q:02d}_main_{page["route"]["api"]}.json'
    derived=read(derived_main)
    if derived.get('_observation_policy')!=POLICY or derived.get('_shared_P2_observation')!=declaration:
        raise ValueError('Derived raw payload lacks matching P2 lineage')
    if not isinstance(actual.get('words_result'),list) or derived.get('words_result')!=transformed(actual['words_result'],sx,sy):
        raise ValueError('Derived text, characters, geometry or probabilities differ from the real P2 source')
    retry=declaration.get('actual_P2_retry_mapped_file')
    source_retry=p2_folder/'raw'/f'p{q:02d}_retry_mapped.json'
    derived_retry=original_folder/'raw'/f'p{q:02d}_retry_mapped.json'
    if retry is None:
        if source_retry.exists() or derived_retry.exists() or declaration.get('actual_coverage_identity') is not None:
            raise ValueError('A coverage payload exists without a declared actual source')
    else:
        if checked_ref(retry)!=source_retry.resolve() or read(derived_retry)!=transformed(read(source_retry),sx,sy):
            raise ValueError('Derived coverage differs from the actual P2 mapped coverage')
        if not declaration.get('actual_coverage_identity'):raise ValueError('Coverage source request identity missing')
    return {'execution_page':q,'policy':POLICY,'independent_whole_page_observations':1,
            'derived_original_summary':ref(original_folder/'call_summary.json'),
            'derived_original_main':ref(derived_main),'derived_original_retry':ref(derived_retry) if retry else None,
            'original_image_ref_role':'source_geometry_only_not_OCR_input','original_source_geometry_image':ref(page['image_ref']),
            'actual_P2_summary':ref(p2_folder/'call_summary.json'),'actual_P2_image':ref(source['image_ref']),
            'shared_observation':copy.deepcopy(declaration)}
def norm(text):return ''.join(c for c in unicodedata.normalize('NFKC',text or '') if not c.isspace())
