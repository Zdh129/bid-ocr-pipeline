"""Build a static, source-linked report from immutable independent R7 audits."""
from __future__ import annotations
import hashlib
import html
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
A = ROOT / "test_run/v2_cost_round7/acceptance"
OUT = ROOT / "outputs/ocr_cost_round7_20261130"

LABELS = {
    "formal_1.2_frozen_control": ("正式 1.2 基线", "完整任务；既有基线的相对回归对照"),
    "fresh_guarded_D_plus_fresh_rotation_rescue": ("R7 门控 + 旋转读序救援", "完整任务；已有参照页无新增退步，保留人工待审"),
    "complete_actual_A_plus_B_consensus": ("完整 A+B + 本地共识", "拒绝：逐页退步，印章与结构未过关"),
    "DeepSeek_rich_OCR": ("DeepSeek 版面 OCR", "组件，拒绝：重复输出、截断和完整结构/印章缺失"),
    "DeepSeek_text_OCR": ("DeepSeek 文字 OCR", "组件，拒绝：逐页退步、截断和印章能力缺失"),
    "DeepSeek_rich_OCR_with_crop_fallback": ("DeepSeek 版面 + 分片补读", "组件，拒绝：严格门控未采纳补读；全部补读仍计费"),
    "DeepSeek_text_OCR_with_crop_fallback": ("DeepSeek 文字 + 分片补读", "组件，拒绝：严格门控未采纳补读；全部补读仍计费"),
    "DeepSeek_rich_plus_all_B": ("DeepSeek 版面 + 全量 B", "组件，拒绝：均值与逐页退步，结构和印章未通过"),
    "DeepSeek_text_plus_all_B": ("DeepSeek 文字 + 全量 B", "组件，拒绝：逐页退步、读序/结构问题"),
    "Flash_parent167": ("Flash 原始 167 次", "组件，拒绝：8 页输出格式或长度不完整"),
    "Flash_parent_plus_format_fallback175": ("Flash + 格式补救 175 次", "组件，拒绝：仍有 2 页不完整，章与结构不合格"),
    "Flash_plus_format_plus_actual_AB179_v2": ("Flash + 格式补救 + A/B 179 次", "组件，拒绝：9 个评分范围退步；章变化待审"),
    "Mac_dual_OCR_minimal_DeepSeek_correction": ("Mac 双 OCR + DeepSeek 最小纠错", "仅纠错 API 组件；拒绝：本地底稿漏字、结构和章不完整"),
    "Flash179_rawB_provider_failure_main": ("Flash 179 次 + rawB 失败兜底", "组件，拒绝：6 页/7 个评分范围退步，89 页章文本变化"),
    "Flash179_dual_local_replay_v4": ("Flash 179 次 + 双本地证据纠错", "组件，拒绝：3 处源支持修改；未消除逐页与印章风险"),
    "Mac_GLM_OCR_4bit_native167": ("Mac GLM-OCR 4bit 全页", "仅本地组件；拒绝：读序、漏字、结构和章不合格"),
    "Rapid_local167": ("Mac RapidOCR", "仅本地文字组件；拒绝：漏字、读序和结构/章缺失"),
    "Vision_local167": ("Mac Apple Vision", "仅本地文字组件；拒绝：漏字、读序和结构/章缺失"),
    "Vision_tiled167": ("Mac Apple Vision 分块", "仅本地文字组件；拒绝：分块未解决完整任务质量"),
    "four_engine_rawB_majority": ("A/B/Rapid/Vision 四引擎多数", "组件，拒绝：平均更好仍有 8 页退步与印章风险"),
    "Flash179_dual_missing_CJK_v1": ("Flash179 + 双本地源证据补漏", "组件，拒绝：补回2字；仍有5页/5个评分范围退步，89页章文本变化"),
}


