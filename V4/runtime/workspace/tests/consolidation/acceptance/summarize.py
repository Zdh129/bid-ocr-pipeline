"""Build an equal-scope historical review from independent acceptance outputs."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ACCEPTANCE = ROOT / "test_run/consolidation_20261125/acceptance"
R2 = ROOT / "test_run/v2_round2"
R3 = ROOT / "test_run/v2_round3"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def imported(path, label):
    spec = importlib.util.spec_from_file_location(label, path)
    module = importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def write_new(path, value):
    with Path(path).open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)


def summarize():
    quality = load(ACCEPTANCE / "quality_v2/scores.json")
    cost = load(ACCEPTANCE / "cost_v1.json")
    boundary = load(ACCEPTANCE / "boundary_v1.json")
    assert quality["all167_page_objects_exact_accepted_r3"] and boundary["status"] == "passed" and cost["status"] == "passed"
    prior = imported(ROOT / "tests/consolidation/acceptance/cost.py", "independent_cost_functions")
    sources = set()
    original = load(ROOT / "test_run/predictions/V2.1.json")["pages"]
    r1_folder = ROOT / "test_run/v2_candidate_run"
    r1_report_path = r1_folder / "run_report.json"
    r1 = load(r1_report_path)
    r1_pred = load(r1_folder / "prediction.json")["pages"]
    assert original == r1_pred
    kept = {rid for report in r1["reports"] for rid in report["retained_U_task_ids"]}
    original_plan = load(ROOT / "test_run/request_plan.json")["requests"]
    original_supp = load(ROOT / "test_run/supplemental_full/api/request_plan.json")["requests"]
    r1_rows = [r for r in original_plan if r["endpoint"] != "docparser_unlimited" or r["request_id"] in kept] + original_supp
    r1_cost = prior.cost(r1_rows)
    assert r1_cost["with_global_exact_cache_fen"] == 3190 and r1_cost["without_global_exact_cache_fen"] == 3314
    r2_original_path = R2 / "integration_combined/prediction.json"
    r2_external_path = R2 / "new_materials/integration_combined/prediction.json"
    assert load(r2_original_path)["pages"] == original
    assert load(r2_external_path)["pages"] == load(R2 / "new_materials/baseline/V2.1.json")["pages"]
    for cohort, directory in {"original": R2 / "integration_combined", "external": R2 / "new_materials/integration_combined"}.items():
        assert load(directory / "request_schedule.json")["request_key_sha256s"] == load(R3 / f"integrated_{cohort}/request_schedule.json")["request_key_sha256s"]
        sources.update(directory / name for name in ("prediction.json", "request_schedule.json", "run_report.json"))
    sources.update([r1_report_path, r1_folder / "prediction.json", ROOT / "v2_candidate/README.md", R2 / "delivery/summary.json", R3 / "delivery/summary.json"])
    def row(stage, objects_equal, fees, component):
        return {"stage": stage, "same143_source_pages": True, "old37_readout": quality["cohorts"]["original"]["aggregate"]["body_and_tables"]["candidate"]["readout"],
                "old37_CER": quality["cohorts"]["original"]["aggregate"]["body_and_tables"]["candidate"]["CER"],
                "objects_equal_original_V2": objects_equal, "API_cold_without_exact_cache_CNY": fees[0], "API_cold_with_exact_cache_CNY": fees[1], "incremental_components": component}
    history143 = [row("原V2", True, (33.46, 32.22), "冻结修复V2完整路线"),
                  row("R1保守调度", True, (33.14,31.90), "精确缓存+预U必要条件门控，保留原完整任务127页"),
                  row("R2整合", True, (30.80,29.56), "升序准备子集U42页+双消费者补读门控+表格来源链"),
                  row("R3整合", False, (30.80,29.56), "证书B/E保护+受证据约束的表格顺序；原143页中4页改变"),
                  row("本次ocr_suite统一包", False, (30.80,29.56), "迁移为独立模块及统一CLI；167页对象完全重现R3")]
    matrix = {"frozen_utc": datetime.now(timezone.utc).isoformat(), "history143": history143,
              "external12": {"original_V2": {"API_CNY":2.44,"development3":quality["cohorts"]["external"]["aggregate"]["body_and_tables"]["baseline"]},
                             "R1": "not_tested_do_not_impute",
                             "R2": {"API_CNY":2.14,"development3":quality["cohorts"]["external"]["aggregate"]["body_and_tables"]["baseline"]},
                             "R3": {"API_CNY":2.14,"development3":quality["cohorts"]["external"]["aggregate"]["body_and_tables"]["accepted_r3"]},
                             "consolidated": {"API_CNY":2.14,"development3":quality["cohorts"]["external"]["aggregate"]["body_and_tables"]["candidate"]}},
              "holdout12_from_R3": {"original_V2": {"API_CNY":2.65,"complete2":quality["cohorts"]["holdout"]["aggregate"]["body_and_tables"]["baseline"]},
                                    "R1": "not_tested_do_not_impute", "R2":"not_tested_do_not_impute",
                                    "R3": {"API_CNY":2.45,"complete2":quality["cohorts"]["holdout"]["aggregate"]["body_and_tables"]["accepted_r3"]},
                                    "consolidated": {"API_CNY":2.45,"complete2":quality["cohorts"]["holdout"]["aggregate"]["body_and_tables"]["candidate"]}},
              "full167": {"original_V2_API_exact_cache_CNY":37.31,"R3_API_exact_cache_CNY":34.15,"consolidated_API_exact_cache_CNY":34.15,
                          "same_cache_saving_CNY":3.16,"same_cache_saving_fraction":316/3731,"new_API_spend_this_consolidation_CNY":0},
              "R1_recomputed_cost": r1_cost,
              "supplemental_history_sources_sha256": {str(p):sha(p) for p in sorted(sources)},
              "supplemental_sources_scope": "Historical descriptive review collected after consolidation candidate runs; not new blind evidence or routing inputs",
              "scope": "Each comparison stays within its original source pages and output mode. Do not combine sample percentages into an overall167-page accuracy; do not treat task-mode fields or successful VLM pages as complete full-text results."}
    write_new(ACCEPTANCE / "historical_matrix.json", matrix)
    ledger = cost["ledger"]
    summary = {"status":"passed", "quality": {"all167_exact_R3":True,"all167_seal_exact_R3":True,"per_page_CER_regressions":quality["per_page_regressions"],
               "old37":quality["cohorts"]["original"]["aggregate"]["body_and_tables"]["candidate"],
               "development3":quality["cohorts"]["external"]["aggregate"]["body_and_tables"]["candidate"],
               "prior_R3_holdout2_reused":quality["cohorts"]["holdout"]["aggregate"]["body_and_tables"]["candidate"],"human_gold_pages":0,"new_blind_test":False},
               "cold_API_CNY":{"original_V2_exact_cache":37.31,"consolidated_exact_cache":34.15,"savings":3.16},
               "submitted_byte_files_verified":cost["submitted_byte_files_verified"],"request_identity_comparisons":cost["request_identity_comparisons_with_stable_package"],
               "new_paid_calls":0,"ledger_unchanged":True,"ledger":ledger,
               "stable_python_files":boundary["stable_python_files"],"historical_code_dependencies_found":boundary["findings"],
               "source_freeze":"input_freeze.json", "quality_report":"quality_v2/scores.json","cost_report":"cost_v1.json","boundary_report":"boundary_v1.json","historical_matrix":"historical_matrix.json",
               "human_readable":"REPORT.md"}
    write_new(ACCEPTANCE / "summary.json", summary)
    body = """# 多轮整合独立验收

