"""Source-cell header order and literal field-boundary constraints, no new OCR."""
from __future__ import annotations
from collections import Counter
from contextlib import contextmanager
import copy
from pathlib import Path
import re
import unicodedata

from ocr_suite.core import engine as E
from ocr_suite.rules import quality as Q

PROTOCOL={
    'name':'P2_shared_source_constraints:1.1','development_after_seen_failure_analysis':True,
    'header':'Only a complete unmerged B grid with monotone numeric record rows and actual source horizontal+vertical rules; S6 header must equal B header cell sequence; replace only after-header character multiset equals before and S6 header multisets',
    'field_boundary':'Actual P2 main row carrying an identifier label must be a literal substring of one spatially owning retained B block/cell; exact row-end alphanumeric token gives boundary. Insert a newline if the final text glues further ASCII onto that exact source row, never delete adjacent text or guess a value',
    'header_min_rule_coverage':.70,'rule_search_pad_px':6,'field_spatial_pad_pt':2,
    'identifier_labels':['纳税人识别号','税号','统一社会信用代码','银行账号','付款人账号','收款人账号','账户号码','证书编号','注册号','交易流水号','回单编号'],
    'routing_uses_file_ID_page_ID_or_reference':False,'original_A_raw_or_coverage_read':False,
    'header_characters_added_or_removed':False,'identifier_characters_added_or_removed':False,
    'merged_footer_policy':'Only header and first3 numeric record rows require complete unmerged grids; later total/footer is not header authority',
    'repeated_field_policy':'Source-supported P2 row occurrences must equal final-page literal occurrences before inserting each observed row boundary',
    'formal_field_fuse':'Literal B/P2-supported formal labels/dates and adjacent short source names in own S6 state are protected from deletion, never from replacement/correction alone',
    'P2_independent_observation_count':1,'new_API_calls':0,'human_gold_pages':0,
}


def norm(text):return ''.join(c for c in unicodedata.normalize('NFKC',text or '') if not c.isspace())


def normalized_positions(text):
    chars=[];positions=[]
    for index,char in enumerate(text):
        for c in unicodedata.normalize('NFKC',char):
            if not c.isspace():chars.append(c);positions.append(index)
    value=''.join(chars)
    if value!=norm(text):return None,None
    return value,positions


def prefix_at_record(text,record):
    value,positions=normalized_positions(text)
    if value is None or value.count(record)!=1:return None
    index=value.index(record)
    return text[:positions[index]],positions[index]


def header_grid(table):
    nr,nc=table.get('n_rows',0),table.get('n_cols',0)
    if nr<4 or nc<3:return None
    rows={}
    for cell in table.get('cells') or []:rows.setdefault(cell['row'],[]).append(cell)
    numbered=[]
    for r,cells in sorted(rows.items()):
        first=next((c for c in cells if c['col']==0),None)
        text=unicodedata.normalize('NFKC',(first or {}).get('text') or '').strip()
        if re.fullmatch(r'[1-9][0-9]{0,5}',text):numbered.append((r,int(text)))
    if len(numbered)<3 or any(b[1]<=a[1] for a,b in zip(numbered,numbered[1:])):return None
    first=numbered[0][0]
    if first<1:return None
    required=list(range(first))+[r for r,v in numbered[:3]]
    for r in required:
        cells=sorted(rows[r],key=lambda c:c['col']);rows[r]=cells
        if len(cells)!=nc or [c['col'] for c in cells]!=list(range(nc)) or any(c.get('rowspan',1)!=1 or c.get('colspan',1)!=1 or not c.get('bbox') for c in cells):return None
        if any(max(c['bbox'][j] for c in cells)-min(c['bbox'][j] for c in cells)>2 for j in [1,3]):return None
    for col in range(nc):
        cells=[rows[r][col] for r in required]
        if any(max(c['bbox'][j] for c in cells)-min(c['bbox'][j] for c in cells)>2 for j in [0,2]):return None
    return rows,numbered


