# Blender 渲染结束，24 张图真的齐了吗？

跑一段动画，终端显示退出码 0，你也看到了最后一张图。剪辑软件导入时，时间线却在第 12 帧断了。怎么找到漏掉的那一帧？

![24 帧的本地渲染练习，缺少第 13 帧，单独补渲后再次检查](sequence.png)

这个独立 Python 工具可以只读检查已有的 PNG 序列，也能启动一次 Blender 后台渲染，结束后按帧号初检。**默认只在本机显示结果。** 如果人不在电脑边，可以让 WxPusher 在任务结束时发一条个人提醒。

## 先用半分钟试试

下载 [v0.1.0 的 Source code (zip)](https://github.com/cicdworker/blender-wxpusher/releases/tag/v0.1.0)，解压后在文件夹里打开终端。只需 Python 3.9 或更高版本，无需额外依赖。Windows 可把下文的 `python3` 换成 `py -3`。

```sh
python3 -I -B render_notice.py demo
```

它会在临时目录里生成三组小图片，模拟进程状态和耗时。这个命令不需要 Blender、网络或账号。

| 样例 | 进程状态 | PNG 初检 | 下一步 |
| --- | ---: | ---: | --- |
| A | 0 | 24/24 | 回放检查画面和时序 |
| B | 0 | 23/24 | 找到缺失的 13，先核对文件名，再决定是否补渲 |
| C | 130 | 6/24 | 本次取消。先确认是什么中断了任务 |

## 不打开终端，先找出第 13 帧

从仓库首页选 **Code → Download ZIP**，解压后在本地打开 [frames.html](frames.html)。这是主分支增加的离线练习，早期 v0.1.0 压缩包里没有这个页面。

1. 看「缺一帧」。24 张里混进了一张第 25 帧，1 到 24 之间只有 23 张符合条件。点「模拟补回」，第 13 帧回来了，第 25 帧依然在范围外。
2. 也可以从同一文件夹选中自己的一组 PNG，设置起止帧号。页面支持 `frame_0001.png` 和 `0001.png` 两种命名。空文件、重复文件名和没选到的帧都会标出。超过 96 帧时只预览一段，统计覆盖整个指定范围。
3. 这个页面只核对文件名和大小，不读取画面，不写文件，不联网，也不会发通知。检查结果有缺口时，先确认选择范围，再考虑补渲。想进一步查 PNG 文件头或用手机收渲染提醒，继续看下方命令行步骤。命令行工具只支持带 `frame_` 前缀的格式。

## 已经有一组 PNG？直接查

假设文件夹叫 `frames-01`，帧号从 1 到 24，文件名依次为 `frame_0001.png` 至 `frame_0024.png`。只统计指定范围内的文件，额外的图片顶替不了缺失的那一帧。

```sh
python3 -I -B render_notice.py check frames-01 --start 1 --end 24
```

`check` 不改文件、不启动渲染，也不会发消息。它检查普通文件、PNG 签名、首块及其校验值、尺寸非零和结尾标记，最多列出前 10 个可疑帧号。**不解码像素**，黑帧、错镜头、中间数据损坏和帧间闪烁仍需复核。如果全部报缺失，先核对目录及文件命名。

## 从自己的场景跑一次

使用 Blender 4.2 及以上版本和自己信任的单视图场景。先把简单的项目另存为 `scene.blend`。请先检查素材路径、合成器 File Output 节点与输出设置，避免项目向其他路径写文件。首次建议只跑两帧。下面示例假定 `blender` 在 PATH 中。

```sh
python3 -I -B render_notice.py render scene.blend --start 1 --end 2 --out preview-01
python3 -I -B render_notice.py render scene.blend --start 1 --end 24 --out frames-01
```

- 每次给 `--out` 一个**尚不存在**的新目录，父目录需存在，路径里不要有 `#`。示例输出单视图 PNG，步长为 1。
- 找不到 Blender 时，在命令末尾加 `--blender` 和可信程序的绝对路径。例如 macOS 用 `--blender /Applications/Blender.app/Contents/MacOS/Blender`，Windows 按实际版本填 `--blender "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe"`。
- 后台程序使用出厂配置、禁用脚本自动执行并启用离线模式。这会影响依赖扩展、驱动、联网资源或用户偏好的项目。请先做画面对照。参见 [Blender 命令行参数](https://docs.blender.org/manual/en/4.5/advanced/command_line/arguments.html)。

**如果只缺 13**，且场景不依赖尚未烘焙的跨帧模拟，可以把开始和结束帧都设为 13。

```sh
python3 -I -B render_notice.py render scene.blend --start 13 --end 13 --out fix-13
```

打开 `fix-13/frame_0013.png`，与前后两帧对照。确认无误后，自己把这一帧复制到缺帧的位置，不要覆盖已有作品。再运行上面的 `check`。即使显示 24/24，也要回放确认连贯。

## 想在离开电脑时收一条消息？

1. 从 [WxPusher 官网](https://wxpusher.zjiecode.com/?utm_source=blender&utm_medium=integration&utm_campaign=blender-home&utm_content=guide-home) 选择接收方式，按[个人推送教程](https://wxpusher.zjiecode.com/docs/spt.html?utm_source=blender&utm_medium=integration&utm_campaign=blender-spt&utm_content=guide-spt#get)获取自己的 SPT。令牌仅用于个人收件，不要写进工程、截图、代码、命令历史或公开日志。
2. 只在自己的可信终端中临时设置 `WXPUSHER_SPT`。下面是 **Bash** 的写法，在不回显的输入提示处粘贴令牌。Windows 可用 PowerShell 7.1+ 的 `$env:WXPUSHER_SPT = Read-Host -MaskInput "SPT"`，完成后用 `Remove-Item Env:WXPUSHER_SPT` 清除。
3. 首次只跑一帧。下方 `--send` 会**真实发送**。工具会从 Blender 子进程的环境中移除这个变量。不要在共享机器、录屏或命令跟踪开启时使用。

```bash
(
  set +x
  read -r -s -p "SPT: " WXPUSHER_SPT || exit 1
  echo
  export WXPUSHER_SPT
  python3 -I -B render_notice.py render scene.blend --start 1 --end 1 --out phone-01 --send
)
```

确认手机真的收到，再把同一段命令的结束帧换成实际帧号、输出换成新目录。每个作业最多尝试一次，默认只发初检通过、需要复查、进程异常或取消。增加 `--details` 才附带通过初检的帧数、预期帧数和耗时。不会发送画面、文件名、路径或渲染日志。**进入休眠、被强制结束、断网或启动失败时可能没有提醒。** 接口受理仅表示请求和单个收件结果均通过检查，请以设备收件为准。

## 排查

| 工具退出码 | 含义 |
| ---: | --- |
| 0 | 演练运行完毕，或实际检查通过 |
| 1 | 渲染进程异常 |
| 2 | 参数、环境、文件或启动问题 |
| 3 | 缺失或可疑帧 |
| 4 | 渲染与初检通过，推送未确认受理 |
| 130 | 检测到中断或取消 |

渲染失败或缺帧时优先保留对应退出码，推送失败会另在本机提示。未确认受理时不自动重试。此工具只在本机进程仍运行时工作。

WxPusher 团队借助 AI 制作的独立命令行工具，未接入 Blender 官方扩展市场。图中的机器人为本次自制场景。以 Blender 4.5.18 在 macOS 实际渲染 24 帧，在副本中留出第 13 帧，再单帧补渲并复查。消息使用模拟响应验证，未实发。Windows、Linux 和其他 Blender 版本尚未实机验证。
