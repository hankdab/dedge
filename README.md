# dedge · 消除边界

一套键鼠，两台电脑。dedge 探索 Windows 与 macOS 之间的两种工作方式。

- **双屏穿越**。键鼠默认接在 Windows，Mac 默认在左侧。可以调换摆放方向。
- **单屏切换**。两台电脑接到同一台显示器。用组合键切换信号和键鼠焦点，光标碰到边缘时留在当前画面。

**开发预览** · 主程序当前方向为 Windows → Mac。单屏切换、双向剪贴板、跨屏拖文件和电脑声音共享仍在隔离验证中。仓库未提供可直接部署的成品。请先用下面的离线预览了解交互。

## 试用交互

下载源码后，在浏览器中打开 [双屏与单屏预览](preview/file-crossing.html)。无需联网、安装驱动或授予系统权限。预览只使用示例数据，不会操作实际显示器、文件、剪贴板、键鼠或音箱。

| 双屏 · 批量传输 | 单屏 · Mac mini |
| --- | --- |
| [![接收端光圈、总进度和文件数量](verification/file-crossing.png)](verification/file-crossing.png) | [![同一显示器切到 Mac mini，声音回传 Windows](verification/single-screen.png)](verification/single-screen.png) |

**拖文件**　开启「跨屏拖文件」，选择演示场景。把右侧文件拖入左屏，也可以用键盘启动演示。光圈跟随文件，松手后留在落点，确认整批复制完成才破裂。遇到重名会跳过并说明。普通鼠标移动没有光圈。[查看 11 秒动画](verification/file-crossing.mp4)

**切换显示器**　切到「单屏切换」。示例接线为 Windows 接 DP、Mac mini 接 HDMI 2。用页面按钮或默认的 `Ctrl + Shift + F10` 切换，可以改用字母键。`F12` 模拟立即收回键鼠。单屏模式禁用边缘切换和跨屏拖放。切回失败时可以体验手动恢复流程。

**共享内容**　拖文件、剪贴板和声音的开关相互独立，默认均关闭。剪贴板演示 Windows 截图后在 Mac 粘贴。单屏模式里，蓝牙音箱保持连接 Windows，选中 Mac 时声音向 Windows 回传。预览不播放音频。

[连接与配对界面示意](preview/index.html) 另行展示默认布局、验证、连接和断开状态。

## 代码与验证范围

| 模块 | 已有实现或测试 | 尚待验证 |
| --- | --- | --- |
| 键鼠 | Windows 原生输入处理、Mac AppKit 接收、双向证书验证、边缘防抖、断开释放与本机偏好 | 新版双机实体键鼠、反向主界面集成、输入法与缩放 |
| 网络质量 | 使用现有心跳。Windows 显示往返时间，Mac 显示到达间隔。各自显示抖动和超时 | 现场延迟与分级校准，指标不能推断真实丢包率 |
| 单屏 | 软件切换状态、焦点互斥、组合键匹配、无越界与超时回收测试 | 显示器识别、双向 DDC/CI、原生快捷键和设备联动 |
| 图片与文字 | Windows 位图转换、Mac 独立粘贴板、加密回环、关闭及防回传测试 | 系统剪贴板集成、真实截图与目标应用粘贴 |
| 文件 | AppKit 拖动元数据、按落点分块写入、完整性校验、进度、取消和同名保护测试 | Finder 与资源管理器之间持续持按的原生拖动交接、真实进度窗口协同 |
| 声音 | 合成立体声双向分次回环、单向协商、限长缓冲与欠载静音 | 系统音频采集、播放设备、时钟漂移、蓝牙延迟与断连恢复 |

## 离线自检

使用 Python 3.10 或更高版本及 OpenSSL 3。以下命令从项目根目录运行。按需将 `OFFICEBRIDGE_TEST_OPENSSL` 设为本机 OpenSSL 可执行文件。

```sh
python3 -B verification/run_offline.py
```

完整本地验证还需要 macOS、Xcode、Node.js、本机 Playwright 和 Chrome。可用 `LOCAL_PLAYWRIGHT_MODULE` 与 `LOCAL_CHROME` 指定现有安装路径。

```sh
python3 -B verification/run_offline.py --mac --web --large
```

测试仅绑定本机回环地址，使用临时证书、生成的数据和项目内临时目录。`--mac` 构建离线预览，使用全新的专用粘贴板。`--large` 生成约 130 MiB 的临时样本。网页展示的 2.4 GB 是交互示例。

更多说明见 [验证与兼容性](VERIFICATION.md)。请勿上传实际配对文件、密钥、连接偏好、个人剪贴板内容或工作文件。

## 参考

单屏与音频设计参考了 [Deskflow DDC](https://github.com/Fantasy1316/deskflow-ddc)、[display-switch](https://github.com/haimgel/display-switch)、[ddcswitch](https://github.com/markdwags/ddcswitch) 和 [Soundhop](https://github.com/D3OXY/soundhop) 的公开说明。仓库没有捆绑这些项目的程序。连接预览中的 Animated Beam 改编自 Magic UI，保留了 [MIT 许可声明](preview/vendor/MagicUI-LICENSE.md)。

## 许可

dedge 原创部分采用 [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE)，标识为 `LicenseRef-MITNC-1.0`。适用范围、排除条款与再分发要求见许可原文。第三方组件继续适用其各自许可，包括 [Magic UI 的 MIT 许可](preview/vendor/MagicUI-LICENSE.md)。
