# 可运行识别入口

使用 Release 根目录新建的 `.venv`，不要把旧电脑的虚拟环境路径写入配置。先运行 `python3.12 environment/bootstrap.py`，按根 README 完成环境检查；本地模型和 Apple Vision 配置由 `environment/runtime_paths.json` 提供，密钥只从本机环境变量读取。

## 新材料完整运行

```bash
.venv/bin/python -B runtime/route.py run \
  --input /绝对路径/材料文件或目录 \
  --out /绝对路径/新运行目录 \
  --runtime-config environment/runtime_paths.json \
  --max-cost-cny 20.00 \
  --allow-source-upload
```

`--allow-source-upload` 表示本次允许把实际材料发送到百度官方服务。没有这个参数时，只允许已有成功回执；不会认证后静默外发。`--max-cost-cny` 是该运行独立账本的总上限，不是千页报价。已提交但未知的请求保留预留，不自动重复提交。

流程真实执行：

1. 原文件逐份保留 SHA；PDF/Office 转换页或图像帧形成明确来源清单，渲染为规范原图。
2. 保留原 P2 预处理及原 API 兼容图构建逻辑，只准备请求不产生费用。
3. 只先采集文档解析 B，调用原 builder 保留结构、印章和原始页号。
4. Fresh RapidOCR、原 R7 同区域字面门及 source-frame 硬门；同一源文件首个风险即整源回退，只有每页通过才接受本地分支。
5. 只对回退源采集原图/P2 主识别；运行原 CV 选择、真实补读/竖排裁图、U 必要条件门，再由成功回执驱动原 V2 规则链、原质量及字段边界守门。
6. 对原 R7 条件选中的旋转碎片重新运行 Rapid 与 Vision；核验原 B 几何、关键字面双路覆盖后才可救援。发布的旋转约定来自历史合成四角探针，不能当作新材料文字正确性的证明。
7. 输出完整运行报告、按实际物理请求并集的费用模型，以及 `handoff/index.json`；来源、原页/执行页、正文、段落、原表格/图像/印章、实际结构证据均保留。

新材料适配保留原识别函数和 R7 规则，但回退采用保守的原 V2 单请求链。它与历史 1.2 的拼版探测、派生结果及请求调度不同，未独立重做 167 页质量验收。不能把历史 333 次、19.85 元或旧读出率套到新材料。新运行始终保留 `quality_admitted=false` 和 `generation_ready=false`，执行成功不等于内容已人工核准。

## 只准备或验证

```bash
.venv/bin/python -B runtime/route.py prepare --input /材料 --out /新目录
.venv/bin/python -B runtime/route.py validate --index /运行目录/handoff/index.json
```

`prepare` 不读取凭据、不调用 API。`validate` 核验交接文件和源资产 SHA、页数及未知状态，不重新证明识别准确率。最终标书页码、未提取字段、融合正文的字框和最终置信度保留为 null。

## 历史最佳路线的原样业务复现

```bash
.venv/bin/python -B runtime/route.py reproduce \
  --benchmark-workspace /私有历史材料和回执资产包 \
  --out /新的复现目录 \
  --runtime-config environment/runtime_paths.json
```

此模式重新执行随包 R7 源码、fresh 本地识别、D 整源分流、原 1.2 延迟回退和旋转救援；API 使用经 SHA 核验的历史真实成功回执，新付费请求为 0。它不是新材料冷启动、不是预先生成结果包的直接拷贝。所有执行源码来自本 Release 的 `runtime/workspace`，私有资产目录不能提供 Python 执行模块。SHA 绑定的原 producer 脚本仅作为不执行的私有来源字节证据保留，不能导入或运行；导出器会将其标记为 `provenance_only_never_execute`。

原有数据 JSON 字节及其 SHA 不修改；`runtime_relocation_hook.py` 只在内存重定位来源路径，替换当前本地模型路径，并把代码访问强制到随包源码。私有资产包可用 `replay_source_map.json` 声明原根和外部路径映射。已搬迁的原附件仅允许按原 SHA 从历史便携包留存原件中恢复，不按名称猜文件。

公开 Release 不自动包含企业证书、人员资料、原标书或全部供应商回执。复现旧 167 页必须自行取得对应私有输入与真实缓存；只需要跑自己的材料可使用前述 `run`，不依赖旧研究目录。

## 模拟传输

独立验证可以显式提供 `--transport-fixture /合成响应.json`，所有材料、回执和费用会标记模拟，实际供应商调用为 0。模拟账本不能混入真实运行。该选项验证从准备到规则和交接的执行完整性，不能测 OCR 正确率，也不能代替历史真实回执复现。
