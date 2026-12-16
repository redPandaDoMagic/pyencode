# 编解码与哈希工具（EncodeHashTool）

基于 Python 与 CustomTkinter 的本地桌面工具：文本 / 文件 Base64 编解码、Base64URL 编解码、MD5 / SHA256 指纹计算，一键复制。已打包为 Windows 单文件 EXE，目标电脑无需安装 Python 或任何依赖。

![初始界面](docs/screenshots/01-initial.png)

## 项目内容

| 内容 | 位置 | 说明 |
| --- | --- | --- |
| 完整源码 | [`main.py`](main.py)、[`encode_tool/`](encode_tool) | 可直接运行 |
| 自动化测试 | [`tests/`](tests) | 核心逻辑、界面、剪贴板共 69 项 |
| 构建配置 | [`EncodeHashTool.spec`](EncodeHashTool.spec)、[`build.ps1`](build.ps1) | 可重复构建单文件 EXE |
| 界面截图 | [`docs/screenshots/`](docs/screenshots) | 初始界面、文本结果、文件结果、编码 / 解码模式对比、大文件哈希 |
| 验证记录 | [`docs/验证记录.md`](docs/验证记录.md) | 测试与 EXE 实测结果 |
| 许可证 | [`LICENSE`](LICENSE)、[`NOTICE`](NOTICE) | Apache License 2.0 |
| 预编译 EXE | GitHub Releases / 本地构建 | 源码仓库不提交 EXE、7z 等构建产物；可按下文步骤自行构建，发布版本通过 Releases 提供（如已发布） |

### EXE 信息

> 以下是本项目构建产物的信息。`dist/` 已在 `.gitignore` 中忽略，不随源码提交。

| 项目 | 值 |
| --- | --- |
| 文件名 | `EncodeHashTool.exe` |
| 大小 | 30,778,958 字节（约 29.4 MiB） |
| SHA256 | `1632ab8b7ec35c154a006c2327256159463c981378fd64a71c638d6d218ad140` |
| PE 架构 / 子系统 | x86-64 / Windows GUI（无控制台） |
| 运行方式 | 双击即可；单文件自解压，首次启动通常需要数秒（本机实测约 3 秒） |

> 复制结果使用 Win32 `CF_UNICODETEXT` 剪贴板接口，复制后可正常粘贴到记事本、浏览器、终端等任意程序；关闭本工具后剪贴板内容仍然保留。

## 界面预览

| 文本 Base64 编码 | 文件 SHA256 |
| --- | --- |
| ![文本 Base64 编码结果](docs/screenshots/02-text-base64.png) | ![文件 SHA256 结果](docs/screenshots/03-file-sha256.png) |

| 编码模式：普通文本“林”→ Base64 | 解码模式：输入必须是 Base64 文本 |
| --- | --- |
| ![编码模式](docs/screenshots/05-lin-encoded.png) | ![解码模式下的格式错误提示](docs/screenshots/04-format-error.png) |

![大文件哈希：12 MB 文件可正常计算 SHA256，Base64 受 5 MB 限制](docs/screenshots/06-large-file-sha256.png)

界面分区：文本处理区、文件处理区、结果展示区，以及「复制结果」按钮。固定浅色现代极简主题（暖白底 + 墨绿主色）；字号与控件随系统 DPI 自动缩放，并在 150% 缩放下实测按物理像素正确定位。

**编码模式与解码模式的区别：** 编码模式的输入是普通文本，**字符不限**，统一按 UTF-8 转为字节后再编码（例如“林”→ `5p6X`，文件模式则支持任意二进制文件）；解码模式的输入必须**已经是 Base64 / Base64URL 字符串**，所以普通中文会被拒绝。切到解码模式后，输入框标签会变为“输入 Base64 文本”或“输入 Base64URL 文本”，下方说明文字同步变化；若在解码模式误输入普通文本，弹窗除“格式错误”外还会明确提示切换到编码模式。

## 功能说明

