# 猫头播放器 CatPlayer

一只趴在 Windows 屏幕右下角的小猫，**嘴巴就是播放器画面**。双击歌单条目或按快捷键，视频就在猫嘴里放起来。

用 PySide6 画猫、mpv 当播放内核、yt-dlp 负责解析链接，配一个 Chrome / Edge 插件，在网页上点一下就把链接收进歌单。

## 功能

- **猫嘴即屏幕**：mpv 通过 `--wid` 嵌进猫嘴的 16:9 圆角洞，自动裁掉片源自带的黑边
- **胸前牌子**：显示当前播放的标题；有字幕时当歌词逐句滚动（B 站、YouTube 等）
- **牙齿按钮**：一排牙就是播放控制条（播放/暂停、上一首、下一首、静音、合嘴），合嘴时连牙一起收起来
- **铃铛**：点开歌单窗
- **歌单**：拖拽排序、双击播放、`Del` 删到历史；底部「▶ 全部播放」走顺序播放
- **历史列表**：删掉的链接先躺在这里，双击能加回歌单，再删一次才彻底消失（cookie / referer 一并保留）
- **浏览器插件**：B 站、抖音、快手、YouTube、网易云、QQ 音乐、小红书、微博、西瓜、Vimeo 等页面一键入库，`Alt+Shift+A` 免弹窗
- **入库前先探活**：拿不到可播流的链接直接拒收，不会攒一堆放不出来的死链
- **播放探测日志**：一首歌从原始链接到真实播放地址的每一步都可见，贴在歌单窗下方
- **系统托盘**：启动可隐藏到托盘，左键唤回，右键有设置和退出
- **无窗运行**：安装版没有任何 DOS 黑框，卸载也走 `wscript`，全程静默

## 截图

| 待机 | 播放中 | 歌单 + 历史 |
|---|---|---|
| ![](docs/screenshot-idle.png) | ![](docs/screenshot-playing.png) | ![](docs/screenshot-playlist.png) |

## 安装（Windows）

两个包，各自独立：

| 包 | 大小 | 装什么 |
|---|---|---|
| `CatPlayerSetup.exe` | 约 132 MB | 播放器本体（含 mpv、yt-dlp、解析器），装完即用 |
| `CatPlayerExtensionSetup.exe` | 约 36 MB | Chrome / Edge 插件 |

1. 双击 `CatPlayerSetup.exe`，默认装到 `%LOCALAPPDATA%\Programs\CatPlayer`，不需要管理员权限。
2. 双击 `CatPlayerExtensionSetup.exe`，按提示在浏览器里打开「开发者模式」并「加载已解压的扩展程序」（Chrome 137 起不再允许程序静默装扩展，这两步只能手点）。

程序目录与数据目录分离，升级和重装都不会动歌单：

- 程序：`%LOCALAPPDATA%\Programs\CatPlayer`
- 数据：`%LOCALAPPDATA%\CatPlayer`（`playlist.json`、`history.json`、`settings.json`、`cookies\`、`app.log`）

## 从源码跑

依赖三样：Python 3.10+、PySide6、mpv。yt-dlp 以源码形式放在 `yt-dlp/`，`.pylibs/` 放 PySide6 和 websocket-client。

```powershell
git clone <repo>
cd mmmusic
pip install pyside6 websocket-client
# 把 mpv 解压到 C:\Program Files\MPV Player\，或放到项目根目录的 mpv\mpv.exe
pythonw catplayer\main.py
```

调试用参数：

```powershell
pythonw catplayer\main.py --playlist      # 直接开歌单窗
pythonw catplayer\main.py --play-all     # 启动即顺序播放（排查连播）
pythonw catplayer\main.py --probe-log    # 打开播放探测日志
pythonw catplayer\main.py --version
```

## 打包

```powershell
pwsh -File packaging\build.ps1
```

六步：生成图标 → PyInstaller 打包主程序（onedir）→ 塞入 mpv / 插件 → 压 `payload.zip` → 出 `CatPlayerSetup.exe` → 出 `CatPlayerExtensionSetup.exe`。产物在 `dist\installer\`。

安装器是用 PySide6 自己写的（这台机器没有 Inno Setup / NSIS）：解压、建快捷方式、写 `HKCU` 卸载项、卸载走 `uninstall.vbs`。

## 技术栈

- PySide6（全矢量绘制的猫、托盘、各窗口）
- mpv（`--input-ipc-server` 命名管道控制，`--wid` 嵌窗）
- yt-dlp（B 站、YouTube 等站点的通用解析）
- 抖音：无头 Chrome/Edge + CDP 截 `aweme/detail` 响应取 `play_addr`（web 接口要浏览器生成的签名，纯 HTTP 过不了）
- 快手：读分享页里自带的 `photoUrl` 直链
- 本地 HTTP `127.0.0.1:8765`：`/add`、`/classify`、`/list`，供浏览器插件调用

## 已知限制

- 只有 Windows x64
- 抖音取流依赖本机的 Chromium 内核浏览器（Chrome 或 Edge）；没有浏览器时抖音链接会失败，其它站点不受影响
- 需要登录才能看的视频，靠插件入库时抓下来的 cookie / referer；登录态过期后需要在浏览器里重新加一次
- 播放器不下载视频，只取流播放

## 许可

MIT，见 `LICENSE`。