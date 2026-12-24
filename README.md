# dedge · 消除边界

一套键鼠，两台电脑。dedge 探索 Windows 与 macOS 之间的两种工作方式。

- **双屏穿越**。键鼠默认接在 Windows，Mac 默认在左侧。可以调换摆放方向。
- **单屏切换**。两台电脑接到同一台显示器。用组合键切换信号和键鼠焦点，光标碰到边缘时留在当前画面。

**0.4 开发候选** · 两端图形界面已接入双向键鼠、剪贴板、文件、系统声音和单屏切换。当前通过的是隔离自检、交叉编译和本机回环。尚未完成 Windows 与 Mac 的实体双机验收，未部署。

首次连接时，本机地址自动识别，先填对端地址。多网卡时可手动选择。换网不会自动连接，原配对设置保留。[查看 Mac 换网示例](verification/native-network-change.png)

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
- **拖文件**　从键鼠来源屏拖到接收端的本地桌面或文件夹。松手且系统明确给出落点后再读文件。接收端保留光圈与进度，整批成功才破裂。目标不明时取消，重名跳过，不自动打开。[查看原生进度示例](verification/native-file-copy.png)

三项内容共享均默认关闭，启用时需两端同意。协议 4 的图形界面与旧版协议 3 不能混用。支持范围、测量数据和仍需实机验证的项目见 [验证记录](VERIFICATION.md)。

## 离线自检

使用 Python 3.10 或更高版本及 OpenSSL 3。以下命令从项目根目录运行。按需将 `OFFICEBRIDGE_TEST_OPENSSL` 设为本机 OpenSSL 可执行文件。

```sh
python3 -B verification/run_offline.py
```

完整本地验证还需要 macOS、Xcode、Node.js、本机 Playwright、Chrome 和 MinGW-w64。没有交叉编译器时可单独运行其他检查。可用 `LOCAL_PLAYWRIGHT_MODULE` 与 `LOCAL_CHROME` 指定现有安装路径。

```sh
python3 -B verification/run_offline.py --mac --web --large --windows-cross
```

测试仅绑定本机回环地址，使用临时证书、生成的数据和项目内临时目录。`--mac` 构建离线预览，使用全新的专用粘贴板。`--large` 生成约 130 MiB 的临时样本。网页展示的 2.4 GB 是交互示例。

- Mac 的离线组件验证包使用独立应用标识和预览限制。它会核对内置脚本、许可证与签名完整性，并在隔离 Python 进程内验证反向会话。正式版仍使用本机 Python 3，优先检查 Homebrew 和 Python.org 的标准安装位置。
- `--windows-cross` 只编译两个 Windows x64 原生助手。完整 Windows 包需在 Windows x64 上使用本地 Python 3.11 以上版本、Tk、PyInstaller 和 MinGW-w64 运行 `python -B source/build_windows.py`。脚本在新的隔离目录构建并执行离线自检，不安装或启用共享。

更多说明见 [验证与兼容性](VERIFICATION.md)。请勿上传实际配对文件、密钥、连接偏好、个人剪贴板内容或工作文件。

## 参考

dedge 的键鼠和连接代码延续自 OfficeInputBridge。检查早期提交和项目依赖后，未发现引入 Deskflow 源码或把它作为运行依赖。

单屏与音频设计参考了 [Deskflow DDC](https://github.com/Fantasy1316/deskflow-ddc)、[display-switch](https://github.com/haimgel/display-switch)、[ddcswitch](https://github.com/markdwags/ddcswitch) 和 [Soundhop](https://github.com/D3OXY/soundhop) 的公开说明。仓库没有捆绑这些项目的程序。连接预览中的 Animated Beam 改编自 Magic UI，保留了 [MIT 许可声明](preview/vendor/MagicUI-LICENSE.md)。

## 许可

dedge 原创部分采用 [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE)，标识为 `LicenseRef-MITNC-1.0`。适用范围、排除条款与再分发要求见许可原文。第三方组件继续适用其各自许可，包括 [Magic UI 的 MIT 许可](preview/vendor/MagicUI-LICENSE.md)。
