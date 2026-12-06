"""Write a new scoped round6 report; preserve all earlier pending reports."""
from datetime import datetime,timezone
import argparse
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'outputs/ocr_cost_round6_20261125'
STAGES=[('B/U',9.33,9.33),('主识别',12.22,8.08),('补读',7.16,1.56),('重读R',1.28,.68),('竖排V',3.68,.28)]


def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write_new(p,text):
    with Path(p).open('x',encoding='utf-8') as f:f.write(text)


def build(public_run=None,final=False):
    original=OUT/'cost_quality_report_pending.json';report=read(original)
    source=ROOT/'test_run/v2_cost_round6/export_adapter/source_review/final_all18_source_review.json';review=read(source)
    runtime=ROOT/'test_run/v2_cost_round6/release_acceptance/promotion_independent_result_v1.json';run=read(runtime)
    assert run['exact_scope_pages']==167 and run['unique_physical_keys']==335 and run['cold_API_CNY']==19.93
    evidence={str(p):sha(p) for p in [original,source,runtime,Path(__file__).resolve()]}
    if public_run:
        public_run=Path(public_run).resolve();suite=read(public_run/'suite_report.json')
        assert suite['status']=='passed' and suite['software_version']=='1.2.0' and suite['page_count']==167 and suite['cold_API_list_price_CNY']==19.93
        evidence[str(public_run/'suite_report.json')]=sha(public_run/'suite_report.json')
    if final:
        if not public_run:raise ValueError('Final report requires the formal public CLI run')
        artifacts=read(OUT/'artifact_manifest.json');assert artifacts['status']=='packaged_and_stdlib_readback_passed'
        for item in artifacts['artifacts']:assert sha(item['path'])==item['sha256']
        evidence[str(OUT/'artifact_manifest.json')]=sha(OUT/'artifact_manifest.json')
        label='cost_quality_report_final';status='formal_public_runtime_and_portable_archive_validation_passed'
    else:label='cost_quality_report_final_pending';status='final_report_pending_stable_production_and_public_portable_archives'
    report.update(status=status,prepared_utc=datetime.now(timezone.utc).isoformat(),release_complete=final,goal_complete=False,
        goal_status_managed_by_root=True,formal_report_source_sha256=evidence,
        same167_stage_costs_CNY=[{'stage':s,'baseline':a,'candidate':b,'saving':round(a-b,2)} for s,a,b in STAGES],
        formal_runtime_independent_acceptance={'pages':167,'all_page_objects_and_seals_exact_experimental':True,'physical_union_keys':335,'cold_API_CNY':19.93},
        source_change_review={'scope':'18 changed pages, directed model source review only; human gold0',
            'source_review_path':str(source),'source_review_sha256':sha(source),'pages':review['pages'],
            'all_changes_claimed_fixed':False,
            'explicit_residuals':['F09_P007新增页尾QR误识别“回”，并非正文，保留为残留。','F10_P013页尾“可→回”仍为QR噪声替换，不能称已修正。','F07_P012实际OCR增加“浪”，第二草写字仍待人工核准，不能称人工确认改善。']},
        portable_candidate_acceptance={'status':'passed_independent_v2_candidate','formal_public_archive_status':'passed' if final else 'pending'})
    report['pending']=['Root final goal/status decision'] if final else ['Stable promoted production copy and final two-ZIP readback acceptance','Root final goal/status decision']
    assert round(sum(a for s,a,b in STAGES),2)==33.67 and round(sum(b for s,a,b in STAGES),2)==19.93
    title='第六轮同167页成本与质量最终报告'+('' if final else '（最终发布待验版）')
    lines=[title,'',
        '状态：'+('正式公开入口、167页对象/印章/物理身份闭包、便携归档解压标准库读取均已通过。' if final else '隔离全167重跑与便携v2独立检查已通过；等待稳定正式代码、公开入口全量及最终归档验收。'),
        '主流程负责最终发布及goal状态；本报告不代替人工核准。','',
        '同批48文件、167页、同冻结API费率：33.67元→19.93元，节省13.74元（40.8%）。',
        '按实际335个物理请求计费，35原图主识别与2原图补读均为本次动态选择结果；不使用热缓存、免费额度或预付折扣扣减。','',
        '同167页阶段费用（元，前→后）：']
    lines += [f'  {s}：{a:.2f} → {b:.2f}（减少{a-b:.2f}）' for s,a,b in STAGES]
    lines += ['  总计：33.67 → 19.93','',
        '质量：旧37页模型银标读出率96.181995%→96.202467%，CER5.655356%→5.614412%；开发3页和此前保留2页与1.1相同。各已有参照页无新增CER退步，关键字段和印章无新增丢失。',
        '人工金标0；这些指标不是全167页的真实准确率。18个变化页均保留逐项源审记录，不声称全部变化都已修正。','',
        '明确残留与不确定项：',
        '  F09P7新增QR“回”仍是非正文噪声；F10P13“可→回”仍为QR残留。',
        '  F07P12“周→周浪”的第二草写字未人工核准，不能称人工确认改善。',
        '  另有Peculiar标志词增加、表头逻辑列序与空白/码位变化；详见18页源审附录。','',
        '19.93元为冻结API模型；实际服务商账单未核、本地算力及人工成本未知。研究成功47.23元+保留0.02元=47.25元≤50元。',
        '19.17元联合拼图和20.05元原图主识别拼图均因质量风险未准入；未混用早期30页费用表。',
        '便携包提供167页/48源/12本地辅助页/17900节点/31596边及335物理清单；源图审核状态保留，最终标书页码和DOCX/PDF/V8整本验收不在识别侧交付范围内。','']
    write_new(OUT/(label+'.json'),json.dumps(report,ensure_ascii=False,indent=2)+'\n');write_new(OUT/(label+'.txt'),'\n'.join(lines))
    print({'status':status,'report':str(OUT/(label+'.txt'))})


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--public-run');p.add_argument('--final',action='store_true');a=p.parse_args();build(a.public_run,a.final)
