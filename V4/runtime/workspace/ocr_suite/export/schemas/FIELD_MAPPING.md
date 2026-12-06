# 识别到标书生成的字段映射（候选契约 1.1.0）

输入为真实材料测试集，默认 `sample_test_corpus / test_corpus_unbound`。不同资料项目与生成项目之间没有已确认绑定，禁止根据企业名称或相似文件名自动接入正式项目。下面的 `alignment_verified` 仅指确定性的文字与源表格结构对应；所有内容的 `human_review_status` 仍是 `unreviewed`。

| 生成侧需求 | 全量交接字段 | 来源及限制 |
| --- | --- | --- |
| 原文件标识 | `handoff.source.source_id / file_id / archive_relative_path / original_file.sha256` | 压缩包 SHA、文件 ID、原文件 SHA 组合稳定标识，26 份原文件逐份校验；不按名称绑定项目 |
| 原材料页码 | `handoff.source_page.source_page_id / source_page_number` | 143 个原 `Fxx_Pxxx` 标识；页码从 1 开始，摘页不重编号 |
| Word 转换页码依据 | `source_page.page_basis / render_pdf / render_pdf_page_number / conversion_environment_refs` | Office 页码只对应指定转换 PDF；保留该 PDF SHA 和字体/转换脚本/运行环境 SHA。不是 Word 原生固定页码 |
| 识别最终文字 | `handoff.final_output.text / sections / seal_text`；`corpus.jsonl.final_text / sections / seal_text` | 从候选预测逐字符保留，正文中不混入印章文字；`seal_text` 单列。最终正文不由原 B 文本代替 |
| 最终表格结构 | `handoff.final_output.tables[]`；corpus `tables[]` | 优先候选真正的 `postprocess_document.json`，再检查原 B。需唯一表格按行列序列化后与最终 section 的非空白 Unicode 字符完全相同；保留真实 row/col/rowspan/colspan/text/bbox。`cell_text_alignment.final_text_spans` 为最终 section 的 Unicode 字符索引半开区间 |
| 无法对应的表格 | `final_output.unverified_table_sections[]` 与 `raw_layout_evidence.tables[]` | 最终文字保留；原 B 表格独立 `not_verified / needs_review`，不得当最终已核准单元格。不能根据相近文字猜 cell |
| 页面图片引用 | `assets[]`；`handoff.canonical_image`；corpus `canonical_image` | SHA 命名 assets 去重一次存储。页面 JSON 的 `assets.path` 相对页面 JSON；`canonical_image.path` 相对交接根目录。阅读适配器还返回绝对路径 |
| 坐标 | `ocr_observations.words[].bbox_px / chars[].bbox_px`；table `bbox`、cell `bbox` | A 为 canonical 原页栅格像素；表格为来源文档声明单位。final section 没有真实融合 bbox，保留 null；不拿整页框冒充文字框 |
| 置信度 | `ocr_observations.words[].probability / confidence`、char 对应字段 | 仅存在于真实 A 原响应时提供。最终融合 `confidence=null`；原 B 常量独立 `legacy_adapter_confidence`，并标记 `legacy_intermediate_constant_not_api_probability` |
| 区域与竖排补读 | `handoff.supplemental_evidence[]` | 原 reread、融合允许的 reread、vertical 原文件 SHA、本页每个 `source_unit` 原样保留；box_px 是原页栅格、center_pt 是原页 pt。补读 `pr` 是存在的 API 词平均概率的均值，缺失为 null；竖排历史 `prob` 可对缺失补 0，只存 `legacy_reported_probability`，规范 confidence=null，不冒充真实单字概率；不宣称与最终 section 对齐 |
| 成品目录与证明页码 | `handoff.generation_pagination.final_*_page_number` | 全部 null，待最终 DOCX/PDF 分页后由生成侧回填，绝不把原页码当成成品页码 |

原始 PNG 没有 DPI 元信息，因此其扩展 `raster_dpi=null`。为兼容既有 core schema 的必填正数 `original_dpi`，核心资产保留既有派生 PDF 的坐标基准 DPI，同时在 `dpi_basis` 和 README 中明确说明它不是原图物理 DPI。

## C 线接入方式

现有生成侧 `consume_ocr_samples_r2.py` 只消费 core `blocks`；核心 schema 强制所有 block 带非空 bbox。候选最终融合正文没有真实对应 bbox，所以 core 只放可证明的整页图证据，不能为满足 schema 捏造段落框。C 线必须显式导入我们提供的读取适配器，或者逐行读取 `corpus.jsonl`。已经将全部 143 页最终文字真实导出到 corpus，核心 block 是否有文字不再影响取数。

```python
from ocr_suite.export.base import iter_handoff_pages

for page in iter_handoff_pages("/交接目录/index.json"):
    # 按最终识别顺序消费 sections；table_structure_ref 可连接 tables。
    final_text = page["final_text"]
    sections = page["sections"]
    tables = page["tables"]
    evidence = page["canonical_image_absolute_path"]
    source_id = page["source_id"]
    source_page = page["source_page"]["source_page_number"]
    # 不在这里绑定企业/设备，不填最终标书或证明页码。
```

若正式生成流程传入 `expected_project_key`，读取器会拒绝默认未绑定的测试集。只有用户明确确认项目、给出全部原文件 SHA 集合与确认记录后，导出器的 `project_binding` 参数才允许设置正式项目键；项目名称不参与匹配。

schema 文件和读取适配器属于识别侧。此次没有修改生成侧目录、入口或 V8 检查器，没有跨聊天发送交付消息。`validation_report.json` 的成功表示导出数据与来源一致，不能代替 C 线真实接入、人工复核、证据页码回填或整本 DOCX/PDF 验收。
