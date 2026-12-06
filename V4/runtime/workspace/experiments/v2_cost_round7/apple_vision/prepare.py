"""Freeze original raster bytes and global configuration before all-page inference."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'test_run/v2_cost_round7/apple_vision'
CODE = Path(__file__).resolve().parent

def sha(p):
    h = hashlib.sha256()
    with Path(p).open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()

def write(p, value):
    with Path(p).open('x', encoding='utf8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)

def main():
    suite = ROOT / 'configs/ocr_suite_167_round6.json'
    config = json.loads(suite.read_text())
    pages, manifests = [], {}
    for cohort in config['cohorts']:
        manifest = ROOT / cohort['manifest']
        manifests[str(manifest)] = sha(manifest)
        for local_order, page in enumerate(json.loads(manifest.read_text())):
            raster = Path(page['raster_path'])
            if not raster.is_absolute():
                raster = manifest.parent / raster
            raster = raster.resolve()
            actual = sha(raster)
            if actual != page['raster_sha256']:
                raise ValueError(f'Raster SHA mismatch {page["page_id"]}')
            pages.append({**page, 'cohort': cohort['name'], 'manifest_path': str(manifest),
                          'manifest_local_order': local_order, 'global_order': len(pages),
                          'raster_path_absolute': str(raster), 'raster_sha256_actual': actual,
                          'identity': cohort['name'] + '/' + page['page_id']})
    assert len(pages) == 167 and len({p['file_id'] for p in pages}) == 48
    cfg = {'config_id': 'accurate_revision3_uncorrected_original_resolution', 'revision': 3,
           'recognition_level': 'accurate', 'recognition_languages': ['zh-Hans', 'en-US'],
           'uses_language_correction': False, 'automatically_detects_language': False,
           'minimum_text_height': 0, 'custom_words': [], 'image_decode': 'CGImageSourceCreateImageAtIndex unscaled',
           'image_orientation': 'up (manifest rasters already rendered upright)',
           'page_order': 'suite cohort order then manifest array order', 'workers': 1,
           'output_granularity': 'all returned lines plus true API substring word boxes and up to 3 candidate strings',
           'page_text_order': 'Vision returned observation order', 'network_calls': 0,
           'paid_API_calls': 0, 'selection': 'all167; no reference-guided choices',
           'smoke_selection': 'first page of each cohort; availability only',
           'model_reproducibility_limit': 'OS bundled Vision model opaque; revision is not a pinned model weight digest'}
    write(OUT/'input_manifest.json', pages)
    write(OUT/'configuration.json', cfg)
    write(OUT/'smoke_manifest.json', [next(p for p in pages if p['cohort'] == c) for c in ['original', 'external', 'holdout']])
    write(OUT/'input_freeze.json', {'frozen_utc': datetime.now(timezone.utc).isoformat(),
          'suite_config_sha256': sha(suite), 'manifests_sha256': manifests,
          'input_manifest_sha256': sha(OUT/'input_manifest.json'), 'configuration_sha256': sha(OUT/'configuration.json'),
          'implementation_sha256': {str(p): sha(p) for p in [CODE/'recognize.swift', CODE/'prepare.py']},
          'page_count': len(pages), 'file_count': 48, 'raster_hash_mismatches': 0,
          'source_raster_total_bytes': sum(Path(p['raster_path_absolute']).stat().st_size for p in pages),
          'OS': subprocess.check_output(['sw_vers'], text=True),
          'swift': subprocess.check_output(['xcrun', 'swiftc', '--version'], text=True)})
    print('frozen 167 source rasters / 48 files')

if __name__ == '__main__':
    main()
