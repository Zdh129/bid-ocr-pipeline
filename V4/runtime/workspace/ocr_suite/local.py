"""Optional local OCR observations and review. Main recognition is never rewritten.

Model/runtime paths are explicit configuration inputs. Cloud geometry is a
separately declared dependency, and recognizer scores remain uncalibrated.
"""
from __future__ import annotations
from collections import Counter
from contextlib import contextmanager
from functools import lru_cache
import hashlib, importlib.metadata, json, socket, sys, time, unicodedata
from pathlib import Path

VARIANTS = {
    "default_cpu": {"Global.log_level": "error", "EngineConfig.onnxruntime.intra_op_num_threads": 4, "EngineConfig.onnxruntime.inter_op_num_threads": 1},
    "higher_resolution_cpu": {"Global.log_level": "error", "EngineConfig.onnxruntime.intra_op_num_threads": 4, "EngineConfig.onnxruntime.inter_op_num_threads": 1, "Global.max_side_len": 4096, "Det.limit_side_len": 1280},
}

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

@contextmanager
def offline_local():
    saved = socket.socket.connect, socket.create_connection
    def denied(*a, **k):
        raise RuntimeError("Local OCR does not permit network connections")
    socket.socket.connect = denied
    socket.create_connection = denied
    try:
        yield
    finally:
        socket.socket.connect, socket.create_connection = saved

@lru_cache(maxsize=2)
def _engine(variant, runtime_json):
    if variant not in VARIANTS:
        raise ValueError("Unknown frozen local OCR configuration")
    runtime = json.loads(runtime_json)
    dependency_path = str(Path(runtime["dependency_path"]).resolve())
    protocol_path = Path(runtime["model_protocol"]).resolve()
    if runtime.get("model_protocol_sha256") and sha(protocol_path) != runtime["model_protocol_sha256"]:
        raise ValueError("Local model protocol changed")
    protocol = load(protocol_path)
    for path, digest in protocol["models_sha256"].items():
        if sha(path) != digest:
            raise ValueError("Local model bytes changed")
    if dependency_path not in sys.path:
        sys.path.insert(0, dependency_path)
    import onnxruntime
    onnxruntime.disable_telemetry_events()
    from rapidocr import RapidOCR
    if importlib.metadata.version("rapidocr") != protocol["package_version"]:
        raise ValueError("Local recognizer package version differs from frozen protocol")
    return RapidOCR(params=VARIANTS[variant])

def recognize_local(image_path, variant="default_cpu", *, expected_sha256=None, runtime):
    if expected_sha256 and sha(image_path) != expected_sha256:
        raise ValueError("Input image changed")
    import cv2
    start = time.perf_counter()
    image = cv2.imread(str(image_path))
    if image is None:
        raise ValueError("Unreadable local input raster")
    with offline_local():
        result = _engine(variant, json.dumps(runtime, sort_keys=True))(image)
    return {"image_sha256": sha(image_path), "width_px": image.shape[1], "height_px": image.shape[0],
            "coordinate_space": "input raster pixels", "blocks": result.to_json() or [],
            "wall_seconds_including_first_model_load": time.perf_counter()-start,
            "network_API_calls": 0, "model_variant": variant, "line_scores_calibrated": False,
            "final_fused_confidence": None}

def norm(s):return ''.join(c for c in unicodedata.normalize('NFKC',s) if not c.isspace())

def rectangle(poly):
 return [min(x[0] for x in poly),min(x[1] for x in poly),max(x[0] for x in poly),max(x[1] for x in poly)]

def center(b):return ((b[0]+b[2])/2,(b[1]+b[3])/2)

def inside(point,box):return box[0]<=point[0]<=box[2] and box[1]<=point[1]<=box[3]

