"""Apply the preregistered literal-only Mac disagreement experiment, full167.
No gold/baseline/B/P2 access. Invalid/unknown responses keep the original line.
"""
from collections import Counter
from decimal import Decimal
import copy,hashlib,json,re,unicodedata
from pathlib import Path
from .collect import ROOT,STATE,identity

BASE=ROOT/'test_run/v2_cost_round7/deepseek/minimal_correction_v1'


def norm(s):return ''.join(c for c in unicodedata.normalize('NFKC',s)if not c.isspace())
def literals(s):
    s=unicodedata.normalize('NFKC',s)
    return re.findall(r'[A-Za-z0-9]+(?:[.,:/+\-_%°μµ][A-Za-z0-9]+)*(?:[%‰])?|[零〇一二三四五六七八九十百千万亿两壹贰叁肆伍陆柒捌玖拾佰仟]+|万元|亿元|元|年|月|日|个|台|套|人|页|号|次|组|秒|分钟|小时|公斤|千克|毫米|厘米|米|升|毫升|微升|℃|‰|%',s)
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def apply(output):
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=True)
    if (output/'candidate.jsonl').exists():raise ValueError('Fresh output required')
    mapping={p['page_id']:p for p in read(BASE/'page_mapping.json')}
    requests={p['page_id']:p for p in read(BASE/'plan.json')['requests']}
    ledger=read(STATE/'ledger.json')['requests'];result=[];audits=[];actual_fees={};changed=[]
    originals=[json.loads(s)for s in (ROOT/'test_run/v2_cost_round7/rapid_hybrid/candidate_A.jsonl').read_text().splitlines()]
    for original in originals:
        row=copy.deepcopy(original);pid=row['page_id'];source=mapping[pid]
        raw=read(source['rapid_raw_ref']['path']);lines=[b['txt']for b in raw['blocks']]
        if row['text']!='\n'.join(lines):raise ValueError('Primary Rapid sequence is not exact raw order')
        page_audit={'page_id':pid,'edits':[],'review_items':[],'paid_request':None,'status':'local_only_no_selected_conflicts'}
        request=requests.get(pid);receipt_ref=None
        if request:
            key,_=identity(request);record=ledger.get(key);path=STATE/'responses'/(key+'.json')
            page_audit['paid_request']={'request_id':request['request_id'],'physical_key':key}
            if not record or record['status']!='success':page_audit['status']='missing_or_unknown_response_keep_Rapid'
            else:
                if sha(path)!=record['response_sha256']:raise ValueError('Actual correction receipt changed')
                response=read(path)['response'];choice=response['choices'][0]
                actual_fees[key]=Decimal(record['actual_model_cost_CNY_decimal'])
                receipt_ref={'path':str(path),'sha256':sha(path),'physical_key':key,'request_id':request['request_id']}
                page_audit['status']='actual_response_evaluated'
                (output/'raw_receipts').mkdir(exist_ok=True)
                (output/'raw_receipts'/(pid+'.json')).write_bytes(path.read_bytes())
                try:
                    if choice['finish_reason']!='stop':raise ValueError('truncated')
                    value=json.loads(choice['message']['content'])
                    if set(value)!={'regions'}or not isinstance(value['regions'],list):raise ValueError('unexpected response scope')
                    supplied={r['id']:r for r in source['regions']};observed={}
                    for item in value['regions']:
                        if set(item)!={'id','choice','source_quote'}or item['id']not in supplied or item['id']in observed:raise ValueError('unknown/duplicate/unsupported edit')
                        if item['choice']not in {'rapid','vision','unresolved'}or not isinstance(item['source_quote'],str):raise ValueError('unsupported choice')
                        observed[item['id']]=item
                    if set(observed)!=set(supplied):raise ValueError('incomplete region scope')
                    for rid,item in observed.items():
                        region=supplied[rid];why=None
                        if item['choice']=='unresolved':why='model_unresolved'
                        else:
                            replacement=region[item['choice']]
                            if item['source_quote']!=replacement:why='quote_not_exact_supplied_observation'
                            elif literals(region['rapid'])!=literals(replacement):why='protected_number_identifier_or_unit_sequence_differs'
                            elif len(norm(replacement))<len(norm(region['rapid'])):why='shortened_text_not_automatically_applied'
                            elif item['choice']=='vision'and replacement!=lines[region['rapid_index']]:
                                old=lines[region['rapid_index']];lines[region['rapid_index']]=replacement
                                page_audit['edits'].append({'region_id':rid,'Rapid_index':region['rapid_index'],
                                    'before':old,'after':replacement,'source_crop_px':region['crop_original_px'],
                                    'source_quote_exact':True,'protected_literal_sequence_unchanged':True,
                                    'confidence':None,'human_reviewed':False})
                        if why:page_audit['review_items'].append({'region_id':rid,'reason':why,'observed_choice':item})
                except (ValueError,KeyError,TypeError):
                    lines=[b['txt']for b in raw['blocks']];page_audit['edits']=[]
                    page_audit['status']='incomplete_or_invalid_output_keep_Rapid'
        if page_audit['edits']:changed.append(pid)
        row.update(text='\n'.join(lines),sections=[{'section':'body','text':s}for s in lines],
                   route='pure_Mac_Rapid_with_source_crop_Flash_literal_choice_correction',
                   handoff_page_ref=None,fields=None,
                   correction_application_audit=page_audit,
                   warnings=row.get('warnings',[])+['Line choice is an experimental model observation; protected numeric changes are review-only. No complete generation handoff is established.'])
        row['api_request_ids']=[request['request_id']]if request else[]
        if receipt_ref:row['source_refs'].append(receipt_ref)
        row['source_refs'].append({'path':str(BASE/'page_mapping.json'),'sha256':sha(BASE/'page_mapping.json')})
        result.append(row);audits.append(page_audit)
    if len(result)!=167:raise ValueError('No successful-only page subset allowed')
    (output/'candidate.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n'for r in result))
    report={'scope_pages':167,'selected_cloud_requests':len(requests),'actual_success_receipts':len(actual_fees),
            'cold_peak_uncached_success_CNY':str(sum(actual_fees.values(),Decimal(0))),
            'all_attempts_required':'see same shared research ledger; unknown attempts are not zero',
            'changed_page_ids':changed,'accepted_line_edits':sum(len(a['edits'])for a in audits),
            'review_items':sum(len(a['review_items'])for a in audits),'human_gold_pages':0,
            'new_API_calls':0,'quality_references_read':0,'B_P2_or_old_final_read':False,
            'formal_output_complete':False,'apply_code_sha256':sha(__file__),'page_audits':audits}
    (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({k:report[k]for k in ('scope_pages','actual_success_receipts','cold_peak_uncached_success_CNY','accepted_line_edits','review_items')}))


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);apply(p.parse_args().output)
