# 猫头播放器 CatPlayer

一只趴在 Windows 屏幕右下角的小猫，**嘴巴就是播放器画面**。双击歌单条目或按快捷键，视频就在猫嘴里放起来。

用 PySide6 画猫、mpv 当播放内核、yt-dlp 负责解析链接，配一个 Chrome / Edge 插件，在网页上点一下就把链接收进歌单。

## 功能

- **猫嘴即屏幕**：mpv 通过 `--wid` 嵌进猫嘴的 16:9 圆角洞，自动裁掉片源自带的黑边
- **胸前牌子**：显示当前播放的标题；有字幕时当歌词逐句滚动（B 站、YouTube 等）
- **五只铃铛**：挂在脖子项圈上，从左到右是「隐藏到托盘 / 静音 / 歌单 / 合嘴 / 设置」，鼠标悬停有说明气泡
- **歌单**：拖拽排序、双击播放、`Del` 删到历史；底部「▶ 全部播放」走顺序播放
- **历史列表**：删掉的链接先躺在这里，双击能加回歌单，再删一次才彻底消失（cookie / referer 一并保留）
- **浏览器插件**：B 站、抖音、快手、YouTube、网易云、QQ 音乐、小红书、微博、西瓜、Vimeo 等页面一键入库，`Alt+Shift+A` 免弹窗
- **入库前先探活**：拿不到可播流的链接直接拒收，不会攒一堆放不出来的死链
- **播放探测日志**：一首歌从原始链接到真实播放地址的每一步都可见，贴在歌单窗下方
- **系统托盘**：启动可隐藏到托盘，左键唤回，右键有设置和退出
- **九套外观**：按内容类型自动换成收录机 / 电视机 / 收音机 / 影院 / 黑板 / 掌机 / 导播台 / 竖屏手机，换肤不断播
- **皇冠换肤**：鼠标移到任意皮肤头上的皇冠，浮出九套外观的缩略图，点哪套换哪套，不用进菜单
- **文字区电平条**：九套皮肤的文字板底部都有一条实时电平条，跟着音乐跳，静音或暂停时收成一道淡底纹
- **窗口吸附**：歌单、播放探测日志和猫窗贴在一起就跟着一起走；换肤或改大小后会自动重新贴回去
- **总在最上层**：设置里可开关，开启后猫和歌单压在普通窗口甚至全屏应用之上
- **全局单实例**：重复启动不会再冒第二只猫，新进程把链接或"现身"转交给已经在跑的那只就退出
- **无窗运行**：安装版没有任何 DOS 黑框，卸载也走 `wscript`，全程静默

## 截图

| 待机 | 播放中 | 歌单 + 历史 |
|---|---|---|
| ![](docs/screenshot-idle.png) | ![](docs/screenshot-playing.png) | ![](docs/screenshot-playlist.png) |

## 外观：九套皮肤

播放时按内容类型自动换掉整个外观——猫变成收录机、电视机、收音机……mpv 的画面区跟着挪到新皮肤里，**换肤不重启、不断播**。托盘右键「外观」可以手动锁定某一套，也可以关掉「按内容类型自动选」。

九套用的是同一套抽象语言：圆角机身、猫耳、皇冠、项圈上的五只铃铛，只是机身造型换成对应的设备。默认那只猫同样是抽象版——方形猫脸 + 眼睛鼻子胡须 + 中间的嘴就是画面区。

| 内容类型 | 皮肤 | 判定依据 |
|---|---|---|
| 音乐 | 收录机 | 音乐 / 歌曲 / MV 标签，网易云、QQ 音乐等站点 |
| 播客 | 收音机 | 播客 / 电台 / 有声书 / 相声 / 评书 标签 |
| 新闻 | 电视机 | 新闻 / 时事 / 财经 标签，新闻联播、焦点访谈等标题 |
| 影视 | 影院 | 电影 / 剧集 / 番剧 / 纪录片 标签 |
| 知识 | 黑板 | 教程 / 课程 / 讲座 / 科普 标签 |
| 游戏 | 掌机 | 游戏 / 实况 / 攻略 / 电竞 标签 |
| 直播 | 导播台 | 直播 / 带货 / 连麦 标签，或流本身是直播 |
| 生活短视频 | 竖屏手机 | Vlog / 美食 / 萌宠 / 搞笑 / 旅行 标签 |
| 其它 | 猫本体 | 兜底 |

