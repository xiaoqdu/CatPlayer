"""最小播放验证：yt-dlp 解析真实地址 → 带 HTTP 头投给 mpv 播放。

用法:
    python tools/mpv_play.py <URL>                    # 视频优先，弹窗播放
    python tools/mpv_play.py <URL> --audio            # 只要最高码率音频
    python tools/mpv_play.py <URL> --headless         # 无窗口解码 30 帧，验证链路是否通
    python tools/mpv_play.py <URL> --dump             # 只打印 mpv 命令行，不启动

关键点:
    1. 每个 format 自带 http_headers（UA / Referer），必须透传给播放器，否则 403
    2. DASH 音视频分离时，用 mpv 的 --audio-file 挂第二路流，不落盘不转码
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'yt-dlp'))

import yt_dlp

MPV_CANDIDATES = [
    shutil.which('mpv'),
    r'C:\Program Files\MPV Player\mpv.exe',
    r'C:\Program Files\mpv\mpv.exe',
    r'C:\Program Files (x86)\mpv\mpv.exe',
]


def find_mpv():
    for p in MPV_CANDIDATES:
        if p and os.path.isfile(p):
            return p
    raise SystemExit('找不到 mpv.exe，请先安装或改 MPV_CANDIDATES')


def merge_headers(*formats):
    """多路流取并集，后者优先；mpv 的 --http-header-fields 用逗号分隔多条。"""
    merged = {}
    for f in formats:
        merged.update(f.get('http_headers') or {})
    # 逗号会截断参数，去掉含逗号的项
    return {k: v for k, v in merged.items() if ',' not in str(v)}


def resolve(url, audio_only):
    fmt = 'bestaudio/best' if audio_only else 'bv*+ba/b'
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
        info = next(iter(info.get('entries') or []), None)
        if not info:
            raise SystemExit('播放列表为空')
    return info


def build_cmd(mpv, info, headless, ipc_path=None):
    parts = info.get('requested_formats') or [info]
    video = next((f for f in parts if f.get('vcodec') not in (None, 'none')), None)
    audio = next((f for f in parts if f.get('acodec') not in (None, 'none')), None)
    # requested_formats 里通常 [video, audio]；若只有一路就按它的类型归类
    if video is None and audio is None:
        video = parts[0]

    main = video or audio
    main_url = main.get('url') or main.get('manifest_url')
    cmd = [mpv, main_url, '--force-window=yes', '--keep-open=no', '--title=' + str(info.get('title') or 'yt-dlp')]

    if main.get('protocol') in ('m3u8', 'm3u8_native') or main.get('manifest_url'):
        cmd = [mpv, '--no-ytdl'] + cmd[1:]

    if audio is not None and video is not None and audio is not video:
        cmd.append('--audio-file=' + (audio.get('url') or audio.get('manifest_url')))

    headers = merge_headers(main, *( [audio] if audio and audio is not main else [] ))
    if headers:
        cmd.append('--http-header-fields=' + ','.join(f'{k}: {v}' for k, v in headers.items()))

    if headless:
        cmd += ['--vo=null', '--ao=null', '--frames=30', '--msg-level=all=info', '--terminal=yes']
    if ipc_path:
        cmd.append(f'--input-ipc-server={ipc_path}')

    return cmd, main, audio, headers


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('url')
    ap.add_argument('--audio', action='store_true')
    ap.add_argument('--headless', action='store_true')
    ap.add_argument('--dump', action='store_true')
    ap.add_argument('--ipc', action='store_true', help='开 IPC，供后续猫头 UI 控制')
    ap.add_argument('--length', type=int, default=0, help='播放指定秒数后自动停止')
    ap.add_argument('--extra', action='append', default=[], help='额外透传给 mpv 的参数，可重复')
    args = ap.parse_args()

    mpv = find_mpv()
    info = resolve(args.url, args.audio)

    ipc_path = None
    if args.ipc:
        ipc_path = os.path.join(os.environ.get('TEMP', '.'), 'catplayer_ipc.sock')

    cmd, main_fmt, audio_fmt, headers = build_cmd(mpv, info, args.headless, ipc_path)
    if args.length:
        cmd.append(f'--length={args.length}')
    cmd += args.extra

    print(f"标题   : {info.get('title')}")
    print(f"提取器 : {info.get('extractor_key') or info.get('ie_key')}")
    print(f"主路   : id={main_fmt.get('format_id')} ext={main_fmt.get('ext')} "
          f"proto={main_fmt.get('protocol')} v={main_fmt.get('vcodec')} a={main_fmt.get('acodec')}")
    if audio_fmt is not None and audio_fmt is not main_fmt:
        print(f"音轨   : id={audio_fmt.get('format_id')} ext={audio_fmt.get('ext')} abr={audio_fmt.get('abr')}")
    if headers:
        print(f"请求头 : {list(headers)}")
    print('命令   : ' + ' '.join(f'"{c}"' if ' ' in c else c for c in cmd[:1]) + ' ...')

    if args.dump:
        print(json.dumps(cmd, ensure_ascii=False, indent=2))
        return

    print('--- mpv 输出 ---')
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    out = (proc.stdout or '') + (proc.stderr or '')
    tail = [ln for ln in out.splitlines() if ln.strip()][-18:]
    print('\n'.join(tail))
    print(f'--- exit={proc.returncode} ---')
    if proc.returncode != 0:
        sys.exit(proc.returncode)


if __name__ == '__main__':
    main()