"""Report actual authorized stamp-mosaic results without altering earlier releases."""
from __future__ import annotations
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "test_run/v2_cost_round7"
OUT = ROOT / "outputs/ocr_cost_round7_20261130/百度印章实测_20261130"


def read(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def ref(p):
    p = Path(p)
    return {"path": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    budget_path = RUN / "acceptance/research_budget_after_layout_stamp_v1.json"
    fees_path = RUN / "acceptance/B10_actual_price_and_parent_union_audit_v1.json"
    observation_path = RUN / "mlx_layout_v1/B_ownership_v2/summary.json"
    budget, fees, observed = read(budget_path), read(fees_path), read(observation_path)
    assert observed["actual_request_statuses"] == {"success": 10}
    assert observed["actual_provider_seal_objects"] == 54
    assert observed["eligible_owned_source_observations"] == 17
    assert observed["unknown_provider_seal_objects"] == 37
    assert Decimal(budget["maximum_accounted_research_liability_CNY"]) <= Decimal("60")
    child = RUN / "mlx_layout_v1/B_ownership_v2/summary_child_geometry_v3.json"
    diagnostic = RUN / "mlx_layout_v1/B_ownership_v2/source_review_and_diagnostic_v1.json"
    evidence_paths = [budget_path, fees_path, observation_path,
        RUN / "layout_stamp_B_v1/explicit_payload_transfer_authorization_20261130.json",
        RUN / "layout_stamp_B_v1/completion.json",
        RUN / "layout_stamp_B_v1/manual_presubmit_settlement_v1.json",
        RUN / "acceptance/B10_presubmit_import_failure_independent_proof_v2.json",
        RUN / "mlx_layout_v1/B_ownership_v2/protocol_before_actual_receipts_apiidfix.json"]
    evidence_paths += [p for p in [child, diagnostic] if p.exists()]
    parent_fee = Decimal("2.775738")
    batch_fee = Decimal("0.50")
    combined = parent_fee + batch_fee
    data = {
        "schema": "r7-actual-stamp-research-followup:1.0", "created_UTC": datetime.now(timezone.utc).isoformat(),
        "source_files": 48, "source_pages": 167,
        "explicit_authorization_received": True, "prior_auto_review_denial_resolved": True,
        "actual_successful_new_requests": 10, "new_billable_physical_PDF_pages": 10,
        "batch_actual_unit_count_fee_model_CNY": str(batch_fee),
        "parent179_fee_model_CNY_retained": str(parent_fee), "parent_plus_batch_unique_physical_requests": 189,
        "parent_plus_batch_API_component_CNY_per167": str(combined),
        "parent_plus_batch_API_component_linear_CNY_per1000": str(combined / Decimal(167) * 1000),
        "component_below20CNY_per1000": True, "complete_task_below20CNY_per1000_qualified": False,
        "qualified_complete_route_API_model_CNY_per167": "19.85",
        "qualified_complete_route_API_model_CNY_per1000": str(Decimal("19.85") / Decimal(167) * 1000),
        "observations_v2": observed,
        "additional_child_geometry_replay": read(child) if child.exists() else None,
        "source_review_and_diagnostic": read(diagnostic) if diagnostic.exists() else None,
        "quality_policy": "逐页不退步；关键字段、印章、表格、源身份及输出契约均需过关。均值或低价不抵消单页失败。",
        "parent_remaining_regression_scopes": 5,
        "parent_missing_capability_or_structure_entries": 336,
        "human_gold_pages": 0, "new_blind_test": False, "all167_true_accuracy_established": False,
        "new_complete_merged_accuracy_measured": False,
        "canonical_or_sealed167_package_changed": False,
        "local_pre_submit_failed_events": {"count": 2, "recognition_POSTs": 0, "fee_CNY": "0", "preserved_in_shared_ledger": True},
        "research_budget": budget, "actual_price_audit": fees,
        "local_compute_CNY": None, "human_review_CNY": None, "provider_invoice_verified": False,
        "evidence": [ref(p) for p in evidence_paths],
        "new_API_calls_by_report": 0,
    }
    (OUT / "实测结果与费用.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["百度印章裁片实际测试与严格准入结果", "2026-11-30 / 本报告更新上批待授权状态，旧冻结报告保留为历史快照。", "",
        "本次10份PDF已全部实际成功返回，新增API费用模型0.50元。不是尚未执行的规划。",
        "与Flash179父请求合计189个实际物理请求，父费用2.775738元完整保留，总3.275738元/167页，线性折算19.6152元/千页。",
        "这只是尚未通过完整质量验收的API组件组合。不能称完整路线达到20元/千页。", "",
        "当前严格v2解析", "本地模型在59页上提出82个章区域；另108页的印章情况仍未知，不能当作无章。",
        "百度实际返回54个章对象；17个能按预先冻结规则唯一对应原始裁片，37个归属不确定，全部原文保留而非丢弃。",
        "唯一归属只证明空间和证据路径符合规则，不证明章文字全部正确。5个边界或模型框未知ROI（其中2个模型框越界）未升级为可采信结果。",
        "108页未知、F22P15已知漏检和父候选5个评分范围退步等问题仍存在。正文、表格及源证据输出能力也未全量验收通过。",
        "新结果仅作为实验观测交付；未替换正式识别结果，也未修改之前封好的167页交接包。", "",
        "追加的有界源图诊断", "可唯一归属的17个对象中有3个文字为空；17不能当作17个正确识别的完整印章。",
        "37个未知对象均只相交一个ROI，其中29个框外扩仅落白色间隔，8个触及标签或其他非白区域；未夹框升级为已归属。",
        "原始回执的major/minor只有字符串，没有真实子框，因此没有构造子坐标或放宽旧规则来增加通过数。",
        "本轮模型源图审阅发现章名错字、发票印刷文字及日期混入章内容；这不是单靠修边界即可解决的问题，也不是人工金标。", "",
        "质量与费用对照", "通过现有严格回归检查的完整路线：19.85元/167页，118.86元/千页；旧37页读出率97.77%、CER4.05%。",
        "Flash179双本地补漏父候选：2.775738元/167页，16.62元/千页；旧37页读出率99.29%、CER1.46%，但仍未准入。",
        "本次新章组件组合：3.275738元/167页，19.62元/千页；未完成新完整候选的准确率与结构验收，不提供虚构的新读出率/CER。",
        "上述37页是既有模型参考，不是全167页真实准确率；人工逐字金标0页，非新盲测。", "",
        "研究预算", f"成功请求冻结费率模型：{budget['confirmed_frozen_tariff_model_total_CNY']}元。",
        f"保守取分记账：{budget['conservative_committed_ceiling_CNY']}元；其他旧未知调用预留：{budget['unknown_reserved_ceiling_CNY']}元。",
        f"累计预算最高责任：{budget['maximum_accounted_research_liability_CNY']}/60元；保守剩余：{budget['remaining_conservative_cap_CNY']}元。",
        "这是调用量乘单价的模型及预算责任，不是已核验供应商实扣；本地算力、人工与电费未知。",
        "首次启动的两个本地模块导入失败发生在认证和识别POST之前；独立禁网验证后按0费归档，完整失败历史保留。没有把状态不明的付费请求自动重送。", "",
        "接入和核查", "新实验观测入口：" + observed["source_observations_ref"]["path"],
        "不确定章对象入口：" + observed["unknown_observations_ref"]["path"],
        "实际原始回执和来源SHA均见机器可读JSON的证据索引。旧21路线报告与167页可用交接结果未覆盖。",
        "本批实际成功运行使用原冻结采集器并设置PYTHONPATH为工作区/test_run；不要重跑未知任务或另建账本。",
        "本报告所述实际新百度批次已获得明确授权并执行；旧报告中的待授权状态仅是此前时点。"]
    if diagnostic.exists():
        lines += ["", "逐项源审与原B/Flash诊断结果：" + str(diagnostic),
                  "诊断可使用历史结果对照，但未把它们免费借入新章观测或组合费用。"]
    if child.exists():
        lines += ["", "实际子框归属的独立免费重放：" + str(child),
                  "新重放结果与原严格v2并列保留，不改写旧结果；完整准入仍需全项通过。"]
    (OUT / "实测跟进报告.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    summary = f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>百度印章裁片实际测试</title><style>body{{font:16px/1.8 system-ui,sans-serif;background:#f4f6fa;color:#19283e}}main{{max-width:1100px;margin:28px auto;padding:32px;background:white;border-radius:14px}}h1{{font-size:28px}}.note{{background:#fff2d8;padding:16px;border-left:4px solid #c98b14}}table{{width:100%;border-collapse:collapse}}td,th{{border:1px solid #d5deea;text-align:left;padding:12px}}th{{background:#edf1f7}}pre{{white-space:pre-wrap;font:15px/1.8 system-ui}}a{{color:#155caa}}</style><main><h1>10页印章裁片：已实际测试</h1><p>2026-11-30 · 10次成功 / 新增API模型¥0.50 · 累计预算最高占用¥{budget['maximum_accounted_research_liability_CNY']}/60</p><p class="note"><strong>¥19.62／千页的API组件组合已按真实请求计价，但未通过完整质量验收，不能宣布目标达成。</strong></p><table><tr><th>对象</th><th>元/167页</th><th>元/千页</th><th>状态</th></tr><tr><td>现有回归通过的完整路线</td><td>19.85</td><td>118.86</td><td>保持可用交付结果</td></tr><tr><td>Flash179补漏父候选</td><td>2.775738</td><td>16.62</td><td>5项评分退步等，未准入</td></tr><tr><td>父候选 + 本次真实10页章识别</td><td>3.275738</td><td>19.62</td><td>54章对象中v2仅17可唯一归属，完整验收未通过</td></tr></table><pre>{html.escape(chr(10).join(lines[5:]))}</pre><p><a href="实测结果与费用.json">机器可读结果、费用与证据</a> · <a href="实测跟进报告.txt">文字报告</a></p></main></html>'''
    (OUT / "实测跟进报告.html").write_text(summary, encoding="utf-8")
    print(json.dumps({"report": str(OUT / "实测跟进报告.html"), "new_successful_API_calls": 10,
                      "batch_fee_model_CNY": "0.50", "complete_target_met": False}, ensure_ascii=False))


if __name__ == "__main__":
    run()