### 文本处理（全部按 UTF-8 处理）

| 功能 | 行为 |
| --- | --- |
| Base64 编码 | 输入普通文本，字符不限（统一按 UTF-8 编码）；输出 RFC 4648 标准 Base64，保留末尾 `=` 填充，长度恒为 4 的倍数，结果可被任意标准工具解码 |
| Base64 解码 | 输入必须是 Base64 字符串；自动兼容省略末尾 `=`、只写一部分 `=`、完整 `=` 的输入，严格校验字符与填充，还原 UTF-8 原文 |
| Base64URL 编码 | 输入普通文本，字符不限（统一按 UTF-8 编码）；把 `+` / `/` 替换为 `-` / `_`，并移除全部末尾 `=` |
| Base64URL 解码 | 输入必须是 Base64URL 字符串；兼容带 `=` 与不带 `=` 的输入，自动补全至 4 的倍数后还原 UTF-8 原文 |
| MD5 / SHA256 | 按 UTF-8 字节计算，输出 32 / 64 位小写十六进制字符串；不提供“解密” |
| 一键复制 | 文本结果可直接复制；复制按钮在无结果或处理过程中禁用 |

解码校验细则：

- 仅忽略输入首尾的空白；字符串内部的空格、制表符、换行符等一律视为非法字符。
- 标准 Base64 只接受 `A-Z a-z 0-9 + / =`；Base64URL 只接受 `A-Z a-z 0-9 - _ =`，两种模式不会混用字母表。
- `=` 只能出现在末尾；允许省略或只写出一部分填充，例如 `YQ`、`YQ=`、`YQ==` 都解析为原文 `a`；填充数量过多、出现在中间、有效字符长度除以 4 余 1 时均拒绝。
- RFC 4648 允许解码器接受非零填充位；为获得更好的兼容性，本工具接受这类输入（例如 `YR==` 解析为 `a`）。
- 非法 Base64 / Base64URL 字符串弹出标题为「格式错误」的中文提示框。
- 在解码模式误输入普通文本（例如“林”）时，弹窗会追加提示：当前处理方式为解码，输入应为 Base64 字符串；如果要编码普通文本，请切换处理方式。编码模式本身对文本字符没有任何限制（例如“林”可正常编码为 `5p6X`）。
- Base64 解码后的字节若不是合法 UTF-8 文本，弹出标题为「解码失败」的中文提示框，绝不会用替换字符悄悄篡改内容。
- 输入为空（或解码输入只有空白）时给出「请输入…」提示，不执行处理，也不会生成新结果。
- 原文中的 `=`、换行、中文、Emoji、NUL 等字符均原样保留；编解码不会修改原文或输入框内容。

### 文件处理

| 功能 | 行为 |
| --- | --- |
| 文件 MD5 | **不限文件大小**；分段读取并计算 MD5，输出小写十六进制 |
| 文件 SHA256 | **不限文件大小**；分段读取并计算 SHA256，输出小写十六进制 |
| 文件转标准 Base64 | 仅支持不超过 **5 MB = 5,242,880 字节** 的文件；分段读取并输出带官方 `=` 填充、无换行的标准 Base64，通用工具可直接解析 |
| 为什么只限制 Base64 | MD5 / SHA256 只保留固定长度的哈希状态，内存占用恒定，所以不需要大小上限；Base64 结果约为原文件的 4/3，且必须作为一整段文本显示在结果框中，超大文件会明显拖慢界面并占用大量内存，因此保留 5 MB 上限 |
| 分段读取 | 固定 64 KB 缓冲区分段读取；文件运算在工作线程执行，进度条实时更新，界面不会因磁盘读取而冻结 |
| 一键复制 | 文件处理结果可一键复制；空文件的 Base64 结果为空字符串，此时结果区显示说明并禁用复制按钮 |

文件容错：

