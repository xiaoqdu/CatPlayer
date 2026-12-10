# yt-dlp 源码分析报告（用于「桌面猫头播放器」可行性判断）



* 源码位置：`D:\work\mmmusic\yt-dlp`

* 版本：`2026.12.06`，HEAD = `518fb6b`（2026-12-09 提交）

* 拉取方式：GitHub 直连被重置，改用镜像 `https://gh-proxy.com/https://github.com/yt-dlp/yt-dlp.git`，`--depth 1` 浅克隆（只要历史可执行 `git fetch --unshallow` 补全）

* 运行验证：`python -m yt_dlp --version` 正常，无需 pip 安装，源码可直接 import



***

## 一、代码规模（实测统计）



| 指标                              | 数值               |
| ------------------------------- | ---------------- |
| extractor 目录 .py 文件             | 941 个 / 7.36 MB  |
| 提取器类（`class XxxIE`）             | 2021 个           |
| supportedsites.md 站点条目          | 1733 条           |
| 标记 `_WORKING = False`（已知失效）     | 134 处 / 文档 135 条 |
| 调用 `_extract_m3u8_formats`      | 563 处            |
| 调用 `_extract_mpd_formats`（DASH） | 126 处            |

含义：yt-dlp 不是 "一个万能爬虫"，而是 **约 2000 个站点专用解析器 + 一个通用兜底器** 的集合。能不能播，取决于目标站点有没有专用 IE，或者能否被 GenericIE 兜住。



***

## 二、探测逻辑（完整链路，代码级）

### 1. 入口与分发

`yt_dlp/YoutubeDL.py:1683 extract_info()` → 遍历所有已注册 IE，**第一个&#x20;**`suitable(url)`**&#x20;为真的就是最终处理器**：



```
for key, ie in ies.items():
    if not ie.suitable(url):
        continue
    return self.__extract_info(url, self.get_info_extractor(key), ...)
```

顺序由 `yt_dlp/extractor/__init__.py` 的 `gen_extractor_classes()` 决定，源码注释明确写 "顺序有意义，先匹配先处理"。`GenericIE` 的 `_VALID_URL = r'.*'`，注册在最后，永远兜底。

### 2. 单个提取器怎么判断 "我管不管这个 URL"

`yt_dlp/extractor/common.py:619`：



```
@classmethod
def _match_valid_url(cls, url):
    if '_VALID_URL_RE' not in cls.__dict__:
        cls._VALID_URL_RE = tuple(map(re.compile, variadic(cls._VALID_URL)))
    return next(filter(None, (regex.match(url) for regex in cls._VALID_URL_RE)), None)
```

即 **每个 IE 声明一到多条&#x20;**`_VALID_URL`**&#x20;正则**，纯字符串匹配，不联网。所以 "这个链接支持不支持" 可以在**零网络请求**下先判断出来（我写的 `tools/probe_url.py --match-only` 就是干这个的）。

### 3. 真正的解析动作

`suitable` 命中后调 `_real_extract(url)`，返回统一结构的 `info_dict`：`formats[]`（每项含 `url/ext/vcodec/acodec/http_headers/fragments/manifest_url`）、`title`、`duration`、`subtitles`、`live_status` 等。之后进 `process_video_result()` 做格式化归一，`build_format_selector()` 按 `-f` 选流。

### 4. GenericIE 兜底顺序（`generic.py:762 _real_extract`，这个对我们最关键）

按代码顺序：



1. URL 自带重定向 → 跟随，用新 URL 重跑

2. `Content-Type` 是 `video/*`、`audio/*`、`mpegurl` → 认定为 **直链**；其中 m3u8 走 HLS 解析，f4m 走 F4M 解析

3. 首 512 字节是 `#EXTM3U` → 按 HLS 解析

4. 响应体不是 HTML → 当作**直链文件**直接返回

5. XML 类清单：RSS / ISM / SMIL / XSPF / MPD (DASH) / F4M

