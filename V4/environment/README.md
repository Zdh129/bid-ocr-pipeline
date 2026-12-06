# 冻结识别环境

此目录包含本路线实际使用的 RapidOCR 3.10.0 源码、三份 ONNX 权重、默认配置、模型注册表、许可证与 Apple Vision Swift 源码。完整 Release 包已带权重；GitHub 自动生成的源码 ZIP 若省略权重，安装入口会从固定的官方 PyPI wheel 恢复并核对 SHA256。

## 安装与验证

完整本地识别路线以 **macOS 15+ Apple Silicon Mac、CPython 3.12** 为支持平台。需要 Xcode Command Line Tools 的 `xcrun swiftc`；若没有，先运行 `xcode-select --install`。处理 Word `.doc/.docx` 输入时还需要系统安装的 LibreOffice；PDF、PNG/JPEG 输入不需要该转换器。

在完整包根目录运行：

```bash
python3.12 environment/bootstrap.py
.venv/bin/python -B environment/doctor.py --smoke
```

`bootstrap.py` 会创建包根目录 `.venv`，安装 `requirements-macos-arm64-py312.lock` 中的精确版本，将随包 Swift 源重新编译到 `.runtime/bin/recognize`，生成 `environment/runtime_paths.json` 与 `.runtime/rapid_model_protocol.json`。不会读取或输出百度、DeepSeek 密钥，也不会调用 OCR 云接口。

离线安装可先在相同 Mac/Python 平台准备完整 wheelhouse，再执行：

```bash
python3.12 environment/bootstrap.py --wheelhouse /absolute/path/to/wheelhouse
```

移动或解压到新目录后，重新运行 bootstrap；旧机器生成的绝对路径配置不能直接复用。仅补配置且依赖已安装时，可使用 `--skip-install`。该选项仍会核对版本和权重，不会自动放宽冻结条件。

## 验证内容

doctor 逐一核对随包 102 个 RapidOCR 文件、包默认 `config.yaml`、模型注册表与三份权重；然后实际初始化三个 ONNX Runtime session，检查其**实际加载路径、SHA256、CPU provider 与 4/1 线程配置**。文件存在或同名不等于验证通过。

Vision helper 从公开 Swift 源编译，检查 `accurate`、revision 3、`zh-Hans/en-US` 能力。`--smoke` 只使用本地生成的 `OCR REPRO 12345` 图片，同时实际运行 RapidOCR 与 Vision，不涉及投标材料或云接口。结构化报告输出 `.runtime/doctor_report.json`。

合成图、两识别器实际原始返回和 Vision 进程日志保留在 `.runtime/synthetic_doctor_*/`。若失败，会保留 `.runtime/doctor_failure.json`，包含实际错误域/代码而非静默跳过。发布验证曾观察到受限执行沙箱中的 Vision 返回本机服务错误，同一二进制与合成图在普通本机执行环境可成功；遇此情况须在同事自己的正常 Mac Terminal 核验，不能把部分检查当作完整通过。

`local_environment_ready=true` 表示这些本地组件通过检查；它不表示已经验证云账号、真实材料识别质量或完整业务输出。`--no-vision`、`--allow-environment-drift` 仅供诊断，输出会明确将完整本地路线 readiness 标为 false。

Apple Vision 的权重由 macOS 提供，revision 编号不等于公开权重 SHA。原观察环境为 macOS 26.6.2/arm64；不同系统版本应重新做识别回归，不能承诺位级相同结果。

## 来源与权重

| 任务 | 文件 | SHA256 |
|---|---|---|
| 检测 | PP-OCRv6_det_small.onnx | 090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f |
| 识别 | PP-OCRv6_rec_small.onnx | 6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884 |
| 方向分类 | ch_ppocr_mobile_v2.0_cls_mobile.onnx | e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c |

实际转换模型与原始 Paddle 模型可能不是相同字节，所以使用 `frozen_environment.json`、`vendor_manifest.json` 和随包 `MODEL_LICENSES` 记录本模型身份，不仅凭模型名称判断。

官方恢复来源为 `rapidocr-3.10.0-py3-none-any.whl`：

- 元数据：https://pypi.org/pypi/rapidocr/3.10.0/json
- wheel SHA256：`2fc34e26cd0f48514804a94f8832283039c7334076bff60768b1fed9ad068050`
- 固定下载 URL 见 `fetch_vendor.py`；该脚本先核对整个 wheel，再只提取三份预期模型并分别核对 SHA。已有但字节不同的模型会报错，不会静默覆盖。