本次稳定包重新执行167页，最终页面对象及印章文字逐页完全重现已验收R3。整合未引入新的识别改进或测得回退；验证的是功能合并及入口迁移后的等价性。174项旧输入在候选出现前冻结，原V2的66项源文件/配置及此前预测、参照和费用账本均保持原SHA。

## 同一原143页的历轮结果

| 阶段 | 无全局精确缓存API冷价 | 有精确缓存API冷价 | 原37页读出率/CER | 新增并入 |
|---|---:|---:|---:|---|
| 原V2 | ¥33.46 | ¥32.22 | 96.18% / 5.66% | 冻结完整路线 |
| R1保守调度 | ¥33.14 | ¥31.90 | 96.18% / 5.66% | 预U必要条件及精确缓存，保留原任务127页 |
| R2整合 | ¥30.80 | ¥29.56 | 96.18% / 5.66% | 升序U子集42页、双消费者补读门控、表格来源链 |
| R3整合 | ¥30.80 | ¥29.56 | 96.18% / 5.66% | 证书保护、源单元格顺序、证据与版本等 |
| 本次ocr_suite | ¥30.80 | ¥29.56 | 96.18% / 5.66% | 稳定模块、统一CLI及完整回归 |

R1成本已按真实保留请求重新计算；R1/R2原143页完整对象与V2相同。R3原143页中4页改变，这4页不在旧37页完整参照内，不能用旧37页分数证明它们的全页准确率。它们已有事后模型字段检查，仍未人工核准。