def structured_from_B(blocks,doc,page_number,width_px,height_px):
 """Separate hybrid: original B table geometry + ONLY local recognized text.

 Every nonseal local block is owned once. Ambiguous/missing cell ownership stays
 as outside text; no B cell text is borrowed to fill local recognition holes.
 """
 page=next(p for p in doc['pages'] if p['page_number']==page_number)
 sx,sy=width_px/page['width'],height_px/page['height']
 def px(bb):return [bb[0]*sx,bb[1]*sy,bb[2]*sx,bb[3]*sy]
 tables=[b for b in doc['blocks'] if b['page']==page_number and b['type']=='table' and b.get('table')]
 seals=[px(b['bbox']) for b in doc['blocks'] if b['page']==page_number and b['type']=='seal' and b.get('bbox')]
 cells=[(table,cell,px(cell['bbox'])) for table in tables for cell in table['table']['cells'] if cell.get('bbox')]
 assigned,body,excluded={},[],[]
 for i,b in enumerate(blocks):
  point=center(rectangle(b['box']))
  if any(inside(point,seal) for seal in seals):excluded.append(i);continue
  word_box=rectangle(b['box'])
  matches=[(table,cell) for table,cell,box in cells if inside(point,box)
           and box[0]-2<=word_box[0] and box[1]-2<=word_box[1]
           and word_box[2]<=box[2]+2 and word_box[3]<=box[3]+2]
  if len(matches)==1:
   table,cell=matches[0];assigned.setdefault((table['id'],cell['row'],cell['col']),[]).append((i,b))
  else:body.append((i,b))
 sections=[]; ownership=[]
 for table in tables:
  rendered=[]
  for cell in sorted(table['table']['cells'],key=lambda c:(c['row'],c['col'])):
   members=assigned.get((table['id'],cell['row'],cell['col']),[])
   members.sort(key=lambda ib:(center(rectangle(ib[1]['box']))[1],center(rectangle(ib[1]['box']))[0]))
   text=''.join(b['txt'] for _,b in members)
   if members:
    rendered.append((cell['row'],cell['col'],text));ownership.extend({'local_block_index':i,'source_B_table_id':table['id'],'row':cell['row'],'col':cell['col']} for i,_ in members)
  if rendered:
   text='\n'.join(t for _,_,t in rendered)
   sections.append((table['bbox'][1]*sy,table['bbox'][0]*sx,{'section':'table','text':text,'source_B_table_id':table['id']}))
 for i,b in body:
  bb=rectangle(b['box']);sections.append((bb[1],bb[0],{'section':'body','text':b['txt']}));ownership.append({'local_block_index':i,'source_B_table_id':None})
 sections.sort(key=lambda x:(x[0],x[1]));output=[s for _,_,s in sections]
 kept=[b for i,b in enumerate(blocks) if i not in set(excluded)]
 assert sorted(o['local_block_index'] for o in ownership)==[i for i in range(len(blocks)) if i not in set(excluded)]
 assert Counter(norm(''.join(b['txt'] for b in kept)))==Counter(norm(''.join(s['text'] for s in output)))
 return {'sections':output,'seal':'','text':'\n'.join(s['text'] for s in output)}, {'ownership':ownership,'excluded_seal_block_indices':excluded,'source_cloud_layout_dependency':True,'local_characters_conserved':True,'B_text_borrowed':False}

