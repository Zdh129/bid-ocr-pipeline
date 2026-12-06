"""Report frozen new Vision observations plus separately authored acceptance."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import subprocess

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT/'test_run/v2_cost_round7/apple_vision'
QUALITY = ROOT/'test_run/v2_cost_round7/acceptance/vision_v1/acceptance.json'

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def write(path, value):
    with Path(path).open('x', encoding='utf8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)

def optional_command(cmd):
    result = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return {'value': result.stdout.strip() if result.returncode == 0 else None,
            'error': result.stderr.strip() if result.returncode else None}

def main():
    availability = json.loads((OUT/'availability_summary.json').read_text())
    score = json.loads(QUALITY.read_text())
    frozen = json.loads((OUT/'observations_freeze.json').read_text())
    assert score['candidate']['sha256'] == frozen['local_observations_sha256'] == sha(OUT/'local_observations.jsonl')
    metric_rows = []
    for cohort, scopes in score['cohorts'].items():
        for scope, values in scopes['aggregate'].items():
            metric_rows.append({'cohort': cohort, 'scope': scope,
                                'pages': values['candidate']['pages'], 'baseline_1_2': values['baseline'],
                                'Vision_unpartitioned_returned_order': values['candidate']})
    keyfields = {
        cohort: {label: {'matched': item['matched'], 'fields': item['fields']}
                 for label, item in score['cohorts'][cohort]['keyfields'].items()}
        for cohort in ['external', 'holdout']}
    output = {
        'status': 'complete_local_observation_experiment_not_admitted_for_production',
        'human_gold_pages': 0, 'new_blind_test': False, 'true_accuracy_all167_established': False,
        'configuration': json.loads((OUT/'configuration.json').read_text()),
        'availability': availability,
        'independent_quality': {'path': str(QUALITY), 'sha256': sha(QUALITY),
                                'status': score['status'], 'same167_full_output_gate_pass': score['same167_full_output_gate_pass'],
                                'metrics': metric_rows, 'keyfield_literal_presence': keyfields,
                                'normalization': 'Original frozen score.py NFKC; whitespace ignored; punctuation and sequence preserved.',
                                'scope_caveat': 'Vision text is whole unpartitioned returned visible text; comparison to body references is exploratory and may include seal/footer insertions. All_visible19 is a same-output-scope check. No reference-based segmentation or removal was performed.',
                                'structure_failure_interpretation': 'Four required production capabilities missing on all167, 668 missing-capability entries, not 668 OCR errors.'},
        'source_review_example': {
            'page_id': 'F12_P001', 'cohort': 'original',
            'source_raster': str(ROOT/'test_materials/renders/F12/page-001.png'),
            'source_raster_sha256': sha(ROOT/'test_materials/renders/F12/page-001.png'),
            'raw_local_ocr': str(OUT/'raw/pages/F12_P001.json'),
            'raw_local_ocr_sha256': sha(OUT/'raw/pages/F12_P001.json'),
            'review_kind': 'directed_model_visual_source_check; not human',
            'observation': 'Source is a four-column table. New Vision returned order traverses columns (all roles, then names, then duties, then phone numbers), disrupting row associations. No corrected text was supplied to recognizer or references.',
            'corrected_transcription_created': False,
            'whole167_visual_review_established': False},
        'empty_recognition_pages_not_verified_empty_sources': ['original/F01_P002', 'original/F01_P004', 'original/F05_P007'],
        'cost_admission': {'cold_API_CNY': 0, 'paid_API_calls': 0, 'network_calls': 0,
                           'local_compute_CNY': None, 'human_review_CNY': None,
                           'full_pipeline_cost_saving_claimed': False,
                           'reason': 'Local OCR component only; structural/seal/quality admission failed, so no 19.93-to-zero pipeline saving is established.'},
        'fusable_artifacts': {'page_observations_jsonl': str(OUT/'local_observations.jsonl'),
                              'pages_keyed_cohort_page_id': str(OUT/'page_text_layout.json'),
                              'raw_directory': str(OUT/'raw/pages')},
        'next_integration_constraints': [
            'Preserve original source/page identity and actual word/line geometry.',
            'Use local OCR only as one new independent observation; do not copy previous paid text into it.',
            'Confidence has not been calibrated and cannot establish correctness or a safe routing threshold.',
            'Any new geometry ordering, table reconstruction or fusion is a new candidate needing its own prediction freeze and full167 acceptance.',
            'Keep business conflict evidence, seals and unsupported structural requirements through an independently validated route.'
        ]
    }
    if not (OUT/'final_report.json').exists():
        write(OUT/'final_report.json', output)
    lines = [
        'Apple Vision 本机全167页新识别实验（第七轮）', '',
        '结论：作为0元API成本、约107秒累计页耗时的独立本地观测可用；直接替换正式1.2未通过质量与结构准入。', '',
        '范围：原143页、开发外部12页、此前保留12页，同48文件；只读取三份manifest的原始源PNG。全部源图SHA在运行前后校验一致，未读旧OCR结果作识别输入，未改生产、旧参照或旧artifact。',
        '配置：macOS 26.6.2 (25G83)，VNRecognizeTextRequest revision3/accurate，zh-Hans→en-US，语言纠正false，自动语言识别false，原图全分辨率，minimumTextHeight=0，单进程，按suite/cohort/manifest原顺序。',
        '可用性：SDK枚举支持中文。沙箱默认与CPU-only烟测均nilError；同一二进制获自动审核允许访问本机Vision/Metal/XPC后，三页烟测成功，随后冻结完整运行协议并新跑167页。无网络、无付费API、无下载或安装。', '',
        f'结果：167次调用成功，3页文字为空（不代表源图已验证无文字）；{availability["counts"]["lines"]}行、{availability["counts"]["words"]}个真实API子串词框，全部保留原始返回候选、行框、词框和原页像素坐标。未生成字符框。',
        f'累计页耗时{availability["latency_sec"]["sum_page_elapsed"]:.3f}秒，纯推理累计{availability["latency_sec"]["sum_inference"]:.3f}秒，中位页耗时{availability["latency_sec"]["median_page_elapsed"]:.3f}秒，p95 {availability["latency_sec"]["p95_page_elapsed"]:.3f}秒。这不是独占机器基准或精确wall-clock；本地算力费用未知。',
        f'实际行候选confidence中位数1，{availability["candidate_confidence_uncalibrated"]["fraction_equal_1"]:.2%}等于1；均未校准，不能当正确率。Vision不提供独立词识别confidence，词字段明确null；API词框observation confidence和父行candidate confidence另存。', '',
        '独立冻结银标评分（官方NFKC、忽略空白、保留标点和读序）：', '',
        '| 范围 | 页数 | 正式1.2读出率 | Vision读出率 | 正式1.2 CER | Vision CER |',
        '|---|---:|---:|---:|---:|---:|']
    for row in metric_rows:
        a, b = row['baseline_1_2'], row['Vision_unpartitioned_returned_order']
        lines.append(f'| {row["cohort"]}/{row["scope"]} | {row["pages"]} | {a["readout"]:.4%} | {b["readout"]:.4%} | {a["CER"]:.4%} | {b["CER"]:.4%} |')
    lines += ['',
        'Vision未做正文/印章语义分区，body比较是整页flat文字对body参照的探索代理，可能受到印章、页脚插入影响；没有按参照删掉任何区域。19页all_visible也明显退步，不能把差异全归因于范围。',
        f'关键值字面出现率：开发外部48项为正式1.2 {keyfields["external"]["baseline"]["matched"]}/48、Vision {keyfields["external"]["candidate"]["matched"]}/48；此前保留8项为正式1.2 8/8、Vision {keyfields["holdout"]["candidate"]["matched"]}/8。该指标不证明字段配对、单元格或冲突处理。',
        '人工金标0；没有新的blind100%，旧37/开发3/此前保留2不能外推全167页真实准确率。既有旧银标曾受早期Vision草稿辅助，识别模型家族相关性也须披露。', '',
        '结构限制：当前只输出可追溯的行/词观测。表格结构、印章识别、字段配对、冲突处置均显式unsupported/null。统一验收668项结构缺失是4类能力×167页，不能当668个独立OCR错误。',
        '定向源图核查例：F12_P001原图为4列表格，Vision本轮先读整列岗位，再整列姓名、职责和电话；文字存在但行关联被打散。此为模型视觉检查，非人工确认，未据此修改配置、参照或回填文本。',
        'API组件成本0元；完整生产流程节省尚未成立，不能声称19.93元降至0。后续多源融合须保留表格、印章、来源证据，并对新候选另行冻结、评分、源审。', '',
        f'独立评分：{QUALITY}',
        f'标准观测：{OUT/"local_observations.jsonl"}',
        f'按cohort/page_id索引的文字与版面：{OUT/"page_text_layout.json"}',
        f'原始结果：{OUT/"raw/pages"}',
        f'冻结协议：{OUT/"full167_protocol_lock.json"}', '']
    if not (OUT/'final_report.txt').exists():
        with (OUT/'final_report.txt').open('x', encoding='utf8') as f:
            f.write('\n'.join(lines))
    write(OUT/'runtime_environment_observed_after_run.json', {
        'observed_utc': datetime.now(timezone.utc).isoformat(), 'platform': platform.platform(),
        'machine_architecture': platform.machine(),
        'hardware_model': optional_command(['sysctl','-n','hw.model']),
        'physical_memory_bytes': optional_command(['sysctl','-n','hw.memsize']),
        'locale_command_observed_after_run': subprocess.check_output(['locale'],text=True),
        'compute_device_selection': 'Vision default; no explicit device assigned in full167 code; CPU-only used only in failed diagnostic',
        'framework_weights_sha256': None, 'reason': 'macOS bundled Vision models opaque; no external model downloaded'})
    write(OUT/'report_manifest.json', {'created_utc': datetime.now(timezone.utc).isoformat(),
        'artifacts_sha256': {str(p): sha(p) for p in [OUT/'final_report.txt', OUT/'final_report.json',
            OUT/'availability_summary.json', OUT/'input_freeze.json', OUT/'full167_protocol_lock.json',
            OUT/'observations_freeze.json', OUT/'runtime_environment_observed_after_run.json', QUALITY]},
        'code_sha256': {str(p): sha(p) for p in Path(__file__).resolve().parent.glob('*') if p.is_file()}})
    print(OUT/'final_report.txt')

if __name__ == '__main__':
    main()