6. 是 HTML → 抓 `og:` 元信息，然后 **遍历全部 2000 个 IE 的&#x20;**`extract_from_webpage()`，从网页里找内嵌播放器（jwplayer、YouTube embed 等）

7. 全都找不到 → 抛 `UnsupportedError`

也就是说：**哪怕站点没有专用提取器，只有页面里存在可识别的播放器或直链，GenericIE 就能捞到**。这是支持面从 1733 扩到 "理论上任意网页" 的原因；也是它会误判、会慢的原因。



***

## 三、实测验证（三段真实样本）

### 样本 A：B 站视频



```
提取器 BiliBili，15 个格式，DASH 音视频分离
30216 m4a  a=mp4a.40.2      ← 纯音频
30016 mp4  v=avc1.640032    ← 纯视频
http_headers: {"User-Agent": "...Chrome/156...", "Referer": "https://www.bilibili.com/video/BV1GJ411x7h7", ...}
```

结论：直链**必须携带 Referer + UA**，否则 403；音视频是两条独立流，播放器要自己处理双流或交给 mpv。

### 样本 B：网易云音乐



```
提取器 NetEaseMusic，1 个格式：standard / mp3 / abr=128
url: http://m702.music.126.net/20261210101937/<hash>/....mp3?vuutv=...
```

路径里的 `20261210101937` 是**过期时间戳**。我在 09:54 取到时过期码是 10:19，即 **有效期约 25 分钟**。

结论：音乐直链是**短时效 + 绑 UA/Referer** 的，不能缓存、不能存进播放列表，必须 "点播前一刻再解析"。

### 样本 C：匹配优先级

`python tools/probe_url.py "https://music.163.com/song?id=..."` 输出：



```
本地正则匹配到的提取器（按优先级）: ['NetEaseMusic', 'Generic']
```

证明 "多 IE 命中取第一个、GenericIE 恒在末位" 的实际行为。



***

## 四、对桌面猫头播放器的直接结论



1. **架构定调：yt-dlp 只当 "解析层"，不当 "下载器"。** 用 `extract_info(download=False)` 拿 `formats[]`，把 `url` + `http_headers` 直接投给播放内核，边下边播。落盘会撞上 DRM、时效、版权三重问题。

2. **播放内核必须能自定义请求头。** Qt 的 QMediaPlayer 改请求头很别扭；**mpv 是唯一省事的选择**（`--http-header-fields`，或直接用 Python 的 python-mpv 传 `http-header-fields`）。

3. **必须支持 HLS/DASH。** 563 处提取器产出 m3u8，126 处产出 MPD，这两类在整份格式清单里占比极高。mpv/ffmpeg 原生覆盖。

4. **音视频分离要决策。** B 站 / YouTube 这类是 DASH，`bestvideo+bestaudio` 是两个 URL。两条路线：

* 走 mpv：`mpv 视频URL --audio-file=音频URL`（不落盘、不占 CPU 合并）

* 或者干脆只取 `bestaudio` 做纯音乐播放器（嘴巴动画模式），视频模式再单独处理

1. **时效性要求**：解析结果不能持久化。播放器里要 "播放时才解析"，且对失败做一次自动重解析重试。

2. **登录态是天花板**。228 个站点标注了 netrc 支持，B 站高码率 / 大会员、YouTube 部分内容、私有歌单都需要 cookie。播放器要预留 "导入 cookies.txt" 入口，否则大量内容只能拿到 360P 或直接失败。



***

## 五、明确不可用 / 高风险清单



* **DRM 内容**：Netflix、Disney+、Spotify 等，代码里 `has_drm` 字段会直接标记，`has_drm=True` 的格式永远播不了，不要在 UI 上给用户希望。

* **已标注失效的 135 个站点提取器**：酷我音乐（kuwo）**全部子功能已标 broken**，实际不可用。

