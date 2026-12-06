"""Download a pinned public local-only model. No source material is sent.
Uses the independent .venv_mlx_r7 environment, never the frozen OCR environment.
"""
import os
from pathlib import Path
import hashlib,json,time

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'test_run/v2_cost_round7/mlx_glm'
os.environ['HF_HOME']=str(OUT/'hf_cache')
os.environ['HF_HUB_DISABLE_TELEMETRY']='1'
os.environ['DO_NOT_TRACK']='1'


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb')as f:
        for block in iter(lambda:f.read(2**20),b''):h.update(block)
    return h.hexdigest()


def main():
    from huggingface_hub import HfApi,snapshot_download
    repo='mlx-community/GLM-OCR-4bit';revision='97f5875'
    info=HfApi(token=False).model_info(repo,revision=revision)
    OUT.mkdir(parents=True,exist_ok=True)
    manifest={'model_id':repo,'requested_immutable_revision':revision,'resolved_commit':info.sha,
              'source':'https://huggingface.co/mlx-community/GLM-OCR-4bit',
              'original_model':'https://huggingface.co/zai-org/GLM-OCR',
              'corpus_uploaded':False,'API_calls_billed':0,'download_started':time.time(),
              'remote_Python_code_allowed':False,'local_inference_network_will_be_disabled':True}
    (OUT/'download_started.json').write_text(json.dumps(manifest,indent=2))
    path=snapshot_download(repo,revision=info.sha,token=False,local_dir=OUT/'model',
                           allow_patterns=['*.json','*.safetensors','*.jinja','README.md'])
    files=[{'path':str(p.resolve()),'sha256':sha(p),'bytes':p.stat().st_size}
           for p in Path(path).rglob('*')if p.is_file()and '.cache'not in p.parts]
    expected='089e0339fcbc0fbf2225c3bd1cd94c6b4d49fdb3b1adfbb35ea22eb60b2afc95'
    weight=next(f for f in files if Path(f['path']).name=='model.safetensors')
    if weight['sha256']!=expected:raise ValueError('Pinned public model weight SHA differs from verified model card')
    manifest.update(files=files,total_bytes=sum(f['bytes']for f in files),download_completed=time.time(),
                    verified_weight_sha256=expected,model_dir=str(Path(path).resolve()))
    (OUT/'download_manifest.json').write_text(json.dumps(manifest,indent=2))
    print(json.dumps({'download_complete':True,'commit':info.sha,'bytes':manifest['total_bytes'],
                      'model_weights_sha256':expected,'API_CNY':0,'corpus_uploads':0}))


if __name__=='__main__':main()