def disagreement_queue(local,baidu_raw,*,audit_rate=.1):
 if not 0<=audit_rate<=1:raise ValueError('Invalid audit rate')
 words=[]
 for i,w in enumerate(baidu_raw.get('words_result',[])):
  l=w.get('location')
  if l:words.append((i,w,[l['left'],l['top'],l['left']+l['width'],l['top']+l['height']]))
 queue=[];agreement=0
 for i,b in enumerate(local['blocks']):
  bb=rectangle(b['box']);near=[(j,w,box) for j,w,box in words if inside(center(box),bb)]
  near.sort(key=lambda x:(center(x[2])[1],center(x[2])[0]));observed=norm(''.join(w['words'] for _,w,_ in near))
  equal=norm(b['txt'])==observed and bool(observed)
  agreement+=int(equal)
  identity={'image_sha256':local['image_sha256'],'local_box':b['box'],'local_text':b['txt']}
  digest=hashlib.sha256(json.dumps(identity,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
  random_audit=int(digest[:16],16)/16**16<audit_rate
  if not equal or random_audit:
   queue.append({'local_block_index':i,'bbox_px':bb,'local_text':b['txt'],'local_line_score':b['score'],
     'baidu_word_indices':[j for j,_,_ in near],'baidu_text':''.join(w['words'] for _,w,_ in near),
     'reason':'fixed_random_audit_of_agreement' if equal else 'model_or_segmentation_disagreement',
     'review_required':True,'automatic_correction':None,'audit_key_sha256':digest})
 return {'candidate_lines':len(local['blocks']),'exact_group_agreements':agreement,'review_regions':queue,
   'audit_rate':audit_rate,'new_API_calls':0,'truth_claim':'No agreement is treated as human truth; segmentation disagreements may be false alarms.'}

def export_evidence(local,*,source_id,page_number,image_path,source_file_sha256=None,original_page_number=None,B_doc=None,B_doc_sha256=None):
 if B_doc is not None and not B_doc_sha256:raise ValueError('Cloud geometry needs explicit provenance hash')
 image_sha=local['image_sha256'];width,height=local['width_px'],local['height_px'];source_page=original_page_number if original_page_number is not None else page_number
 result={'schema_version':'experimental_local_evidence_v1','source_id':source_id,'source_file_sha256':source_file_sha256,
  'page_number':source_page,'parsed_document_page_number':page_number,'source_raster':{'image_ref':str(image_path),'sha256':image_sha,'width_px':width,'height_px':height},
  'coordinate_space':'input raster pixels','model_variant':local['model_variant'],
  'intended_role':'index_and_disagreement_review','automatic_business_fact_replacement':False,
  'text_blocks':[],'tables':[],'final_confidence':None,'confidence_calibrated':False,
  'new_cloud_API_calls':0,'cloud_layout_dependency':B_doc is not None}
 for index,block in enumerate(local['blocks']):
  identifier=hashlib.sha256(f'{image_sha}:{local["model_variant"]}:{index}'.encode()).hexdigest()[:24]
  result['text_blocks'].append({'id':identifier,'local_block_index':index,'text':block['txt'],
   'bbox_px':rectangle(block['box']),'polygon_px':block['box'],'recognizer_line_score':block['score'],
   'score_meaning':'uncalibrated recognizer score, not probability of business correctness',
   'evidence_ref':{'source_id':source_id,'page_number':source_page,'image_sha256':image_sha}})
 if B_doc is not None:
  rendered,audit=structured_from_B(local['blocks'],B_doc,page_number,width,height)
  result['hybrid_rendered_view']=rendered;result['hybrid_ownership_audit']=audit
  result['cloud_layout_provenance']={'provider':'existing_Baidu_document_parser_standard_B',
   'normalized_doc_sha256':B_doc_sha256,'text_borrowed_from_cloud':False,
   'cold_cost_note':'Requires actual original parser page units at account tariff plus local compute; cached reuse is not a free standalone route.'}
  page=next(p for p in B_doc['pages'] if p['page_number']==page_number);sx,sy=width/page['width'],height/page['height']
  for table in [b for b in B_doc['blocks'] if b['page']==page_number and b['type']=='table' and b.get('table')]:
   cells=[]
   for cell in table['table']['cells']:
    owned=[o['local_block_index'] for o in audit['ownership'] if o['source_B_table_id']==table['id'] and o['row']==cell['row'] and o['col']==cell['col']]
    owned.sort(key=lambda i:(rectangle(local['blocks'][i]['box'])[1],rectangle(local['blocks'][i]['box'])[0]))
    box=cell.get('bbox');mapped=[box[0]*sx,box[1]*sy,box[2]*sx,box[3]*sy] if box else None
    cells.append({'row':cell['row'],'col':cell['col'],'row_span':cell.get('row_span',cell.get('rowspan',1)),
     'col_span':cell.get('col_span',cell.get('colspan',1)),'bbox_px':mapped,
     'local_text':''.join(local['blocks'][i]['txt'] for i in owned),
     'local_block_ids':[result['text_blocks'][i]['id'] for i in owned]})
   result['tables'].append({'source_B_table_id':table['id'],'cells':cells,'structure_source':'existing_cloud_B_geometry','cell_text_source':'local_only'})
 return result