## 另外两批材料分别比较

| 材料及评分范围 | 原V2 | R2 | R3 | 本次整合 |
|---|---:|---:|---:|---:|
| 外部12页的全文API冷价 | ¥2.44 | ¥2.14 | ¥2.14 | ¥2.14 |
| 其中开发3页2020字读出率/CER | 80.10% / 20.99% | 80.10% / 20.99% | 94.90% / 6.44% | 94.90% / 6.44% |
| R3新增12页的全文API冷价 | ¥2.65 | 未测试 | ¥2.45 | ¥2.45 |
| 其中完整2页911字读出率/CER | 64.22% / 35.78% | 未测试 | 87.82% / 15.48% | 87.82% / 15.48% |

R1未测试这两批材料。R3原新留出12文件与前批源SHA无交集，但本次复用了这些参照，只是回归，并没有新增盲测。N08参照不完整，继续排除整页CER；原页两个冲突型号须同时保留。人工金标为0；各样本率不能推广为全部167页准确率。

## 严格费用与代码边界

同167页、同精确缓存口径，原V2冷API标价¥37.31，R3和本次均为¥34.15，节省¥3.16（8.47%）。不使用全局精确缓存时是¥38.55与¥35.39，不能将缓存收益重复算入路由。价格沿用冻结测试单价，非本日实时价格或已核对的账户账单；本地计算、硬件、电费和人工复核金额仍未知。

独立实际核对808个提交图像/PDF文件的字节SHA，并对820个请求描述比较完整端点/参数/字节身份；所有保留请求键和已验证R3相同。标准解析及U按真实完整任务页数计费，实际选中请求均有成功回执。账本保持字节一致，本次新增收费调用0；累计成功标价¥38.65、旧未决¥0.01、上限¥50、剩余可用¥11.34。

稳定包27个Python文件的AST直接导入和模块/脚本字面量扫描未发现依赖历史实验包。新流程仍显式依赖冻结原仓库规则及已准备输入；每批运行记录的代码和输入SHA均已复核。

## 模式边界与保留问题

全文默认保留已验收门控和R3质量保护。轻量本地OCR仅用于索引/分歧核查；任务模式只交声明字段，不能替代全文输出；B几何混合、完整本地VL和原生直读仍按各自实验限制保留。完整VL成功页分数不能隐去6目标中2页失败。逆序U、单次A以及未经独立验证的原生旁路不进入默认全文路线。

F09的EPSILON/BPSILON既有错字及N08真实型号冲突保留为待核问题。表格的未知对齐、缺失概率、项目未绑定状态与最终标书页码空值继续保持。交接格式与JSON消费反查不等于完整标书DOCX/PDF的V8验收，最终业务绑定、参数配对及整本验收仍需生成侧完成。

复核脚本位于tests/consolidation/acceptance；机器结果见summary.json、quality_v2/scores.json、cost_v1.json、boundary_v1.json及historical_matrix.json。
"""
    with (ACCEPTANCE / "REPORT.md").open("x", encoding="utf-8") as stream:
        stream.write(body)
    print(json.dumps({"status":summary["status"],"new_paid_calls":0,"old143_R1_exact_CNY":r1_cost["with_global_exact_cache_fen"]/100,"summary":str(ACCEPTANCE/"summary.json")},ensure_ascii=False))


if __name__ == "__main__":
    summarize()
