"""yt-dlp 探测验证脚本：判断 URL 由哪个提取器处理，并输出可直接投喂播放器的真实地址。

用法:
    python tools/probe_url.py <URL> [--format bestaudio/best]
    python tools/probe_url.py <URL> --match-only     # 只做本地正则匹配，不联网
"""
import argparse
import json
import os
import sys

# 直接使用本地源码（仓库在 <项目>/yt-dlp），无需 pip install
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'yt-dlp'))

import yt_dlp
from yt_dlp.extractor import gen_extractor_classes
from yt_dlp.utils import format_field


def match_extractors(url):
    """复刻 YoutubeDL.extract_info 的分发逻辑：按注册顺序取第一个 suitable 的 IE。"""
    hits = []
    for klass in gen_extractor_classes():
        try:
            if klass.suitable(url):
                hits.append(klass.ie_key())
        except Exception:
            continue
    return hits


def probe(url, fmt):
    opts = {
        'quiet': True,
        'no_warnings': True,
        'format': fmt,
        'noplaylist': True,
        'skip_download': True,
        'socket_timeout': 20,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if info.get('_type') == 'playlist':
        entries = info.get('entries') or []
        print(f'[playlist] {info.get("title")} 共 {info.get("playlist_count")} 项，取第一项验证')
        info = next(iter(entries))

    requested = info.get('requested_formats') or ([info] if info.get('url') else [])
    print(f"标题     : {info.get('title')}")
    print(f"提取器   : {info.get('extractor_key') or info.get('ie_key')}")
    print(f"时长     : {format_field(info.get('duration'), None, '%ss')}")
    print(f"直链数   : {len(requested)}（>1 表示音视频分离，需要播放器或 mpv 双流）")
    for f in requested:
        url_out = f.get('url') or f.get('manifest_url')
        print(f"  - id={f.get('format_id')} ext={f.get('ext')} proto={f.get('protocol')} "
              f"v={f.get('vcodec')} a={f.get('acodec')} abr={f.get('abr')} vbr={f.get('vbr')}")
        print(f"    url: {url_out}")
        headers = f.get('http_headers') or {}
        if headers:
            print(f"    http_headers: {json.dumps(headers, ensure_ascii=False)}")
        if f.get('has_drm'):
            print('    !! 该格式带 DRM，无法播放')
        if f.get('fragments'):
            print(f'    分片数: {len(f["fragments"])}（HLS/DASH，需要 mpv/ffmpeg 级别的播放内核）')
    print(f"直播状态 : {info.get('live_status')}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('url')
    ap.add_argument('--format', default='bestaudio/best')
    ap.add_argument('--match-only', action='store_true')
    args = ap.parse_args()

    hits = match_extractors(args.url)
    print('本地正则匹配到的提取器（按优先级）:', hits)
    if hits == ['Generic'] or not hits:
        print('=> 无站点专用提取器，将由 GenericIE 兜底（扫描网页内嵌播放器/直链）')

    if args.match_only:
        return

    try:
        probe(args.url, args.format)
    except Exception as e:
        print(f'解析失败: {type(e).__name__}: {e}')
        sys.exit(1)


if __name__ == '__main__':
    main()