* **完全不支持**：酷狗（kugou）、咪咕（migu）、虾米、快手 —— supportedsites 里 0 条，只能靠 GenericIE 撞运气。

* **网易云 / QQ 音乐**：能拿到 128k mp3 / 部分 m4a，但**付费曲、独家版权曲**会返回空或 404；QQ 音乐对无 cookie 请求限制更严，实测成功率明显低于网易云。

* **加密 HLS（AES-128 且有 key 校验）**：mpv 能解，但若站点做了设备绑定，仍会失败。

* **反爬**：Cloudflare 站点需要 `--impersonate`（curl\_cffi 依赖），这是要额外装的。



***

## 六、下一步建议（等你确认再动手）



1. 先定 "纯音频播放器" 还是 "音视频都要"。前者可绕开 DASH 双流，工程量小一半。

2. 用 mpv 做内核，先做一个最小 CLI 验证链路：解析 → 带 header 投给 mpv → 出声。这一步能跑通，UI 才有意义。

3. 猫头 UI 的嘴巴区域用 mpv 的 `--wid` 嵌入到 Qt 无边框透明窗口的指定句柄，这是唯一能做到 "真视频渲染进嘴里" 的方案（QMediaPlayer 也能 `setVideoSink`，但 HLS + 自定义 header 支持差）。

4. 素材：猫头需要 "闭嘴 / 张嘴" 两套透明 PNG，音频模式做音量驱动开合。

---

## 七、mpv 播放链路实测结果（已完成验证）

环境：mpv v0.42.0（`C:\Program Files\MPV Player\mpv.exe`，winget 源 `shinchiro.mpv`，GitHub 直连失败，安装包经 `gh-proxy.com` 镜像取得）；Python 3.13，直接用仓库源码 import，未 pip 安装。

验证脚本：`tools/mpv_play.py`

### 用例 1：网易云音频（单路 mp3）
```
python tools/mpv_play.py "https://music.163.com/song?id=1901371647" --headless
→ 主路 id=standard ext=mp3 a=mp3
→ Audio --aid=1 (mp3 2ch 48000 Hz 128 kbps) / AO: [null] / Exiting... (End of file) / exit=0
```

### 用例 2：B 站 DASH 双流 + Referer（关键用例）
```
python tools/mpv_play.py "https://www.bilibili.com/video/BV1GJ411x7h7" --headless
→ 主路 id=100026 v=av01.0.08M.08 1080p；音轨 id=30280 abr=203.8（--audio-file 挂第二路）
→ Video --vid=1 (av1 1920x1080 25 fps) / Audio --aid=1 [external] (aac 2ch 48kHz 210kbps)
→ VO/VO 均初始化成功，exit=0
```
证明 **音视频分离 + Referer 透传** 这条路完全成立，不需要 ffmpeg 合并、不落盘。

### 用例 3：真实窗口播放
```
python tools/mpv_play.py "https://www.bilibili.com/video/BV1GJ411x7h7" --length 8 "--extra=--geometry=480x270"
→ AV: 00:00:07 / 00:03:32 (4%)  A-V: 0.000  Cache: 204s/17MB  → exit=0
```
A-V 偏差 0.000，缓存稳定，音画同步无问题。

### 用例 4：IPC 控制通道（猫头 UI 的前提）
```
--input-ipc-server=\\.\pipe\catplayer_ipc
get_property mpv-version → "mpv v0.42.0-3-g902818753"
loadfile <url> → playlist_entry_id
quit → exit=0
```
**踩坑记录**：IPC 是"命令响应"和"事件"混在同一个管道里，读取时必须按 `request_id` 过滤响应行，否则会被 `start-file` / `audio-reconfig` 这类事件顶掉。正式实现要写一个响应分发器。

### 结论
技术选型确认可行：**yt-dlp 解析 → 直链 + http_headers → mpv 播放（DASH 用 --audio-file）→ IPC 控制**。下一步可以直接进猫头 UI 阶段。