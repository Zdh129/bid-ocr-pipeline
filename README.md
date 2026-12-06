# 百度OCR识别策略 V4（收尾）

当前发布：**[百度OCR识别策略 V4（收尾）](https://github.com/Zdh129/bid-ocr-pipeline/releases/tag/V4)**。完整运行源码、固定模型和安装自检位于 **[V4/](V4/)**。

- 下载：[bid-ocr-pipeline-V4.zip](https://github.com/Zdh129/bid-ocr-pipeline/releases/download/V4/bid-ocr-pipeline-V4.zip)；[SHA256 校验](https://github.com/Zdh129/bid-ocr-pipeline/releases/download/V4/bid-ocr-pipeline-V4.sha256)。
- 从本仓库克隆后，先执行 `cd V4`，再运行下文命令；Release 压缩包解压后进入 `V4/`。
- 旧版源码及标签保留；旧版说明见 [历史 README](docs/history/README.md)。

发布名称为 **百度OCR识别策略 V4（收尾）**，公开发布版本、GitHub标签和源码目录统一为 **V4**；下载文件名为 `bid-ocr-pipeline-V4.zip`，包内目录为 `V4/`。本版整理的是研究第七轮 R7 已通过既有回归的路线，基础引擎为 1.2；研究轮次和内部引擎号不作为发布版本或额外后缀。

本包提供 **V2 规则、本地 D 门控、旋转救援、云端采集、源文件导入和证据交接的完整运行源码**，以及固定的 RapidOCR 代码、三份模型、Swift 辅助源码和环境安装脚本。用途是让同事准备自己的材料与 API 配置后完整执行，不依赖作者电脑中的虚拟环境或已编译程序。

本次发布含两种模式：

| 模式 | 用途 | 验证边界 |
|---|---|---|
| 历史 R7 复现 | 在持有原私有测试材料、输入清单和真实 API 回执的机器上，重新运行原 R7 门控、识别规则和交接流程 | 对照本轮以前的已冻结结果；云端部分为真实回执重放，本地识别重新执行 |
| 新材料识别 | 从 PDF、图片或 Office 文件开始，准备请求、按预算采集、执行识别与输出 | 提供完整执行链；新材料适配尚未获得与原 167 页相同的独立质量及成本验收，不能套用旧成绩 |

R8 低价实验仍未通过严格质量门，没有替换本包推荐的 R7 路线。

## 新材料适配入口的执行路线

```mermaid
flowchart TD
  A[PDF / 图片 / Office / ZIP] --> B[保留源文件与SHA<br/>渲染及原页映射]
  B --> C[准备候选请求<br/>不产生API调用]
  C --> D[预算采集B文档解析]
  D --> E[新鲜本地识别与D门控<br/>检查原图边界和字面证据]
  E -->|源通过| F[保留本地候选与B结构证据]
  E -->|源被拒绝或未知| G[该源执行V2回退<br/>主识别及必要的补读/U]
  G --> H[规则守卫与旋转救援]
  F --> I[来源绑定的结构化交接包]
  H --> I
  I --> J[待复核项保留<br/>生成侧读取与证据回填]
```

新材料适配采用保守回退调度；原 167 页的精确节省调度和成本在历史复现模式中单独对照。流程可执行与真实材料质量验收分开记录。

## 下载

到 [Releases](https://github.com/Zdh129/bid-ocr-pipeline/releases/tag/V4) 下载 `bid-ocr-pipeline-V4.zip`，并用同一 Release 的 `bid-ocr-pipeline-V4.sha256` 校验。这个包携带本地模型。

GitHub 自动生成的 `Source code` 压缩包对应整个仓库；本版代码位于 `V4/`。若通过源码检出后未携带模型，安装脚本会按固定官方来源和 SHA256 补齐，不接受已有文件被悄悄换成另一模型。

## 系统与环境

- 完整本地路线使用 **macOS 15+、Apple Silicon Mac、Python 3.12、Apple Vision**。Vision 的系统模型由 macOS 提供，跨 macOS 版本不保证逐字一致。
- 首次运行需能访问公开 Python 包仓库来安装固定依赖。已有完整 wheelhouse 时，可用 `--wheelhouse` 离线安装。
- Swift 辅助程序由源码在本机重新编译，需要 Xcode Command Line Tools。
- 识别 `.doc`、`.docx` 等 Office 文件需安装 LibreOffice；可用 `OCR_SOFFICE` 指定其可执行文件。
- 百度 OCR 使用同事自己的 API 配置与账户额度；本包不附密钥，也不从桌面等位置寻找作者的配置。

在解压目录执行：

```bash
python3.12 environment/bootstrap.py
source .venv/bin/activate
python environment/doctor.py --smoke
```

`doctor` 会实际加载固定的三份 ONNX 模型，检查 SHA256、CPU 参数与 Vision 配置，并在公开合成图片上运行本地 OCR。`local_environment_ready=true` 仅表示本地依赖通过检查，不表示真实材料已通过质量验收。

## 运行新材料

支持单个 PDF、图片、Office、ZIP 或包含文档的目录。ZIP 会保留成员来源，拒绝越界路径、符号链接和超出预设解压规模的输入。

先只准备材料与请求，不认证、不上传：

```bash
python runtime/route.py prepare --input /path/to/materials --out /path/to/prepare-only
```

配置本机环境变量：

```bash
export BAIDU_OCR_API_KEY='在本机填入自己的值'
export BAIDU_OCR_SECRET_KEY='在本机填入自己的值'
```

选择全新的输出目录，显式允许材料发送到百度官方接口，并设置本次运行的费用模型上限：

```bash
python runtime/route.py run \
  --input /path/to/materials \
  --out /path/to/new-run \
  --runtime-config environment/runtime_paths.json \
  --max-cost-cny 20.00 \
  --allow-source-upload
```

不传 `--allow-source-upload` 时，不允许新增认证或材料外发；已有 SHA 验证成功的缓存可复用。遇到未知付费提交，不自动重发。修改同一运行账本的预算或清空失败记录，不能作为恢复方式。

这里的 `20.00` 是**该次运行的 API 费用模型预算**，不是“20 元/千页”的质量承诺，也不是供应商账户实际扣费上限。计价沿用冻结研究模型，运行前应核实自己账户当前的接口价格；供应商账单、本地算力及人工复核费用分开计算。

新材料入口先采集本地门控所需的 B 结果，再对未通过的源执行回退。适配入口对新材料采用保守调度，不能把历史 333 请求或 19.85 元当作每次新运行的固定费用。原文件页码、执行页码与最终标书页码分开；Office 页号以本次保留的转换 PDF 为依据。

## 复现原 167 页路线

真实投标材料、证书、人员资料、识别明文和供应商回执没有公开上传。复现真实测试必须另外持有原私有资料；脚本不能凭空重建未提供的 PDF 或 API 返回。

```bash
python runtime/route.py reproduce \
  --benchmark-workspace /path/to/private-benchmark-workspace \
  --out /path/to/new-reproduction \
  --runtime-config environment/runtime_paths.json
```

该模式会检查私有资料和成功回执的身份，使用本机固定模型重新执行本地步骤。不得把离线回执重放的耗时写成真实云端冷启动耗时，也不能用模型输出当人工金标。

## 无付费检查与输出

```bash
python -m unittest cloud.test_cloud -v
python runtime/route.py --help
python verification/verify_release.py --help
```

公开合成测试用于核对链路、账本、缓存、坐标和文件完整性；不代表真实识别率。实际输出索引及读取器见每次运行目录，原始文档与图像保留来源引用，未知字段、边界和置信度不补造。

## 原研究结果

R7 在原 167 页范围的完整 API 费用模型为 **19.85 元、333 个唯一物理请求**，线性折算 **118.86 元/千页**。原 37 页正文与表格模型银标：读出率 **97.77%**、CER **4.05%**；开发 3 页、旧保留 2 页和 19 页全可见文字范围按原门验收。CER 包含漏字、替换和多字，读出率不是 `1-CER`。

这是已有相对回归证据，不是 167 页人工逐字准确率，也不是新的盲测。人工逐字金标为 0 页，仍保留需要复核的标点和证据边界。20 元/千页且满足严格质量标准的完整目标尚未达成。R8 约 17.54 元/千页的低价 API 实验分量未准入。

## 目录

```text
runtime/          运行入口、原规则闭包与历史复现适配
cloud/            原材料导入、预算采集、原始回执与坐标映射
environment/      固定依赖、RapidOCR及模型、Swift源、安装与doctor
verification/     独立源码闭包、包完整性与无网测试检查
release-manifest.json  发布文件身份与检查声明
```

第三方代码和模型的许可及来源见 `environment/` 内的清单与许可证。自有脚本的授权沿用原仓库，本次不擅自重新授权原私有资料或改变第三方许可。

统一入口为 `runtime/route.py`；`runtime/workspace/` 保留其完整依赖及历史源码，内部历史工具不作为逐个直接运行的入口。历史真实材料与回执可用 `environment/export_private_benchmark.py` 在本地整理，命令和来源校验规则见 `environment/README.md`。该导出不会上传私有资料。
