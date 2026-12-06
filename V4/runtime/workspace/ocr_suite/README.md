# 多轮整合识别套件 1.2

当前推荐配置为 `configs/ocr_suite_167_round6.json`，仍以冻结 V2 规则为基础。
同一批 48 份文件、167 页、相同 API 单价和完整输出范围，冷启动 API 模型费用从 **¥33.67 降至 ¥19.93（下降 40.8%）**。
335 个实际成功请求身份均核验了提交文件、完整参数及回执；整张拼图和单图回退均计费，不扣免费额度、套餐或历史热缓存。

```sh
.venv/bin/python -B -m ocr_suite run \
  --config configs/ocr_suite_167_round6.json \
  --output test_run/ocr_suite_1_2_fresh_run

.venv/bin/python -B -m ocr_suite validate \
  --index test_run/ocr_suite_1_2_fresh_run/bundle/suite_index.json
```

1.2 要求全新输出目录，不接受 `--resume`。旧的无 `recognition_policy` 配置继续走原 1.1 流程，费用及行为不能与 1.2 配置混用。
运行使用显式配置的源材料、冻结请求计划、成功 API 回执和本地模型；不会隐式在线采集或自动重发请求。代码包包含运行规则，数据和本地模型环境是外部依赖。

新版保留全页 P2 主识别、B 结构和必要 U，用实际来源守门的补读/竖排拼图减少调用；原图主识别按本次结果动态补偿，之后才按旋转和文字缺口判断原图补读。
本样本实际触发 35 页原图主识别及 2 页原图补读。P2 派生坐标视图不算第二次原图 OCR；未消费的二维码逻辑单元可能仍随完整拼图提交，不按 tile 虚减费用。

| 同167页的阶段 | 1.1 API费用 | 1.2 API费用 |
|---|---:|---:|
| B/U 文档解析 | ¥9.33 | ¥9.33 |
| 主识别 | ¥12.22 | ¥8.08 |
| 覆盖补读 | ¥7.16 | ¥1.56 |
| 二次重读 | ¥1.28 | ¥0.68 |
| 竖排识别 | ¥3.68 | ¥0.28 |
| 合计 | ¥33.67 | ¥19.93 |

旧37页模型银标回归：读出率 96.2025%，CER 5.6144%；开发3页及此前留出2页维持原分数，参照页逐页无退步、关键字段无新增丢失、167页印章一致。
这不是全167页人工准确率；人工金标仍为0。二维码仍有少量误识别字，手写姓名也保持未人工核准状态，详见本轮源图核验报告。

完整公开入口已独立执行167页，保留12页全新本地CPU复核、原图、表格、来源和未知/未校准概率说明；证据库17,900节点、31,596边。
纯标准库搬迁读取和生成侧只读格式校验通过。所有业务数据仍待人工核准，最终标书和证明页码未生成。
本地复核比较源为已付费 P2 的坐标派生视图，不借用取消调用的旧原图 OCR，不自动更正文。

¥19.93 是冻结单价下同样本的冷 API 费用模型；账户账单未核对，本地算力和人工成本未知。同样本构成每千页线性折算约 ¥119.34，不是其他材料的报价。
累计研究账本为成功请求 ¥47.23、预留 ¥0.02，合计 ¥47.25，未超过 ¥50 上限。F06 原生提取节省未计入本次费用。
原1.1源代码及配置保存在 `test_run/v2_cost_round6/production_snapshot_1_1`；冻结 V2 的66文件未修改。

## 1.1历史说明（仅用于复现旧配置）

将前三轮已通过的调度、识别质量保护及证据交接移入一个独立软件包。默认运行不再导入 `v2_candidate`、`v2_integrated`、`v2_next` 或 `experiments`。冻结 V2 原规则仍是显式、按 66 文件 SHA 校验的运行依赖，以保留已验证识别行为。

## 本轮降低成本

1.1 默认配置是 `configs/ocr_suite_167_round4.json`，`retry_mode=bounded`。在原有 F1/S6 消费者门控上，增加整页“不可能改变输出”的补读判断：实际第一个 F1 目标在冻结规则的相似度阈值以下，或源窗口已与 P2 一致且有效概率上界使 R-b 无法采用；同时排除所有 S6 竖排消费者。只有同页每个单元都可证明不变，才跳过整个拼图请求；保留拼图的输入、原规则和映射不变。

该证明绑定原 `reread.apply` 文件 SHA 及阈值；有界概率分支明确依赖百度 average 为有限 [0,1] 概率的接口约定，未知或不受支持的 P2 概率保留补读。它不是任意未来材料的人工准确率保证。1.1 保留 `verified` / `full` 回退策略，旧1.0配置仍显式使用 `verified`；不要把内部证明算法修订名 v3 误认为 GitHub 的 V3 路线。