- 文件不存在、不是普通文件：选择文件时立即给出对应中文弹窗，并保留此前已选中的有效文件（若有）。
- 超过 5 MB 的文件可以正常选择：MD5 / SHA256 照常计算；只有点击「转 Base64」时才会弹出「文件超出 Base64 限制」并拒绝转换，不会打开文件读取，也不影响已选文件和哈希功能。文件状态行会提前标注「Base64 超限」。
- 文件在选中后被移动、删除、占用、损坏或读取失败：后台处理返回「文件读取失败」弹窗，结果区显示失败状态，不残留错误结果。
- 0 字节文件是合法输入：MD5 / SHA256 输出标准空文件指纹，转 Base64 输出空字符串。

### 错误弹窗

| 场景 | 弹窗标题 |
| --- | --- |
| 非法 Base64 / Base64URL 字符、长度或填充 | 格式错误 |
| 解码结果不是合法 UTF-8 | 解码失败 |
| 文本包含无法用 UTF-8 表示的字符 | 编码失败 |
| 文件转 Base64 超过 5 MB | 文件超出 Base64 限制 |
| 文件读取失败 / 损坏 / 丢失 | 文件读取失败 |
| 剪贴板写入失败 | 复制失败 |
| 未预期异常 | 处理失败（不会让窗口无提示崩溃） |

## 从源码运行

环境要求：Windows 10/11 x64，Python 3.10+（实测 Python 3.12.9）。运行时直接第三方依赖只有 CustomTkinter，其余（Base64、哈希、剪贴板）均使用 Python 标准库。

```powershell
git clone https://github.com/redPandaDoMagic/pyencode.git
cd pyencode
python -m pip install -r requirements.txt
python main.py
```

项目没有命令行子命令或控制台输出，启动后直接进入图形界面。

## 环境与依赖

所有依赖版本都按本机实测环境固定，Python 3.12.9 / Windows 11 x64 下验证通过：

| 场景 | 安装命令 | 依赖说明 |
| --- | --- | --- |
| 运行源码 | `python -m pip install -r requirements.txt` | `customtkinter==6.0.0` 及其传递依赖 `darkdetect==0.8.0`、`packaging==24.2` |
| 构建 EXE + 静态检查 | `python -m pip install -r requirements-dev.txt` | 在上面的基础上增加 PyInstaller 6.22.3、ruff 0.17.7 及打包所需的传递依赖 |
| 仅运行自动化测试 | 只需要 `requirements.txt` | 测试用标准库 `unittest`，不需要 pytest；69 项全部通过 |
| 可选：界面自动化与截图 | `python -m pip install -r requirements-tools.txt` | 增加 Pillow 12.2.0、pyautogui 0.9.54，仅用于验证截图和最终 EXE 的自动化操作 |
| 运行最终 EXE | 无需安装 | 目标电脑不需要 Python 或任何依赖 |

完整的已测试版本组合（包括 pyautogui 的传递依赖）记录在 [`docs/验证记录.md`](docs/验证记录.md)。

上述 `requirements-dev.txt` 与 `requirements-tools.txt` 已在全新临时虚拟环境中实际安装验证，并在该环境中通过 ruff 检查与全部 69 项测试。

## 重新打包 EXE

```powershell
python -m pip install -r requirements-dev.txt
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

`build.ps1` 使用 PyInstaller 读取 [`EncodeHashTool.spec`](EncodeHashTool.spec) 生成单文件、无控制台窗口的 `dist\EncodeHashTool.exe`，并同时更新 `dist\SHA256SUMS.txt`。未设置自定义图标，使用 PyInstaller 默认图标。

手工命令等价于：

```powershell
python -m PyInstaller --noconfirm --clean EncodeHashTool.spec
```

## 自动化测试

```powershell
python -X utf8 -m unittest discover -s tests -v