def ruled_header(block,image):
    import cv2
    import numpy as np
    rows=header_grid(block['table'])
    if rows is None:return None
    grid,numbered=rows;first_record=numbered[0][0]
    if first_record<1:return None
    header=[c for r in range(first_record) for c in grid[r]]
    if not header:return None
    bbox=[min(c['bbox'][0] for c in header),min(c['bbox'][1] for c in header),max(c['bbox'][2] for c in header),max(c['bbox'][3] for c in header)]
    gray=cv2.imread(str(image),cv2.IMREAD_GRAYSCALE)
    if gray is None:raise ValueError('Source raster missing')
    px=200/72;dark=(gray<160).astype('uint8')*255
    horizontal=cv2.morphologyEx(dark,cv2.MORPH_OPEN,np.ones((1,max(20,round((bbox[2]-bbox[0])*px/4))),dtype='uint8'))
    evidence=Q.horizontal_rule_evidence(horizontal,bbox,px)
    if evidence is None:return None
    y0,y1=max(0,round(bbox[1]*px)),min(gray.shape[0],round(bbox[3]*px))
    if y1-y0<20:return None
    vertical=cv2.morphologyEx(dark,cv2.MORPH_OPEN,np.ones((max(20,round((y1-y0)*.70)),1),dtype='uint8'))
    ratios=[]
    for x in sorted({c['bbox'][j] for c in header for j in (0,2)}):
        cx=round(x*px);strip=vertical[y0:y1,max(0,cx-6):min(gray.shape[1],cx+7)]
        if strip.size==0:return None
        ratios.append(float((strip>0).mean(axis=0).max()))
    if min(ratios)<.70:return None
    return {'first_record':norm(''.join(c.get('text') or '' for c in grid[first_record])),
            'source_header':norm(''.join(c.get('text') or '' for c in header)),
            'source_block_id':block['id'],'header_rows':first_record,'header_bbox_pt':bbox,
            'horizontal_evidence':evidence,'minimum_vertical_rule_coverage':min(ratios)}


@contextmanager
def header_guard(segment,work):
    import layer1 as L
    original=L.apply;audits=[]
    source=E.read_json(segment['orig_b_doc'])
    summary=E.read_json(Path(segment['orig_scheme_a'])/'call_summary.json')
    images={int(p['page']):p['image_ref'] for p in summary['pages']}
    # Source raster rulings are independent of the derived original-A geometry.
    def apply(pred,doc_path,sa,*args,**kwargs):
        before=copy.deepcopy(pred);after,log=original(pred,doc_path,sa,*args,**kwargs)
        s6=E.read_json(Path(work)/'round3_steps.json')['S6_竖排融合']
        for block in source['blocks']:
            if block['type']!='table' or not block.get('table') or block.get('verification_status')=='rejected':continue
            evidence=ruled_header(block,images[int(block['page'])])
            if evidence is None or not evidence['first_record']:continue
            page=str(block['page']);matches=[]
            for i,section in enumerate(after[page]['sections']):
                if section['section']!='table' or i>=len(before[page]['sections']) or i>=len(s6[page]['sections']):continue
                a=prefix_at_record(section['text'],evidence['first_record'])
                b=prefix_at_record(before[page]['sections'][i]['text'],evidence['first_record'])
                s=prefix_at_record(s6[page]['sections'][i]['text'],evidence['first_record'])
                if a is None or b is None or s is None:continue
                if norm(s[0])!=evidence['source_header']:continue
                if Counter(norm(a[0]))!=Counter(norm(b[0])) or Counter(norm(a[0]))!=Counter(norm(s[0])):continue
                matches.append((i,a,s))
            if len(matches)!=1:continue
            i,a,s=matches[0]
            new=s[0].rstrip()+'\n'+after[page]['sections'][i]['text'][a[1]:]
            if norm(new)!=norm(after[page]['sections'][i]['text']):
                audits.append({'page':page,'section':i,**evidence,'before':a[0],'source_constrained_header':s[0],
                               'header_character_multiset_unchanged':True,'own_S6_source_state_used':True})
                after[page]['sections'][i]['text']=new
        return after,log
    L.apply=apply
    try:yield audits
    finally:L.apply=original;E.write_json(Path(work)/'source_header_constraint.json',audits)