冻结候选的全167页已实际重放：12个完整高精度补读请求可省，页面对象及印章与1.0逐对象一致。API冷价 **¥34.15→¥33.67（-1.41%）**；同一批167页原V2为¥37.31，累计下降9.76%。保留成本包括精确缓存、整文件B、49页U及全部必要补充调用。每千页同分布折算¥201.62；这不是报价，也不含本地计算和人工。

本轮以同一¥50上限账本新增610次成功通用OCR调用，按冻结单价¥6.10；1次限流失败未重发。累计成功标价¥44.75，另保守预留¥0.02，最大暴露¥44.77；未核账户发票。主流程离线复核不再次付费。低价OCR直接替代、多种高置信探测后兜底、放宽P2、像素缓存等实验均有保留报告；出现回退、未计分变化或成本增加的方案不进入默认主输出。

`native` 是另一个可选源文件直读模块，提供真实原生word/glyph/cell、源Unicode和未知概率，单独交接，不默认混入OCR证据图。保守profile当前仅F06整文件1页可旁路，单独少¥0.13；这笔节省**未计入**默认¥33.67。F102存在视觉转写与源Unicode分歧，保留OCR并待核；显式源仲裁profile仅作可选审阅。混合文件不得按部分页虚减B整文件费用。详见 `native/README.md`。

```sh
.venv/bin/python -B -m ocr_suite native-plan --manifest /材料/page_manifest.json --out /新目录/native_plan.json
.venv/bin/python -B -m ocr_suite native-export --plan /新目录/native_plan.json --out /新目录/native_handoff --poppler-renderer /实际路径/pdftoppm
```

正式1.1已通过公共CLI完整执行167页、48源文件，三批均与1.0逐对象及印章一致；重新导出、执行12页本地辅助OCR、构建证据22,070节点/39,752边。独立目录只保留新包与冻结源，公开CLI非resume重跑12页成功；另一份167页交接物理搬迁后以 `-I -S` 纯标准库读回，源页/文字/印章一致。10项证明正反例、3项读取负例及生成侧只读schema167份均通过，0错误/0警告。原生公共CLI独立导出F06一页亦通过，不改变默认正文。

本轮机器报告：`test_run/v2_cost_round4/final_audit/`；正式1.1完整运行和交接：`test_run/v2_cost_round4/integrated_1_1/`。原1.0代码、配置、参照、输出保留，原规则66文件未修改；1.1导出契约继续使用兼容的1.0 schema。

## 统一运行

在现有工作区和已准备输入下，用新输出目录完整运行：

```sh
.venv/bin/python -B -m ocr_suite run \
  --config configs/ocr_suite_167_round4.json \
  --output test_run/ocr_suite_replay_20261125
```

配置包含三批 manifest/contract、实际请求计划、同一本累计账本、原规则根目录和可选本地模型路径。相对路径以配置内 `workspace_root` 为基准，支持替换。已成功但尚未组装完成的识别阶段可显式加 `--resume`，只有代码、配置、输入、预测及执行 contract 的 SHA 均一致才复用；完成的整包须改用新输出目录。入口没有隐式在线识别或自动重发未决请求。

准备 U 任务、校验整包及查询证据也通过同一入口：

```sh
.venv/bin/python -B -m ocr_suite prepare-u --help
.venv/bin/python -B -m ocr_suite validate \
  --index test_run/consolidation_20261125/runs/suite_index.json
.venv/bin/python -B -m ocr_suite query --store /证据库目录 --tasks /任务JSON路径
```

Python 包可通过项目根 `pyproject.toml` 安装；当前验证使用现有 Python 3.12 环境。代码包包含冻结原规则，模型权重和单独本地模型环境留作显式外部依赖，未打入代码包。

## 已并入模块

- `core`：冻结规则调用、提交字节/端点/完整参数的精确缓存、成功回执校验、预 U 门控、升序 U 子集及输入图像等价核验。
- `rules`：F1/S6 双消费者区域补读门控、证书合法信息保护、源单元格约束的表格阅读顺序。coverage 与必要竖排识别继续保留。
- `export`：正文、印章、原始观测、单元格、规范化原图、原文件 SHA、原页/执行页分别交接，包含表格来源链和可逆质量视图。
- `evidence`：证据图、版本资产、明确来源的任务查询、冲突/缺口、原页附件引用、展示操作回滚、生成值反查。
- `local`、`demand`、`audit`：显式配置的轻量本地 OCR 辅助索引/差异核查，任务模式筛选，独立于置信度的固定源文件复核队列。