RapidOCR 代码与这里列明的 PaddleOCR 派生模型的 Apache-2.0 许可、归属和模型来源说明保留在 `licenses/`。第三方作者信息、许可证和原模块均保留；我们仅组装依赖、运行路径和校验入口，没有改变模型或原 RapidOCR 模块。`vendor_manifest.json` 是此组装包的文件清单；保留的上游 wheel RECORD 不代表所有上游命令行安装脚本也在本目录。

其余依赖从固定版本安装，适用各自许可证。锁文件补上原环境缺少的 RapidOCR 声明依赖 six 1.17.0，并显式保留 OmegaConf 使用的 ANTLR 运行时；这两项是环境完整性修复，不改变识别参数。

## 不随包携带的本机生成项

`.venv/`、`.runtime/`、`environment/runtime_paths.json`、Python 缓存及密钥文件均为本地项。发布时不要把它们打入源码包；同事通过 bootstrap 在自己的安装目录重新生成。

## 仅私下交接历史 167 页 benchmark 资产

公开源码包不含企业原件、页面图、账号密钥或真实材料识别回执。用原研究数据复现历史 167 页时，可在持有原研究工作区的机器上生成数据闭包计划：

```bash
.venv/bin/python environment/export_private_benchmark.py \
  --workspace /absolute/path/to/original-study \
  --run-output /absolute/path/to/completed-fresh-reproduction \
  --plan /absolute/path/to/private/export-plan.json
```

这一步仅列出实际读日志、固定启动清单、335 个历史物理请求输入/回执及 JSON 引用所需文件和字节数，不复制或上传。原源文件若已从桌面、微信附件目录移走，仅允许用原 portable artifact 中 **SHA 完全相同**的字节恢复。执行代码和模型由公开 Release 提供，私有包不借原机器的 Python 执行模块、虚拟环境或密钥。

历史 Word 转换脚本 `test_materials/reconvert_word.py` 有一项明确例外：如果完整执行的 Office 转换环境元数据用实际 SHA 引用它，私包须保留同字节文件供证据校验，分类为 `provenance_only_never_execute`，且设为仅所有者可读。它不是执行入口，不会被导入或运行，私材目录不加入 `sys.path`。保留该计算路径是为了已有导出器的存在性检查和 SHA 追溯；改名成 `.bin` 会丢失历史元数据证据。其他 Python 文件仍排除，带原作者本机路径的此历史证据也不会公开上传。

本次发布的参考执行标签为 `validation/historical_fresh_v5`；只有其中完整 `reproduction_report.json` 成功结束后才作为最终导出计划依据。早期失败执行保留供诊断，不能代替完整运行。上例的 `--run-output` 应指向该次完整执行的实际目录。

确认计划后，可加 `--export /absolute/path/to/NEW-private-assets` 导出至新私有目录；原数据与 JSON/ledger 字节不改，通过 `replay_source_map.json` 在读取时重定位。重复内容优先在导出目录内部硬链接；文件系统不支持时正常复制。源 reproduction 必须完整结束且所有必需源 SHA 均通过，导出器才会允许实际导出。完整 ledger 保留，但不会因此复制它引用的所有无关历史实验回执。

```bash
.venv/bin/python environment/export_private_benchmark.py --verify /private/assets
.venv/bin/python runtime/route.py reproduce \
  --benchmark-workspace /private/assets \
  --out /absolute/path/to/NEW-reproduction-output \
  --runtime-config environment/runtime_paths.json
```

历史复现重新执行本地识别、门控及输出流程，使用原实际云回执缓存，新增云调用为零；它不是重新付费请求所有云接口。与新材料 `runtime/route.py run` 的实时接口执行模式分开理解。

私有资产目录会带 `PRIVATE_DO_NOT_UPLOAD.txt`。**不要把私有计划、私材目录或其压缩包传到公开 GitHub Release。**公开验证记录只报告文件数量、大小和校验结论，不包含材料文件名或路径。导出器的小 fixture 已验证缺失外源恢复、坏回执阻止导出、密钥文件指针不被复制、原 ledger 字节不变及复制后 SHA；真实大包是否完整跑通，以实际迁移后的 reproduction 报告为准。