def identifier_boundaries(pred,segment,work):
    source=E.read_json(segment['orig_b_doc']);rows=[]
    for block in source['blocks']:
        if block.get('verification_status')=='rejected' or block['type'] in ('seal','image'):continue
        if block['type']=='table':
            for cell in (block.get('table') or {}).get('cells') or []:
                if cell.get('bbox'):rows.append((int(block['page']),norm(cell.get('text')),cell['bbox'],block['id'],'B_cell'))
        elif block.get('bbox'):rows.append((int(block['page']),norm(block.get('text')),block['bbox'],block['id'],'B_body'))
    summary=E.read_json(Path(segment['p2_scheme_a'])/'call_summary.json');evidence=[]
    labels=re.compile('|'.join(re.escape(x) for x in PROTOCOL['identifier_labels']))
    for pg in summary['pages']:
        page=int(pg['page']);raw_path=Path(segment['p2_scheme_a'])/'raw'/f"p{page:02d}_main_{pg['route']['api']}.json"
        for word in E.read_json(raw_path).get('words_result') or []:
            text=norm(word.get('words'));match=re.search(r'[A-Za-z0-9][A-Za-z0-9-]*$',text)
            if not labels.search(text) or not match or not word.get('chars'):continue
            if norm(''.join(c.get('char') or '' for c in word['chars']))!=text or norm(word['chars'][-1].get('char'))!=match.group()[-1]:continue
            location=word.get('location')
            if not location:continue
            cx=(location['left']+location['width']/2)*pg['width_pdf']/pg['width_px'];cy=(location['top']+location['height']/2)*pg['height_pdf']/pg['height_px']
            owners=[row for row in rows if row[0]==page and row[1].count(text)==1 and row[2][0]-2<=cx<=row[2][2]+2 and row[2][1]-2<=cy<=row[2][3]+2]
            if len(owners)!=1:continue
            evidence.append({'page':str(page),'actual_P2_row':text,'literal_value':match.group(),
                'P2_row_box_px':copy.deepcopy(location),'P2_last_char':copy.deepcopy(word['chars'][-1]),
                'actual_P2_raw_file':{'path':str(raw_path),'sha256':E.sha(raw_path)},'B_block_id':owners[0][3],
                'B_source_role':owners[0][4],'B_box_pt':owners[0][2]})
    out=copy.deepcopy(pred);audits=[];groups={}
    for item in evidence:groups.setdefault((item['page'],item['actual_P2_row']),[]).append(item)
    for (page,literal),items in groups.items():
        occurrences=[]
        for i,section in enumerate(out[page]['sections']):
            value,positions=normalized_positions(section['text'])
            if value is None:continue
            for match in re.finditer(re.escape(literal),value):occurrences.append((i,positions[match.end()-1]+1))
        if len(occurrences)!=len(items):continue
        assignments=list(zip(occurrences,sorted(items,key=lambda x:x['P2_row_box_px']['top'])))
        for (i,cut),item in sorted(assignments,key=lambda x:x[0],reverse=True):
            text=out[page]['sections'][i]['text']
            if cut>=len(text) or not re.match(r'[A-Za-z0-9]',text[cut]):continue
            new=text[:cut]+'\n'+text[cut:]
            if norm(new)!=norm(text):raise ValueError('Field boundary unexpectedly changed a character')
            out[page]['sections'][i]['text']=new;audits.append({**item,'section':i,'operation':'insert_source_row_boundary_newline',
                'actual_source_occurrences':len(items),'neighboring_text_deleted':False,'value_guessed_or_rewritten':False,'reference_used':False})
    E.write_json(Path(work)/'identifier_boundary_constraint.json',audits)
    return out,audits


