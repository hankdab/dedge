<img src="assets/dedge.png" width="86" height="86" alt="dedge 蓝紫双屏与白色指针">

# dedge · 消除边界

[**MITNC-1.0** · MIT + NO CLAUDE](LICENSE)　·　[安装与配对](INSTALL.txt)　·　[双机验证](VERIFICATION.md)

一套键鼠，两台电脑。dedge 探索 Windows 与 macOS 之间的两种工作方式。

- **双屏穿越**。键鼠默认接在 Windows，Mac 默认在左侧。可以调换摆放方向。
- **单屏切换**。两台电脑接到同一台显示器。用组合键切换信号和键鼠焦点，光标碰到边缘时留在当前画面。

> **双机实测**　Windows 0.4.13 与 Mac 0.4.12 已实测从 Windows 拖到访达，覆盖小文件、512 MiB 单文件和一次拖入 128 个文件。松手后鼠标能在 Mac 上继续移动，按 F12 可回 Windows。重名文件会跳过。详见[验证记录](VERIFICATION.md)。

## 下载 v0.4.13

| 系统 | 安装包 | 安装方式 |
| --- | --- | --- |
| Windows x64 | [Windows 0.4.13 · MSI](https://github.com/hankdab/dedge/releases/download/v0.4.13/dedge-0.4.13-Windows-x64.msi) | 退出旧版，双击安装，之后从桌面或开始菜单打开 |
| macOS 13 及以上，Apple 芯片和 Intel | [Mac 0.4.12 · 通用 DMG](https://github.com/hankdab/dedge/releases/download/v0.4.13/dedge-0.4.12-macOS-universal.dmg) | 退出旧版，打开映像，将整个 dedge 拖入「应用程序」 |

[发布说明](https://github.com/hankdab/dedge/releases/tag/v0.4.13) · [SHA-256 校验值](https://github.com/hankdab/dedge/releases/download/v0.4.13/SHA256SUMS.txt) · [安装与首次配对](https://github.com/hankdab/dedge/blob/v0.4.13/INSTALL.txt) · [验证范围](VERIFICATION.md)

两端共用蓝紫色双屏和白色指针图标。Windows 的桌面、开始菜单和窗口都使用新图标，窄屏或高缩放下会自动收紧导航。Mac 的应用、挂载磁盘和窗口也使用同一图案。[浅色窗口](verification/mac-046-light.png) · [深色窗口](verification/mac-046-dark.png)

两个安装包都内置 Python。升级前请断开共享并退出两端程序。协议仍为 4，已配对的电脑可以继续使用原配对目录。旧的固定入口如果还显示原图标，请从新版位置重新固定。首次配对需要在 Windows 准备 OpenSSL 3，并按引导为 Mac 应用授权。

Mac 应用采用本地完整性签名，尚未通过 Apple 公证。Windows 安装包没有 Authenticode 发布者签名。系统可能提示或阻止打开。请核对文件来源和 SHA-256，保留系统安全保护。

两端版本号分别为 Windows 0.4.13 和 Mac 0.4.12。请使用同一发布页的两个安装包。若从 Mac 右边缘返回 Windows 后 Mac 还留有小箭头，可以使用 F12 返回。

首次连接时，本机地址自动识别，先填对端地址。多网卡时可手动选择。换网不会自动连接，原配对设置保留。[查看 Mac 换网示例](verification/native-network-change.png)

## 连接两台电脑

1. 在 Windows 打开「连接设置」，核对本机与对端地址。点「保存地址」只保存设置，不启动共享。两端都需有已验证的配对文件。
2. 在 Windows「设备布局」设置 Mac 的实际位置。两端选同一种共享模式和键鼠来源。
3. 在 Mac 点「设备控制和数据访问…」（⌘I）。只允许当前窗口所示的 dedge。如果列表里已有对应应用，直接打开它的开关即可。没有时点「复制路径并打开设置」。这一步会用应用路径替换剪贴板内容。点「+」后按 ⌘⇧G，按 ⌘V 粘贴并回车，确认文件名后点「打开」。也可以点「在访达中显示」定位当前应用。切回 dedge 会复查权限，不会自动连接。
4. 先在 Windows 点「启用键鼠共享」，再在 Mac 点「连接到 Windows」。按 F12 退回键鼠所在电脑。

默认布局下，松开按键和鼠标按钮，从 Windows 左边缘继续向左推进入 Mac。控制 Mac 时，Windows 端暂时隐藏指针。从 Mac 右边缘向右推或按 F12 即可返回。返回后先往 Windows 屏内移一小段，再次向左推就能重新进入 Mac。只贴边停住不会自动切换。

Windows 按 F1 重看引导，按 Esc 从引导回到设备布局。Alt + 1 至 4 切换页面。Mac 按 ⌘, 重看设置引导。剪贴板、文件和声音请在断开时于两端分别选择。

## 试用交互

下载源码后，在浏览器中打开 [双屏与单屏预览](preview/file-crossing.html)。无需联网、安装驱动或授予系统权限。预览只使用示例数据，不会操作实际显示器、文件、剪贴板、键鼠或音箱。

| 双屏 · 批量传输 | 单屏 · Mac mini |
| --- | --- |
| [![接收端光圈、总进度和文件数量](verification/file-crossing.png)](verification/file-crossing.png) | [![同一显示器切到 Mac mini，声音回传 Windows](verification/single-screen.png)](verification/single-screen.png) |

**拖文件**　开启「跨屏拖文件」，选择演示场景。把右侧文件拖入左屏，也可以用键盘启动演示。光圈跟随文件，松手后留在落点，确认整批复制完成才破裂。遇到重名会跳过并说明。普通鼠标移动没有光圈。[查看 11 秒动画](verification/file-crossing.mp4)

**切换显示器**　切到「单屏切换」。示例接线为 Windows 接 DP、Mac mini 接 HDMI 2。用页面按钮或默认的 `Ctrl + Shift + F10` 切换，可以改用字母键。`F12` 模拟立即收回键鼠。单屏模式禁用边缘切换和跨屏拖放。切回失败时可以体验手动恢复流程。

**共享内容**　拖文件、剪贴板和声音的开关相互独立，默认均关闭。剪贴板演示 Windows 截图后在 Mac 粘贴。单屏模式里，蓝牙音箱保持连接 Windows，选中 Mac 时声音向 Windows 回传。预览不播放音频。

[连接与配对界面示意](preview/index.html) 另行展示默认布局、验证、连接和断开状态。

## 使用范围

- **键鼠与网络**　Windows 负责接收配对连接。键鼠可接 Windows 或 Mac。两端选择相同的模式和来源，切换前先断开。连接后显示双方各自测得的往返中位数、P95 和抖动。
- **单屏**　只有组合键能切换。Windows 应先确认显示器 DDC/CI 能够来回切换。默认接线示例为 DP 1 和 HDMI 2。F12 先收回键鼠。鼠标和文件都不能越界。
- **剪贴板**　两端开启后同步新复制的文字和单张图片。跳过文件引用和常见私密标记。未标记的敏感文字仍可能同步，处理前可关闭共享。
- **声音**　系统声音单向共享，不开启麦克风。单屏模式下双方选择 Mac → Windows，Mac 获得控制后才把声音传给 Windows 的默认播放设备。
- **拖文件**　从键鼠来源屏拖到接收端的本地桌面或文件夹。松手且系统明确给出落点后再读文件。Windows 0.4.13 和 Mac 0.4.12 会在双方确认放下后尝试从落点继续接管鼠标。确认超时或有新的本机操作时，鼠标留在 Windows。按 F12 可先返回 Windows，复制在后台继续。接收端保留光圈与进度，整批成功才破裂。目标不明时取消，重名跳过，不自动打开。[查看原生进度示例](verification/native-file-copy.png)

三项内容共享均默认关闭，启用时需两端同意。协议 4 的图形界面与旧版协议 3 不能混用。支持范围、测量数据和仍需实机验证的项目见 [验证记录](VERIFICATION.md)。

## 从源码构建 Mac 包

以下步骤仅供开发者使用。运行发布页的应用无需安装构建工具。

准备 macOS、Xcode、构建用 Python 3.10 以上。下载 [Python Software Foundation 的 3.14.11 通用安装包](https://www.python.org/ftp/python/3.14.11/python-3.14.11-macos11.pkg)，保留原文件即可。用绝对路径指定文件，或将其放在项目的 `dist/python-3.14.11-macos11.pkg`。

```sh
export DEDGE_PYTHON_PKG="$HOME/Downloads/python-3.14.11-macos11.pkg"
OFFICEBRIDGE_OUT="$PWD/dist/mac-package" /bin/zsh source/package_mac.sh
```

输出目录必须是新目录。打包脚本会比对 [固定的 SHA-256](source/build_mac_runtime.py)，使用 `pkgutil --expand-full` 解包，提取标准库子集、原生扩展与 TLS 库，逐层签名后验证应用，生成本地签名的通用 DMG。构建过程不会运行安装器或更改系统 Python。正式签名暂存仍需为 `source/build_mac.sh` 指定 `DEDGE_BUILD_KIND=release-stage` 与 `DEDGE_SIGN_IDENTITY`，Apple 公证需单独完成。

磁盘映像中的应用提供无界面自检。下面的命令不读取配对文件、不连接设备。请将路径换成要检查的应用。

```sh
"/Applications/dedge.app/Contents/MacOS/OfficeInputBridge" --runtime-self-test
```

## 从源码构建 Windows 包

Windows x64 需要 CPython 3.12 x64、Tk 和 MinGW-w64。确保 `g++ -dumpmachine` 返回 `x86_64-w64-mingw32`。在干净的项目目录和独立的 Python 环境中运行以下命令。

```powershell
python -m pip install --only-binary=:all: --require-hashes -r source/windows-build-requirements.txt
python -B source/package_windows.py
```

脚本构建两个原生助手、应用和当前用户的 MSI，输出到新目录 `dist/windows-package`。本地构建不安装应用。[GitHub Actions](.github/workflows/windows.yml) 在临时 Windows 主机上测试旧版升级、快捷方式图标、安装后自检和卸载，只保存通过验证的 MSI。工作流仅有仓库读取权限，发布需单独进行。

## 共用图标

[透明原稿](assets/dedge-master.png) · [Windows ICO](assets/dedge.ico) · [macOS ICNS](assets/dedge.icns) · [网页 PNG](assets/dedge.png)

应用构建默认使用仓库中的图标。在 Mac 上可运行 `/bin/zsh source/build_icons.sh dist/icons`，从同一张原稿生成 Windows 的 14 个尺寸、macOS 的 10 个标准与 Retina 图像以及网页预览。输出目录须为新目录。更换原稿时，将生成的 `dedge.ico`、`dedge.icns` 和 `dedge.png` 一并更新到 `assets/`。

使用 Xcode 26 或更高版本时，Mac 构建脚本还会用原稿和 [Icon Composer 配置](assets/dedge-icon.json) 生成原生图标资源。旧系统继续使用 ICNS。打包时会临时挂载本次生成的映像，写入磁盘图标标记，再以只读方式复核成品并弹出。

## 离线自检

使用 Python 3.10 或更高版本及 OpenSSL 3。以下命令从项目根目录运行。按需将 `OFFICEBRIDGE_TEST_OPENSSL` 设为本机 OpenSSL 可执行文件。

```sh
python3 -B verification/run_offline.py
```

完整本地验证还需按上面的步骤准备 Python 官方安装包，并使用 macOS、Xcode、Node.js、本机 Playwright、Chrome 和 MinGW-w64。没有交叉编译器时可单独运行其他检查。可用 `LOCAL_PLAYWRIGHT_MODULE` 与 `LOCAL_CHROME` 指定现有安装路径。

```sh
python3 -B verification/run_offline.py --mac --web --large --windows-cross
```

测试仅绑定本机回环地址，使用临时证书、生成的数据和项目内临时目录。`--mac` 构建离线预览，使用全新的专用粘贴板。`--large` 生成约 130 MiB 的临时样本。网页展示的 2.4 GB 是交互示例。

- Mac 的离线组件验证包使用独立应用标识和预览限制。它会核对内置脚本、许可、双架构和签名完整性，用应用内的运行环境验证正向、反向会话。验证包的回环入口不随正式包分发。
- `--windows-cross` 只编译两个 Windows x64 原生助手。完整安装包见[从源码构建 Windows 包](#从源码构建-windows-包)。

更多说明见 [验证与兼容性](VERIFICATION.md)。请勿上传实际配对文件、密钥、连接偏好、个人剪贴板内容或工作文件。

## 参考

dedge 的键鼠和连接代码延续自 OfficeInputBridge。检查早期提交和项目依赖后，未发现引入 Deskflow 源码或把它作为运行依赖。

单屏与音频设计参考了 [Deskflow DDC](https://github.com/Fantasy1316/deskflow-ddc)、[display-switch](https://github.com/haimgel/display-switch)、[ddcswitch](https://github.com/markdwags/ddcswitch) 和 [Soundhop](https://github.com/D3OXY/soundhop) 的公开说明。仓库没有捆绑这些项目的程序。连接预览中的 Animated Beam 改编自 Magic UI，保留了 [MIT 许可声明](preview/vendor/MagicUI-LICENSE.md)。

## 许可

dedge 原创部分采用 [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE)，标识为 `LicenseRef-MITNC-1.0`。适用范围、排除条款与再分发要求见许可原文。第三方组件继续适用其各自许可，包括 [Magic UI 的 MIT 许可](preview/vendor/MagicUI-LICENSE.md)。Mac 内置 Python 与 OpenSSL 的许可及致谢可在应用的 `Contents/Resources/Runtime-Licenses.txt` 中查看。
