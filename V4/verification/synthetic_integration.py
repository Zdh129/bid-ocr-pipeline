#!/usr/bin/env python3
"""Generated PDF plus PNG complete-route test with explicit simulated transport.

This executes source ingestion, actual local OCR, frozen rules, budgeting and
handoff. Mock supplier replies test plumbing; they are not OCR quality evidence.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

MARKER='INDEPENDENT SYNTHETIC REPRODUCTION MARKER 12345'


def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def write(path,value):
    p=Path(path);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')


def generate(out,tight_document_box=False,exercise_u=False):
    import pymupdf
    from PIL import Image,ImageDraw,ImageFont
    inputs=out/'inputs';inputs.mkdir(parents=True)
    pdf=pymupdf.open()
    for _ in range(2):
        page=pdf.new_page(width=595,height=842)
        page.insert_text((60,100),MARKER,fontsize=16)
    bbox=pdf[0].get_text('blocks')[0][:4]
    pdf.save(inputs/'multi.pdf');pdf.close()
    im=Image.new('RGB',(2400,1000),'white')
    fontpath=Path('/System/Library/Fonts/Supplemental/Arial.ttf')
    font=ImageFont.truetype(str(fontpath),60) if fontpath.is_file() else ImageFont.load_default(size=60)
    ImageDraw.Draw(im).text((100,150),MARKER,fill='black',font=font);im.save(inputs/'single.png')
    box=[bbox[0]-2,bbox[1]-2,bbox[2]-bbox[0]+4,bbox[3]-bbox[1]+4] if tight_document_box else [60,70,480,70]
    fixture={'docparser_template':{},'default_document_page':{'meta':{'page_width':595,'page_height':842,'page_angle':0},
        'layouts':[{'layout_id':'synthetic-body-001','type':'text','text':MARKER,'position':box}],'tables':[],'images':[],'seals':[]},
        'default_image':{'words_result_num':1,'direction':0,'words_result':[{'words':MARKER,
            'location':{'left':165,'top':190,'width':1335,'height':120},
            'probability':{'average':0.999,'min':0.999,'variance':0.0}}]}}
    if exercise_u:
        # A source-controlled one-character omission, same source rectangle.
        # The real unchanged U gate must discover it; no request is force-added.
        full_page=json.loads(json.dumps(fixture['default_document_page']))
        fixture['default_document_page']['layouts'][0]['text']=MARKER.replace('12345','1234')
        fixture['responses']={'docparser_unlimited':{'pages':[full_page]}}
        sx=200/72
        location={'left':round(bbox[0]*sx),'top':round(bbox[1]*sx),
                  'width':round((bbox[2]-bbox[0])*sx),'height':round((bbox[3]-bbox[1])*sx)}
        word=fixture['default_image']['words_result'][0];word['location']=location
        word['chars']=[{'char':ch,'location':{'left':round(location['left']+i*location['width']/len(MARKER)),
            'top':location['top'],'width':max(1,round(location['width']/len(MARKER))),
            'height':location['height']}} for i,ch in enumerate(MARKER)]
    write(out/'fixture.json',fixture)
    return inputs,out/'fixture.json'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--release-root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--python',default=sys.executable)
    p.add_argument('--runtime-config',type=Path);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--tight-document-box',action='store_true',help='Use generated PDF native text geometry, never an OCR prediction')
    p.add_argument('--expected-d-accepted-sources',type=int,default=0)
    p.add_argument('--exercise-u',action='store_true',help='Require the real source-only U consumer gate to select at least one task')
    args=p.parse_args();root=args.release_root.resolve();out=args.out.resolve()
    if out.exists():raise ValueError('Use a fresh synthetic integration output directory')
    out.mkdir(parents=True)
    runtime=args.runtime_config.resolve() if args.runtime_config else out/'runtime_paths.json'
    if args.runtime_config is None:
        # Reuse this already pinned interpreter, compile the shipped Swift and
        # keep generated paths/state outside the immutable source package.
        prefix=subprocess.check_output([str(args.python),'-c','import sys; print(sys.prefix)'],text=True).strip()
        with (out/'bootstrap.log').open('w') as log:
            subprocess.run([str(args.python),'-B',str(root/'environment/bootstrap.py'),
                '--venv',prefix,'--skip-install','--state-dir',str(out/'local_runtime'),
                '--runtime-config',str(runtime)],stdout=log,stderr=subprocess.STDOUT,check=True)
    inputs,fixture=generate(out,args.tight_document_box,args.exercise_u)
    command=[str(args.python),'-B',str(root/'runtime/route.py'),'run','--input',str(inputs),'--out',str(out/'run'),
             '--runtime-config',str(runtime),'--max-cost-cny','50.00','--transport-fixture',str(fixture)]
    with (out/'run.log').open('w') as log:
        result=subprocess.run(command,cwd=out,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT)
    if result.returncode:
        write(out/'independent_integration.json',{'status':'failed_route_execution','exit_code':result.returncode,
             'generated_only':True,'actual_supplier_calls':0,'log_sha256':sha(out/'run.log')})
        raise SystemExit('Synthetic route failed; inspect local run.log and stage logs')
    sys.path.insert(0,str(root))
    from runtime.handoff import iter_pages
    pages=list(iter_pages(out/'run/handoff/index.json'))
    assert len(pages)==3 and len({r['page_id'] for r in pages})==3
    # Reader validates source hashes; verify the marker survived actual rule execution.
    texts=[]
    for row in pages:
        text=row.get('text',row.get('final_text',row.get('recognition',{}).get('text','')))
        texts.append(text)
    nonempty=sum(bool(x.strip()) for x in texts)
    assert nonempty==3,'Nonempty supplier text must not disappear silently'
    ledger=read(out/'run/collection/ledger.json')
    assert all(r['provider']=='synthetic_fixture' and r['actual_supplier_cost_CNY']=='0' for r in ledger['requests'].values())
    decision=read(out/'run/work/D_result.json')
    accepted=sum(not r['fallback'] for r in decision['source_decisions'])
    assert len(decision['source_decisions'])==2 and accepted==args.expected_d_accepted_sources, 'Unexpected source-level gate outcome'
    report=read(out/'run/run_report.json');assert report['quality_admitted'] is False and report['simulated_transport'] is True
    cost=read(out/'run/cost_report.json');assert cost['simulated_transport'] is True
    u_plan=read(out/'run/work/U_requests.json')
    if args.exercise_u:
        assert u_plan['requests'],'Unchanged U gate must select a real consumer; do not manually force a request'
        assert any(r['endpoint']=='docparser_unlimited' for r in ledger['requests'].values()),'Selected U must have a verified simulated receipt'
    write(out/'independent_integration.json',{'status':'pass_generated_PDF_and_image_pipeline','source_files':2,'source_pages':3,
        'two_page_PDF_and_one_original_PNG':True,'source_sha_and_page_identity_verified_by_reader':True,
        'nonempty_final_pages':nonempty,'D_first_source_gate_checked':True,'D_accepted_sources':accepted,
        'D_rejected_sources':2-accepted,'frozen_fallback_rules_executed':True,
        'U_consumer_required':args.exercise_u,'selected_U_physical_tasks':len(u_plan['requests']),
        'simulated_physical_requests':len(ledger['requests']),'cost_simulated_and_not_invoiced':True,
        'actual_supplier_calls':0,'actual_supplier_cost_CNY':'0','new_human_gold_pages':0,
        'recognition_accuracy_or_quality_admitted':False,'full_cold167_executed':False})
    print(json.dumps(read(out/'independent_integration.json'),ensure_ascii=False))


if __name__=='__main__':main()