FORMAL=re.compile(r'法定代表人|授权代表|委托代理|被授权|签字|签署|签发人|经办人|负责人|姓名|联系人|日期|有效期|证书编号|注册号|纳税人识别号|统一社会信用代码')
DATE=re.compile(r'[0-9]{4}\s*年\s*[0-9]{1,2}\s*月(?:\s*[0-9]{1,2}\s*日)?|[0-9]{4}[./-][0-9]{1,2}[./-][0-9]{1,2}')


def formal_field_fuse(pred,segment,work):
    from difflib import SequenceMatcher
    source=E.read_json(segment['orig_b_doc']);records={}
    for block in source['blocks']:
        if block.get('verification_status')=='rejected':continue
        values=[(block.get('text') or '',block['id'])]
        values += [(c.get('text') or '',block['id']) for c in (block.get('table') or {}).get('cells') or []]
        records.setdefault(str(block['page']),[]).extend([(norm(t),bid) for t,bid in values if norm(t)])
    for pg in E.read_json(Path(segment['p2_scheme_a'])/'call_summary.json')['pages']:
        path=Path(segment['p2_scheme_a'])/'raw'/f"p{pg['page']:02d}_main_{pg['route']['api']}.json"
        records.setdefault(str(pg['page']),[]).extend([(norm(w.get('words')),f'actual_P2_main:{path}') for w in E.read_json(path).get('words_result') or []])
    s6=E.read_json(Path(work)/'round3_steps.json')['S6_竖排融合'];out=copy.deepcopy(pred);audits=[];flags=[]
    for page,source_page in s6.items():
        previous_label=False
        for index,section in enumerate(source_page['sections']):
            protected=[]
            for line in section['text'].splitlines():
                value=norm(line);formal=bool(FORMAL.search(value) or DATE.search(value))
                short_name=bool(previous_label and re.fullmatch(r'[\u3400-\u9fff·]{1,6}',value))
                support=[bid for text,bid in records.get(page,[]) if value and value in text]
                if (formal or short_name) and support:protected.append({'literal':value,'source_ids':support,'kind':'formal_label_or_date' if formal else 'adjacent_source_short_name'})
                for observed_date in DATE.finditer(value):
                    literal=observed_date.group();date_support=[bid for text,bid in records.get(page,[]) if literal in text]
                    if date_support:protected.append({'literal':literal,'source_ids':date_support,'kind':'source_date_literal'})
                previous_label=bool(FORMAL.search(value) and (len(value)<30 or value.endswith((':','：'))))
            if not protected:continue
            if index>=len(out[page]['sections']):flags.append({'page':page,'section':index,'reason':'source_section_missing_no_unsafe_insertion'});continue
            before=norm(section['text']);after=norm(out[page]['sections'][index]['text'])
            deletions=[before[i:j] for op,i,j,a,b in SequenceMatcher(None,before,after,autojunk=False).get_opcodes() if op=='delete' or op=='replace' and j-i>b-a]
            if not deletions:continue
            endangered=[x for x in protected if Counter(x['literal'])-Counter(after) and any(set(d)&set(x['literal']) for d in deletions)]
            if not endangered:continue
            out[page]['sections'][index]=copy.deepcopy(section)
            audits.append({'page':page,'section':index,'protected_source_fields':endangered,'operation':'retain_own_S6_source_section_when_formal_data_would_be_deleted',
                           'original_A_read':False,'new_characters_invented':False,'source_P2_not_independent_duplicate':True})
    E.write_json(Path(work)/'formal_field_fuse.json',{'operations':audits,'unresolved':flags})
    return out,audits