# 可选：静态检查
python -m ruff check .
```

当前结果：**69 项全部通过**（35 项核心逻辑、4 项剪贴板、30 项界面与交互），无 Tcl 残留报错。测试覆盖：

- RFC 4648 官方向量；标准 / URL 安全字母表与 `+ / - _` 替换；有无填充、部分填充、过多填充、非法字符、长度异常、非零填充位。
- 300 组随机 Unicode 文本及含 `=`、换行、中文、Emoji 的往返校验。
- 文本 MD5 / SHA256 与 `hashlib` 对照，输出长度为 32 / 64 位小写十六进制。
- 0 B 至 200,003 B 多档文件大小，7 B / 64 B / 64 KB 三种分块大小；文件内容与 `hashlib`、`base64` 结果逐一比对。
- 5 MB 整文件转 Base64 允许；5,242,881 字节文件转 Base64 在打开前被拒绝；同一超大文件的 MD5 / SHA256 仍可正常计算（含超过 5 MB 的分段哈希进度校验）。
- GUI 驱动测试：按钮、下拉框、复制、错误弹窗、编码 / 解码模式标签与引导（含“林”案例）、文件选择（模拟）、后台线程进度、空文件、大文件可选与哈希、Base64 超限弹窗、文件删除后的错误、窗口协议关闭、模态提示框。
- 剪贴板：Unicode、多行文本、子进程退出后内容仍保留。

更完整的环境、命令与 EXE 逐项自动化验证结果见 [`docs/验证记录.md`](docs/验证记录.md)。

## 项目结构

```text
pyencode/
├─ main.py                     # 图形程序入口（无命令行参数）
├─ encode_tool/
│  ├─ __init__.py
│  ├─ core.py                  # Base64 / Base64URL / 哈希 / 文件分段处理
│  ├─ clipboard.py             # Win32 剪贴板，支持进程退出后保留
│  └─ gui.py                   # CustomTkinter 界面、弹窗、线程与复制交互
├─ tests/
│  ├─ test_core.py
│  ├─ test_gui.py
│  └─ test_clipboard.py
├─ docs/
│  ├─ 验证记录.md
│  └─ screenshots/
├─ dist/
│  ├─ EncodeHashTool.exe         # 本地构建输出，不提交（见 .gitignore）
│  └─ SHA256SUMS.txt
├─ EncodeHashTool.spec
├─ build.ps1
├─ requirements.txt
├─ requirements-dev.txt
├─ requirements-tools.txt
└─ README.md
```

## 设计取舍与边界

- **只有 Base64 限制 5 MB**：按 1024 进制，`5 × 1024 × 1024 = 5,242,880` 字节，与 Windows 资源管理器显示的 5.00 MB 一致。MD5 / SHA256 **不限制文件大小**：采用 64 KB 分段读取 + 后台线程，内存占用恒定，超大文件也不会冻结界面，进度条按百分比显示；耗时只取决于磁盘读取和哈希速度。
- **严格 UTF-8**：文本解码采用严格 UTF-8；不合法字节序列不会被替换为 `�`，而是弹出「解码失败」。
- **Base64 严格性**：遵循 RFC 4648 的字母表与填充要求，同时为易用性补全缺失填充；内部空白不会被静默丢弃，以免掩盖粘贴错误。
- **空输入**：核心 API 接受空字符串 / 空字节并返回标准空结果；图形界面在无内容可处理时给出提示，避免产生没有意义的空结果。
- **无需联网**：所有计算在本机完成；界面明确标注“本地离线 · 数据不上传”。
- **无自定义图标、无代码签名**：按需求使用 PyInstaller 默认图标；若 Windows SmartScreen 提示未知发布者，属于未签名程序的正常现象。
- **仓库不提交二进制**：`dist/`（EXE、7z、校验文件）和 `build/` 均被 `.gitignore` 忽略；构建脚本可随时重新生成，发布时建议将 EXE 与 `SHA256SUMS.txt` 作为 GitHub Releases 附件。

## 许可证

本项目采用 [Apache License 2.0](LICENSE) 授权，版权归 redPandaDoMagic 所有，详见 [`NOTICE`](NOTICE)。第三方依赖（Python、Tcl/Tk、CustomTkinter、PyInstaller 等）遵循各自许可证。