def read(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def percent(value):
    return "—" if value is None else f"{100 * value:.2f}%"


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    costs = read(A / "route_scope_cost_units_v2_final.json")
    roundup = read(A / "independent_roundup_v5_final_strict_nov30.json")
    budget_path = A / "research_budget_after_layout_stamp_v1.json"
    if not budget_path.exists():
        budget_path = A / "research_budget_final_snapshot_v1.json"
    budget = read(budget_path)
    evidence = read(A / "final_acceptance_evidence_index_v1.json")
    nov30 = read(A / "research_budget_nov30_recheck_v1.json")
    routes = []
    for item in costs["rows"]:
        row = dict(item)
        qref = row.get("quality_evidence")
        # Parent-equivalent crop-fallback v2 selected zero replacement pages.
        if not qref and row["name"].endswith("with_crop_fallback"):
            parent = "DS_rich_full_v1" if "rich" in row["name"] else "DS_text_full_v1"
            p = A / parent / "acceptance.json"
            qref = {"path": str(p), "sha256": sha(p), "parent_text_equivalence": True}
        if qref:
            assert sha(qref["path"]) == qref["sha256"]
            q = read(qref["path"])
            row["quality_evidence"] = qref
            row["metrics"] = {k: v["aggregate"]["body_and_tables"]["candidate"] for k, v in q["cohorts"].items()}
            row["regressed_unique_pages"] = len({x["page_id"] for x in q["quality_failures"]})
        row["display_name"], row["decision_reason"] = LABELS[row["name"]]
        routes.append(row)
    extras = [("Rapid_local167", "rapid_A_v1", "0"), ("Vision_local167", "vision_v1", "0"),
              ("Vision_tiled167", "vision_tiles2048_v1", "0"),
              ("four_engine_rawB_majority", "vision_rawB_majority_v1", "14.99")]
    indexed = {x["name"]: x for x in roundup["routes"]}
    for name, score, fee in extras:
        original = indexed[score]
        q = read(original["score_report"]["path"])
        routes.append({"name": name, "display_name": LABELS[name][0], "decision_reason": LABELS[name][1],
                       "full_parent_fallback_API_model_CNY": fee,
                       "linear_fixed_scope_per1000_CNY": str(Decimal(fee) / Decimal(167) * 1000),
                       "cost_scope": "failed OCR component", "complete_production_quality_output_source_cost_gates_passed": False,
                       "quality_evidence": original["score_report"], "local_compute_CNY": None,
                       "metrics": {k: v["aggregate"]["body_and_tables"]["candidate"] for k, v in q["cohorts"].items()},
                       "quality_failure_entries": original["quality_failure_entries"],
                       "regressed_unique_pages": original["quality_failure_unique_pages"],
                       "seal_changes": original["seal_changes"],
                       "notes": "Pure local raw text comparisons are exploratory: body/table partition and stamp capability are incomplete." if fee == "0" else "Same complete actual A166+B167 paid union14.99; no uncharged historical A."})
    missing_audit = A / "Flash_dual_missing_char179_v1_independent_rule_source_cost_audit.json"
    if missing_audit.exists():
        m = read(missing_audit)
        q = read(m["actual_score"]["path"])
        assert sha(m["actual_score"]["path"]) == m["actual_score"]["sha256"]
        assert m["fullcold_physical_requests"] == 179 and m["fullcold_API_model_CNY"] == "2.775738"
        name = "Flash179_dual_missing_CJK_v1"
        routes.append({"name": name, "display_name": LABELS[name][0], "decision_reason": LABELS[name][1],
            "full_parent_fallback_API_model_CNY": m["fullcold_API_model_CNY"],
            "linear_fixed_scope_per1000_CNY": str(Decimal(m["fullcold_API_model_CNY"]) / Decimal(167) * 1000),
            "physical_request_union": 179, "cost_scope": "failed OCR component",
            "complete_production_quality_output_source_cost_gates_passed": False,
            "quality_evidence": m["actual_score"], "local_compute_CNY": None,
            "metrics": {k: v["aggregate"]["body_and_tables"]["candidate"] for k, v in q["cohorts"].items()},
            "quality_failure_entries": m["remaining_quality_failure_entries"],
            "regressed_unique_pages": m["remaining_unique_failure_pages"], "seal_changes": m["remaining_seal_change_pages"],
            "evidence": [{"path": str(missing_audit), "sha256": sha(missing_audit)}],
            "new_API_calls": 0, "source_directed_development_not_blind": True})
    result = {"schema": "r7-user-delivery-comparison:1.0", "created_UTC": datetime.now(timezone.utc).isoformat(),
              "source_pages": 167, "source_files": 48, "strict_policy": "逐页不退步，关键字段、印章和表格均不得退步；源身份及输出契约同时检查；均值不能补偿单页失败。",
              "reference_body_and_table_pages": {"original": 37, "external": 3, "holdout": 2},
              "human_gold_pages": 0, "new_blind_test": False, "true_accuracy_all167_established": False,
              "API_price_model": "Frozen historical peak uncached CNY rates, physical parent and fallback attempts included; fixed same167 sample linear projection, not a current quote.",
              "local_compute_CNY": None, "human_review_CNY": None, "invoice_verified": False,
              "target_CNY_per1000": "20", "target_CNY_for167": "3.34", "target_met": False,
              "best_complete_route": "fresh_guarded_D_plus_fresh_rotation_rescue", "routes": routes,
              "research_budget": budget, "research_budget_evidence": {"path": str(budget_path), "sha256": sha(budget_path)},
              "ledger_nov30_recheck_historical_pre_layout_stamp": nov30,
              "evidence_index": {"path": str(A / "final_acceptance_evidence_index_v1.json"), "sha256": sha(A / "final_acceptance_evidence_index_v1.json")},
              "accepted_portable_index": evidence["portable_suite_index"],
              "formal_production_modified": False, "formal_promotion": False,
              "known_limits": evidence["known_limits"], "additional_source_only_experiments": [],
              "new_paid_API_calls_by_reporting": 0}
    layout_path = ROOT / "test_run/v2_cost_round7/mlx_layout_v1/feasibility_report.json"
    missing_path = ROOT / "test_run/v2_cost_round7/rapid_hybrid/flash_dual_missing_char_v1/materialization_report.json"
    for name, path, state in [
        ("PP-DocLayoutV3 本地版面定位", layout_path, "小样可运行；印章位置检测不证明章文字识别或召回；未整合"),
        ("Flash179 双本地源证据补单个漏字", missing_path, "独审支持补回2个字，评分失败项7降到5；仍有5页退步及印章/结构风险，拒绝整合" if missing_audit.exists() else "已生成167页离线候选；严格独审未收口前不准入，未整合")]:
        if path.exists():
            result["additional_source_only_experiments"].append({"name": name, "state": state,
                "evidence": {"path": str(path), "sha256": sha(path)}, "new_API_calls": 0,
                "integrated_in_delivered167": False})
    payment_status = ROOT / "test_run/v2_cost_round7/layout_stamp_B_v1/execution_status.json"
    if payment_status.exists():
        result["additional_paid_experiment_pending_authorization"] = {
            "name": "10页印章裁片百度B真实识别对照", "execution_status": read(payment_status),
            "evidence": {"path": str(payment_status), "sha256": sha(payment_status)},
            "integrated_in_delivered167": False,
            "note": "自动审批拒绝后未运行进程、未传材料、未新增费用；当前authorization为false，等待用户明确答复。"}
    layout_full = ROOT / "test_run/v2_cost_round7/mlx_layout_v1/full_v1/layout_summary.json"
    layout_order = ROOT / "test_run/v2_cost_round7/rapid_hybrid/flash_layout_order_v1/materialization_report.json"
    native_blue = ROOT / "test_run/v2_cost_round7/mlx_layout_v1/native82_materialized_v1/blueprint.json"
    for name, path, state in [
        ("PP-DocLayoutV3 全167页", layout_full, "纯版面定位完成66.68秒，82个印章候选来自59页；另外108页印章情况未知，非印章文字识别"),
        ("本地版面读序与双OCR归属门控", layout_order, "全167页0重排：平面框与文本段粒度不足，严格拒绝推测拆段；父候选不变"),
        ("82印章候选的原分辨率拼图", native_blue, "10张画布最多新增0.50元，父组件合计19.62元/千页仅是假设；5处边界与108页未检出未知，不能称完整目标达标")]:
        if path.exists():
            result["additional_source_only_experiments"].append({"name": name, "state": state,
                "evidence": {"path": str(path), "sha256": sha(path)}, "new_API_calls": 0,
                "integrated_in_delivered167": False})
    best = next(x for x in routes if x["name"] == result["best_complete_route"])
    base = routes[0]
    result["delta_vs_formal_1_2"] = {
        "API_CNY_saved_per167": "0.08", "API_reduction_fraction": float(Decimal("0.08") / Decimal("19.93")),
        "old37_readout_percentage_point_gain": (best["metrics"]["original"]["readout"] - base["metrics"]["original"]["readout"]) * 100,
        "old37_CER_percentage_point_reduction": (base["metrics"]["original"]["CER"] - best["metrics"]["original"]["CER"]) * 100}
    (OUT / "综合对比数据.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["第七轮多路线严格回归与费用对比（2026-11-30）", "",
             "结论：完整任务通过现有回归门槛的最低费用为19.85元/167页，118.86元/千页。20元/千页目标尚未达成。",
             "已有参考页逐页不退步，关键字段、印章、表格和源身份同时检查；均值更好不能抵消单页失败。",
             "范围：48个文件167页；正文表格完整参考为旧37页、开发3页、此前保留2页；另19页全可见文字单独评分。",
             "人工逐字金标0页，不是新盲测，不代表全167页真实准确率。纯本地未分区文字分数仅探索性对照。",
             "读出率=匹配字/参考字；CER=(漏字+替换+多字)/参考字。NFKC且忽略空白，保留标点及顺序。", "",
             "路线 | API元/167页 | API元/千页 | 旧37页读出率 | 旧37页CER | 结论"]
    table = []
    for r in routes:
        metrics = r.get("metrics", {}).get("original", {})
        fee = Decimal(r["full_parent_fallback_API_model_CNY"])
        per1000 = Decimal(r["linear_fixed_scope_per1000_CNY"])
        vals = [r["display_name"], f"{fee:.6f}".rstrip("0").rstrip(".") if fee else "0（算力另计）", f"{per1000:.2f}",
                percent(metrics.get("readout")), percent(metrics.get("CER")), r["decision_reason"]]
        lines.append(" | ".join(vals))
        cls = "pass" if r["complete_production_quality_output_source_cost_gates_passed"] else "fail"
        table.append('<tr class="' + cls + '">' + "".join("<td>" + html.escape(v) + "</td>" for v in vals) + "</tr>")
    lines += ["", "费用与预算", "API费用按实际物理请求/页面/token计算，父请求、失败后补救和兜底不删除；无免费额度、缓存命中或预付折扣。",
              "单次路线费用是历史冻结单价模型，同样本每千页为线性折算；未核验供应商账单。本地算力、电费和人工费用未知。",
              f"累计研究成功请求冻结费率模型{budget['confirmed_frozen_tariff_model_total_CNY']}元；逐次向上取分后的保守记账{budget['conservative_committed_ceiling_CNY']}元；未知调用预留{budget['unknown_reserved_ceiling_CNY']}元。",
              f"累计最高预算责任{budget['maximum_accounted_research_liability_CNY']}/60元，剩余{budget['remaining_conservative_cap_CNY']}元。成功费率模型与取分记账之差为缓冲，不称实际消耗。",
              "Flash179父候选2.775738/167页，16.62/千页；补漏子分支最新旧37页读出99.29%、CER1.46%，仍5页/5个评分范围退步、89页章文本变化及已核实章名臆造，严格拒绝。",
              "印章形状ROI拼图离线准备347页会新增17.35元，父路线合计20.125738元/167页；是假设计价，0次提交，不能称达成20元/千页。", "",
              "最佳完整路线的实际改进与限制", "正式1.2：19.93/167页，旧37页读出96.20%、CER5.61%；R7：19.85，97.77%、4.05%。",
              "费用仅降低0.40%；37页读出提升1.57个百分点、CER下降1.57个百分点，主要来自一个已知旋转读序失败页。不是新盲测的泛化证明。",
              "开发3页及此前保留2页保持基线；旧19页全可见文字保持基线。源审仍有1处标点差异，继承38个旧证据边界问题。",
              "所有待审信息保留needsReview；未生成最终标书页码，也未宣称整本DOCX/PDF/V8验收通过。",
              "D缓存流程观测396.66秒；新鲜救援阶段35.49秒，分别测量；未知整条冷云链延迟，不能相加冒充冷启动实跑。",
              "GLM全167页进程计时3933.32秒约65.56分钟；运行记录跨日期且部分推理与其他本地任务并行，不作为隔离负载基准。", "",
              "本批追加的免费实验（不混入交付结果）", *[x["name"] + "：" + x["state"] for x in result["additional_source_only_experiments"]], "",
              "下一项已准备但尚未执行的识别对照", "82个印章裁片拼为10页PDF，百度识别新增上限0.50元。自动审批认定缺少本批载荷向百度外发的明确授权，已询问用户。",
              "当前0次提交、0新增费用，authorization=false；最高预算责任仍56.32元。明确获授权并实跑后才重新记账；不绕过该拒绝。", "",
              "交付", "完整输出：第七轮_严格回归通过候选_167页便携交接包.zip，内含源/页/图/表/章证据、333物理依赖和标准库读器。",
              "入口suite_index.json；原资料页码与分片执行页码均保留。完整包CRC/SHA和解压后的读入验证另见验收JSON。",
              "实验代码是研究快照，需要既有工作区材料、模型与请求缓存；不能误称脱离这些依赖即可重跑新资料。",
              "正式1.2程序、冻结参考和历史评分不变。继续实验不自动进入本交接结果。", "",
              "证据索引：" + str(A / "final_acceptance_evidence_index_v1.json")]
    report = "\n".join(lines) + "\n"
    (OUT / "综合对比报告.txt").write_text(report, encoding="utf-8")
    heads = ["路线", "API元/167页", "API元/千页", "旧37页读出率", "旧37页CER", "严格验收结论"]
    scope_table = []
    for r in [base, best, next(x for x in routes if x["name"] == "Flash179_rawB_provider_failure_main")]:
        vals = [r["display_name"]]
        for cohort in ["original", "external", "holdout"]:
            m = r["metrics"][cohort]
            vals.append(percent(m["readout"]) + " / " + percent(m["CER"]))
        scope_table.append("<tr>" + "".join("<td>" + html.escape(v) + "</td>" for v in vals) + "</tr>")
    page = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>R7 识别路线严格对比</title><style>
body{font:16px/1.7 system-ui,-apple-system,sans-serif;color:#17243b;background:#f4f6fa;margin:0}main{max-width:1440px;margin:28px auto;padding:32px;background:white;border-radius:16px}h1{font-size:30px;margin:0}h2{font-size:22px;margin-top:32px}.lead{font-size:20px}.cards{display:flex;gap:16px;flex-wrap:wrap}.card{background:#eef3fa;padding:18px;border-radius:10px;flex:1;min-width:200px}.card b{font-size:25px;display:block}.note{padding:16px;background:#fff4db;border-left:4px solid #c98b14}.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px}th,td{text-align:left;padding:12px;border:1px solid #dbe1e9;vertical-align:top}th{background:#e9eef6}td:nth-child(2),td:nth-child(3),td:nth-child(4),td:nth-child(5){white-space:nowrap}tr.pass{background:#eaf8ef}.small{font-size:14px;color:#44556d}a{color:#155caa}pre{white-space:pre-wrap;font:14px/1.8 system-ui}footer{margin-top:30px;border-top:1px solid #ddd;padding-top:12px}@media print{main{padding:0;margin:0}body{background:white}.scroll{overflow:visible}table{font-size:10px}}
</style><main><h1>第七轮识别路线：严格回归与费用对比</h1><p class="small">2026-11-30 · 同批48文件 / 167页 · 既有参考回归，非新盲测</p>
<p class="lead">完整任务最低合格候选为 <strong>¥118.86／千页</strong>。<strong>¥20／千页目标尚未达成。</strong></p>
<div class="cards"><div class="card">完整路线API模型<b>¥19.85 / 167页</b>333个实际物理请求</div><div class="card">旧37页正文表格参考<b>97.77% / 4.05%</b>读出率 / CER</div><div class="card">研究预算最高占用<b>¥56.32 / ¥60</b>保守剩余¥3.68</div></div>
<p class="note">严格口径：逐页不退步，关键字段、印章、表格和源身份同时检查。平均指标不能抵消单页失败。人工逐字金标0页，完整参考仅37+3+2页；不能将这些分数称为全167页真实准确率。现有基线的待审和已知问题均保留。</p>
<h2>同范围费用与质量</h2><p>绿色行表示现有完整回归门槛通过；其余均未成为完整替代路线。低价组件费用不能当作可交付完整任务费用。纯本地API为0，算力与人工费用未知。无结构分区的本地纯文字比较仅为探索性对照。</p><div class="scroll"><table><thead><tr>'''
    page += "".join("<th>" + html.escape(x) + "</th>" for x in heads) + "</tr></thead><tbody>" + "".join(table) + "</tbody></table></div>"
    page = page.replace("¥56.32 / ¥60", "¥" + budget["maximum_accounted_research_liability_CNY"] + " / ¥60").replace("保守剩余¥3.68", "保守剩余¥" + budget["remaining_conservative_cap_CNY"])
    page += '<h2>参考集分别看</h2><p>每格为读出率 / CER；按字符加权。CER包含漏字、替换和多字，不能用1-CER代替读出率。</p><div class="scroll"><table><tr><th>路线</th><th>旧37页</th><th>开发3页</th><th>此前保留2页</th></tr>' + "".join(scope_table) + "</table></div>"
    page += '<h2>费用、限制与接入</h2><pre>' + html.escape("\n".join(lines[lines.index("费用与预算"):])) + '</pre><footer><a href="综合对比数据.json">机器可读完整数据与证据引用</a> · <a href="综合对比报告.txt">纯文字报告</a> · <a href="交接说明.txt">交接说明</a></footer></main></html>'
    (OUT / "综合对比报告.html").write_text(page, encoding="utf-8")
    print(json.dumps({"routes": len(routes), "report": str(OUT / "综合对比报告.html"), "new_API_calls": 0}, ensure_ascii=False))


if __name__ == "__main__":
    run()