| 猫本体 | 收录机 | 电视机 |
|---|---|---|
| ![](docs/skins/cat.png) | ![](docs/skins/boombox.png) | ![](docs/skins/tv.png) |

| 收音机 | 影院 | 黑板 |
|---|---|---|
| ![](docs/skins/radio.png) | ![](docs/skins/cinema.png) | ![](docs/skins/board.png) |

| 掌机 | 导播台 | 竖屏手机 |
|---|---|---|
| ![](docs/skins/handheld.png) | ![](docs/skins/studio.png) | ![](docs/skins/phone.png) |

判定规则外置在数据目录的 `skins_rules.json`，改关键词和权重不用动代码；每次播放都会在探测日志里写一行「外观自动选择：收录机（标签 音乐、标签 MV）」，方便回看为什么选了这套。

### 换肤：点皇冠

每套皮肤头顶都有一只皇冠。鼠标移上去，浮出一排九套皮肤的缩略图，当前这套带金框；点缩略图立刻换过去，鼠标移开就收起来。换肤不重启播放内核，画面直接挪到新皮肤的嘴洞/屏幕/幕布里。

### 文字区电平条

九套皮肤的文字板（收录机木纹面、电视机字幕条、黑板、掌机底栏、导播台、竖屏手机、影院、收音机、猫的白牌子）底部各有一条电平条：跟着音频的 RMS 电平实时跳动，每条相位独立；静音、暂停或没在放的时候收成一条很淡的底纹。文字本身也会跟着电平轻微起伏，像在跟着唱。

## 窗口：吸附、缩放、置顶

猫窗是主窗，歌单窗和播放探测日志挂在它两侧，**贴住就是一组**，拖猫时它们一起走。

- **等比缩放**：猫的大小在设置里选（30%–125%）。歌单和探测日志不锁死尺寸，按倍率一起放大缩小，缩到 30% 时三个窗仍然同宽贴合
- **磁吸**：拖动猫靠近歌单或日志，14 像素内就开始跟着走，松手 46 像素内自动贴齐（间距 8 像素）；反过来拖歌单靠近猫也一样
- **重新吸附**：换皮肤或改倍率之后，原来贴在右边还贴右边、原来顶对齐还顶对齐，日志窗贴着歌单底部的继续挂回去，越界会被推回屏幕内
- **总在最上层**：设置窗勾「总在最上层（别的窗口盖不住它）」，默认开启。勾上后猫、歌单、日志一起钉在最高层，浏览器全屏也压不住它；取消后跟普通窗口一样排队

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
pythonw catplayer\main.py --skin cinema  # 指定外观：cat/boombox/tv/radio/cinema/board/handheld/studio/phone
pythonw catplayer\main.py --settings     # 启动即打开设置窗
pythonw catplayer\main.py --quit-after 15  # 15 秒后走托盘「退出」的同一条路径（验证退出行为用）
pythonw catplayer\main.py --version
```

## 开机自启

设置窗勾「开机自动启动」，或托盘右键勾同一项。写的是当前用户的 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\CatPlayer`，命令带 `--boot`，开机后直接进托盘，不弹窗、不抢焦点。不需要管理员权限，卸载脚本会一并清掉这一项。

界面上的勾选状态以注册表为准：如果你在任务管理器的「启动」页手动禁用了它，程序下次启动会把勾去掉，不会出现"显示开着其实没生效"。

## 打包

```powershell
pwsh -File packaging\build.ps1
```

六步：生成图标 → PyInstaller 打包主程序（onedir）→ 塞入 mpv / 插件 → 压 `payload.zip` → 出 `CatPlayerSetup.exe` → 出 `CatPlayerExtensionSetup.exe`。产物在 `dist\installer\`。

安装器是用 PySide6 自己写的（这台机器没有 Inno Setup / NSIS）：解压、建快捷方式、写 `HKCU` 卸载项、卸载走 `uninstall.vbs`。卸载会删程序目录、桌面与开始菜单快捷方式、卸载注册表项，以及开机自启项。

## 技术栈

- PySide6（全矢量绘制的猫与九套皮肤、托盘、各窗口）
- 皮肤做成可替换的渲染器（`catplayer/skins.py`）：共用同一个窗口壳、同一套热区协议，换肤只重算几何，mpv 子窗口跟着 `setGeometry` 移动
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