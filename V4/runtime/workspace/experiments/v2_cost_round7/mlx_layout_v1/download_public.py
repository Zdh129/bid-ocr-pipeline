"""Authorized <1GB official public checkpoint; no private inputs sent."""
import hashlib,json,time,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'test_run/v2_cost_round7/mlx_layout_v1'
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()
def main():
    api=json.loads((BASE/'official_model_api_before_download.json').read_text());repo=api['id'];rev=api['sha'];allowed={'README.md','config.json','preprocessor_config.json','inference.yml','model.safetensors'}
    files=[f for f in api['siblings'] if f['rfilename'] in allowed];assert len(files)==5 and sum(f['size'] for f in files)<1_000_000_000
    plan={'prepared_at':time.time(),'repository':repo,'immutable_revision':rev,'files':files,'size_bytes':sum(f['size'] for f in files),
          'reason':'Installed native MLX Model.sanitize explicitly accepts official raw model.-prefixed checkpoint and NCHW conv tensors.',
          'native_transform':'In-memory native sanitize only; original checkpoint bytes remain unchanged.','private_corpus_upload':False,'paid_API_calls':0}
    (BASE/'download_plan_before_weights.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2))
    target=BASE/'official_model';target.mkdir(exist_ok=False);done=[]
    for f in files:
        url=f'https://huggingface.co/{repo}/resolve/{rev}/{f["rfilename"]}';p=target/f['rfilename'];part=p.with_suffix(p.suffix+'.partial')
        with urllib.request.urlopen(url,timeout=90) as response,part.open('xb') as out:
            while data:=response.read(1024*1024):out.write(data)
        assert part.stat().st_size==f['size'],f['rfilename'];digest=sha(part)
        if f.get('lfs'):assert digest==f['lfs']['sha256']
        part.rename(p);done.append({'path':str(p),'bytes':f['size'],'sha256':digest,'public_source_url':url})
    result={'status':'download_completed_and_verified','repository':repo,'immutable_revision':rev,'files':done,'total_bytes':sum(f['bytes'] for f in done),'private_corpus_upload':False,'paid_API_calls':0,'finished_at':time.time()}
    (BASE/'download_manifest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps({'status':result['status'],'total_bytes':result['total_bytes'],'revision':rev}))
if __name__=='__main__':main()
