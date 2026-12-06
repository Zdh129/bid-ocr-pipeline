"""Validate explicit recognition inputs; no historical answer/default data paths."""
import argparse
from pathlib import Path
from ocr_suite.core import engine as E

REQUIRED=('source_root','contract','request_plan','supplemental_plan','u_plan','state_dir',
          'coverage_plan','coverage_mapping','coverage_index','vertical_plan','vertical_mapping','vertical_index',
          'qr_plan','inverse_mapping','geometry_cache_root','all_original_raw_prefixes','derived_hashes','out')


def load(path):
    value=E.read_json(path)
    missing=[k for k in REQUIRED if k not in value]
    if missing:raise ValueError('Missing explicit recognition configuration: '+', '.join(missing))
    for key in REQUIRED:
        if key in ('all_original_raw_prefixes','derived_hashes'):continue
        if not Path(value[key]).is_absolute():raise ValueError('Recognition path must be absolute: '+key)
    if value.get('hook_module'):raise ValueError('Dynamic external hook modules are not admitted')
    return value


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--config',required=True)
    args=parser.parse_args();cfg=load(args.config)
    print({'status':'valid_explicit_recognition_config','out':cfg['out'],'historical_prediction_input':False})
