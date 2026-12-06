# 统一交接导出

公开入口：

```python
from ocr_suite.export import export_handoff, iter_pages

export_handoff(
    prediction_path, manifest_path, execution_contract_path,
    output_dir, intermediate_root,
    source_root=frozen_repository,
    source_extraction_path=extraction_evidence_or_none,
    quality_mode="both",
)
for page in iter_pages(output_dir / "round3_index.json"):
    text = page["final_text"]
    original_file = page["original_source"]["file"]
    original_page = page["source_page"]["source_page_number"]
    execution_page = page["execution_source_page"]["source_page_number"]
```

目录仍使用 `round3_index.json` 和 `round3_reader.py`，以兼容上一轮读取接口。目录里的便携读取器只需 Python 标准库；正文、表格、规范化原图和已存储观测可以随目录重定位读取。原 PDF、原始响应及冻结规则的路径保留为原始来源引用，跨机器完整复核这些输入仍需同步相应文件。

`source_text_exact`、`rule_derived_cell_overlay`、`source_id_only_cell_mapping_unverified` 三类表格映射分别保留。未知的最终概率、无法证明的单元格对应与最终标书页码保持未知。便携读取器验证内容哈希，并检验展示文字与源 SHA；重算外层哈希也不能把另一源的展示结果接入。

`quality_views` 单独存证书清理前视图、原删除提案、实际操作及可选本地核查信息，`final_text` 保持识别主输出。附图引用指向原页证据，`final_bid_page_number` 和 `proof_page_number` 等待生成侧最终排版。

`expected_project_key` 会要求已经显式确认的业务项目绑定。默认测试输出仍为未绑定、未人工核准；组件测试用的 `fixture_*` 项目不代表业务确认。

实现来自前几轮通过的导出和表格来源模块。运行时只依赖 `ocr_suite` 和冻结识别规则，历史实验模块仅作为测试数据及迁移出处。`generation_reader.module` 元数据更新为 `ocr_suite.export.base`，对应复制后的交接索引 schema 同步更新；生成侧核心中间格式不变。