本地 OCR 不自动改写主正文。完整视觉模型、B 几何混合、原生提取、单次 A 和 U 倒序等此前实验结果保留在历史报告，未作为默认全文替换。任务模式给出字段范围与完整请求闭包，其费用不能当作相同质量的全文费用。

## 1.0验收留档（升级前）

167 页、48 个源文件以新模块实际重跑，全部页面对象、印章、保留费用请求键与已验收 R3 一致。之后统一 CLI 对已重跑的三批识别阶段进行哈希验证恢复，重新执行来源追踪、导出、12 页本地 OCR、证据组装。另在只有新包和冻结原规则的隔离目录中，通过公共 CLI 非 resume 完整执行 12 页，禁止历史包导入，结果一致。

| 既有参照范围 | 整合读出率 | 字符错误率 CER | 与 R3 比较 |
|---|---:|---:|---|
| 原 37 页、19,539 字 | 96.18% | 5.66% | 一致 |
| 开发 3 页、2,020 字 | 94.90% | 6.44% | 一致 |
| 上轮留出完整 2 页、911 字 | 87.82% | 15.48% | 一致 |

这是复用既有模型参照的回归，不是本轮新增盲测；人工金标为 0，不能把局部指标推广到全部 167 页。N08 参照不完整，仍排除整页 CER；其两个冲突型号保留供业务核准。F09 的 EPSILON/BPSILON 既有错字仍为待核问题。

同一原 143 页、有精确缓存的全文 API 冷价：原 V2 ¥32.22 → R1 ¥31.90 → R2/R3/本次 ¥29.56。三批共 167 页同缓存口径为原 V2 ¥37.31 → 本次 ¥34.15，节省 8.47%。价格沿用冻结测试单价，未扣免费/套餐，也未核对账户发票；本地计算、电费、硬件和人工复核成本未知。本轮新增收费 API 调用 0，累计账本未改：成功标价 ¥38.65，旧未决 ¥0.01，累计上限 ¥50。

独立核验了 808 个提交文件的真实字节 SHA、820 个请求身份；新运行派生的 100 对回执/trace 引用亦读取两侧载荷并核验真实 SHA。规则组件 13 项、证据 51 项、表格来源 8 项，以及导出、整合和隔离测试均有独立报告；重叠检查不合计为独立样本。生成侧只读校验 167 页，0 错误/0 警告。

## 生成侧读取一个整包

1.1默认输出根目录：`test_run/v2_cost_round4/integrated_1_1/runs/`；1.0留档：`test_run/consolidation_20261125/runs/`。统一读取：

```python
from ocr_suite.reader import iter_pages

for page in iter_pages(".../runs/suite_index.json"):
    text = page["final_text"]
    source_file = page["original_source"]["file"]
    original_page = page["source_page"]["source_page_number"]
    execution_page = page["execution_source_page"]["source_page_number"]
    exact_tables = page["tables"]
    derived_tables = page["derived_tables"]
    unresolved = page["unresolved_table_mappings"]
    attachment = page["original_page_attachment"]
```

整包自带标准库便携读取器 `suite_reader.py`，同样可导入 `iter_pages`，不需要安装 OCR 依赖。`final_text.jsonl` 是精简正文视图，完整单元格及证据应从读取器取得。根 index 对每批 index/读取器做 SHA 绑定，拒绝路径越界、重复页和未明确绑定的业务项目。

结构映射分 47 个源文本严格匹配、4 个规则派生覆盖、11 个仅来源 ID 可追溯但单元格对应未验证的表格。未知框/概率不伪造。原材料页码与最终标书页码分开；业务项目仍未绑定，所有输出待人工/业务核准。生成侧须显式接入读取器，再完成最终参数配对、证明页码和完整 DOCX/PDF 验收。

## 输入与交付边界

已验证的是配置清单中的全部 167 页，抽页文件仍保留真实原页映射；不能解释为原目录所有原文件全部页面已识别。ZIP/Office/PDF 准备与在线采集仍是上游阶段，需要现有缓存布局和计划。未知计费状态不自动重发；新增在线识别继续由同一预算采集器负责。

完整数据交接包包含 167 页文字、结构、原图及便携读取器，可在新目录读取。原 PDF 和原始接口回执的绝对路径保留为追溯引用，跨机器做完整原始证据复核还须同步对应原文件/缓存。数据包未绑定业务项目。

独立中文报告与历轮同范围表：`test_run/consolidation_20261125/acceptance/REPORT.md`、`historical_matrix.json`。机器验收入口：`runs/suite_report.json`、`acceptance/{summary,quality_v2/scores,cost_v1,boundary_v1,reproducibility_scope}.json`、`export/new_export_acceptance.json`、`standalone/report.json`、`integration/checks_report.json`。
