# 原生provider 0.2

本模块由已冻结staging逐字节迁入。依赖当前环境的PyMuPDF、Pillow、jsonschema，且自带 `schemas/intermediate.schema.json`。运行时代码不导入历史实验包、旧适配包或其他生产模块；没有云客户端、密钥读取或付费调用。

## 保守路由

```python
from ocr_suite.native import plan_native_files

plan = plan_native_files(manifest_path)  # 默认conservative
native_file_ids = plan["native_file_ids"]
native_page_ids = plan["native_page_ids"]
ocr_page_ids = plan["ocr_page_ids"]
```

只有同一原文件的全部**配置清单页**均通过源结构gate和当前profile，才允许整文件native派发。混合文件全部回退OCR，不因部分页面原生可读就直接减少B整文档计费。未纳入清单的原PDF页面不在该方案已验证范围。

默认 `conservative` 在原结构gate基础上增加源Unicode脚本风险条件：原生PDF正文出现CYRILLIC字母家族时，该文件全部配置页回退OCR并标记待核。该条件是本轮源码点审计后新增的一般化审慎策略，尚无新的独立盲测证明；它不声称俄文或西里尔字符本身错误，也不会定向改字。文件名、页ID和某个具体字符都没有例外。

现有167页材料的默认whole-file结果只有F06的1页。F04/F05是混合文件，仍全部OCR；F102的源Cyrillic触发整文件回退。其他源脚本风险标记保留待核。

可选模式须显式声明：

```python
plan = plan_native_files(manifest_path, profile="source_adjudicated_review")
```

该profile保留原结构gate，不抹去脚本风险或待核标记，不自动形成业务批准。现有材料额外放行F102配置的2页，仅用于已核源文件Unicode的可选审阅模式。

## 原生观测与交接

```python
from ocr_suite.native import recognize_native_page, export_native_handoff

native = recognize_native_page(native_pdf, original_pdf_page,
                               expected_pdf_sha256=pdf_sha256)
export_native_handoff(manifest_paths, plan["native_page_ids"], out_dir,
                       expected_source_records=frozen_source_records,
                       poppler_renderer=explicit_poppler_executable)
```

单页adapter只给源结构资格和原生观测，不能单独授权免除整文件费用。收费派发必须使用planner的whole-file集合，并在省掉原请求前完成源渲染/结构交接验证。

原生导出只读原文件、原PDF或记录的Office转换PDF及原图，不接收云B文字/几何/印章。它保留实际native word、glyph及cell的pt框和原Unicode，置信度未知则不伪造。原文件页、native执行PDF页和上游prepared清单局部页分开记录，Office页号属于记录的转换PDF。

输出 `native_index.json` 和标准库 `native_reader.py`。读取器同时提供 `iter_native_pages` 和兼容别名 `iter_round3_pages`；index.reader.iterator明确为 `iter_native_pages`。所有记录仍未人工核准、业务项目未绑定，最终标书/证明页码为空。

Office旧原图使用Poppler生成，可能与PyMuPDF抗锯齿像素不同，因此需要显式Poppler路径进行原图逐像素验证。已有验证的F102两页可由PyMuPDF核验。原图不会被覆盖或修补。

## 混合OCR与native的最小接入

1. 在付费调用及主OCR派发前生成source-only plan。根据 `native_file_ids` 删除其整文件请求；其余请求集合不变，再按提交字节SHA、端点和完整参数去重计费。若原图/结构验证失败，保留失败证据并完整回退相应文件，不能先认领节省。
2. 生成两份互斥输入视图：OCR视图仅保留 `ocr_page_ids` 对应文件；native视图使用 `native_page_ids`。不能先运行全量付费OCR后替换文本，再声称那些调用未发生。默认F06是完整独立文件，可移除其整个segment，无需改变其他文件的原页上下文。
3. 当前suite总index本身可指向不同的便携读取器/index。将剩余OCR的round3-reader/index和native-reader/index分别列为不同cohort，填写真实page_count。native-reader有 `iter_round3_pages` 别名，现有suite外层读取器可调用。不要保留旧143页OCRcohort后再追加同一F06 native页，否则重复page_id检查应失败。
4. 原生record的原文件SHA、原页、native执行源、prepared局部页、最终文字及原生word/cell均来自真实源PDF。总文本/表格统计应由读取器重算，覆盖范围维持配置的167页。
5. evidence组装需要显式provider分支。现有OCR evidence读取器假设core含 `handoff`、`raw_layout_evidence` 和已存在B文档；不能直接把native_index当成这些数据，也不能伪造 `raw_B_block`、B回执或B置信度。native core扩展为 `native_handoff`，实际观测位于 `native_observations`，布局位于core.blocks/table。建议生成独立 `native_word`、`native_glyph`、`native_table`、`native_cell` 节点，并保留provider、native PDF SHA、原生pt坐标及未知概率。需要表格查询时显式支持native cell，不将其标成B结果。
6. native可提供真实的原生质量视图：display/complete均为源原生文字、operations为空、provenance标明native源、confidence未知。不能把它包装成未发生的OCR或直接复用付费B/A观测。

同一基线单独采用F06 whole-file native可省0.13元；与ROI/cheap-A门控组合后必须重新核算最终请求键集合，重叠请求不能重复减费。F06+F102的可选源仲裁profile单独最多省0.36元，不代表默认方案已经省了该金额。本地计算、渲染及复核成本仍未知。

本目录不改主pipeline、bundle、reader或evidence的控制逻辑，这些混合接入改造由主任务负责。安装包需在package-data中包含 `native/schemas/*.json`，否则独立安装后的schema不可用。

## 验证与冻结

`migration_validation.json` 保存正式模块的通用与真实材料检查：不同Cyrillic字母的源PDF、文件名无例外、混合文件整回退、源SHA/重复ID拒绝、隔离导入、7页冻结预测一致、原生schema/像素核验及suite iterator别名读回。原视觉严格成绩、附加源文件仲裁和人工金标0的边界均保持。

`MIGRATION_MANIFEST.json` 绑定本目录运行代码、schema与staging冻结版本。代码冻结后不再修改，未经重新测试不应扩大默认profile范围。
