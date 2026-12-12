# 二进制打包与发布 / Binary builds and releases

V1.2 的四个包从同一 Git 标签构建，在 GitHub Release 的 **Assets** 下载，不把发布文件提交到 Git。

| 包 | 原生构建环境 | 用户入口 |
| --- | --- | --- |
| Windows WPF x64 | Windows 2022 runner + .NET 10 SDK | `LinkLab.exe` |
| Windows Qt x64 | Windows 2022 runner + Python 3.12 + PyInstaller | `LinkLabQt.exe` |
| Linux Qt AMD64 | Ubuntu 22.04 x86_64 runner | `./LinkLabQt` |
| Linux Qt ARM64 | Ubuntu 24.04 aarch64 runner | `./LinkLabQt` |

Linux AMD64 适用 Ubuntu 22.04/24.04。Qt 6.8.3 的 ARM64 wheel 要求 glibc 2.39，ARM64 包适用 Ubuntu 24.04；不支持 32 位 ARM。通过 `uname -m` 区分 `x86_64` 与 `aarch64`。Qt 采用文件夹打包，包含 Python 及 Qt 动态库；无需用户安装 Python，但必须保留完整解压目录。Linux 包保留可执行位，Windows Qt 包包含离线 OCR 引擎和模型；Linux OCR 使用系统 Tesseract。

## 本地构建

WPF：在仓库根目录运行 `./windows/scripts/publish.ps1`。Qt：使用目标系统/架构的 Python 3.12，在仓库根目录执行：

```bash
python -m pip install -r linux_ubuntu/requirements.txt -r linux_ubuntu/requirements-build.txt
python scripts/bundle-qt.py
```

Windows Qt 若需要附带 OCR，先构建 WPF，再运行：

```powershell
python scripts/bundle-qt.py --ocr-from windows/artifacts/LinkLab-1.2-win-x64
```

Qt 输出位于 `linux_ubuntu/artifacts/release-assets/`，临时构建目录不会上传。构建脚本会从打包目录运行实际可执行程序的离线 UI 自检；失败则不生成发布压缩包。

## GitHub 发布

1. 同步 WPF `Version`、Qt `__version__` 和 `pyproject.toml`，并准备 `docs/releases/V<版本>.md`。
2. 提交并推送源码，然后创建、推送标签（本版为 `V1.2`）。
3. `.github/workflows/release.yml` 分别在 Windows、Linux AMD64 和 Linux ARM64 构建、测试。
4. 所有构建成功后，检查四个包、Windows PE / Linux ELF 架构与执行权限，生成 `SHA256SUMS.txt`，上传至草稿 Release，再发布为最新版本。任一构建失败则不发布。

构建可在 Actions 的 **Build and publish release → Run workflow** 选择分支或已有标签重试；默认仅构建校验，不发布。勾选 `publish` 时，应选择对应的已有标签作为运行引用。已发布版本不会被自动覆盖。更改代码后应创建新标签，不移动已发布的版本标签。日志/包均由根 `.gitignore` 排除；许可证、工作流和公开文档进入 Git。

## English

All four archives are built natively from the same tag and published together under GitHub Release Assets. Use Windows for WPF/Qt x64, Ubuntu 22.04 for Linux AMD64, and Ubuntu 24.04 for Linux ARM64 (glibc 2.39). ARM32 is not included. Qt folders contain Python and dynamic Qt libraries; no source checkout or Python setup is required. Preserve the complete folder and licenses. Linux desktop system libraries and optional Tesseract/OCR languages are installed through apt.

Run the commands above with Python 3.12 on the target OS/architecture. The bundler verifies the actual frozen application away from the source directory before creating an archive. A `V*` tag triggers native builds, tests, executable-format/architecture checks and checksum generation. Only after every package succeeds does the workflow upload all assets to a draft and publish it. Existing releases are not overwritten. Future versions need matching WPF/Qt version metadata and a release notes file for their tag.
