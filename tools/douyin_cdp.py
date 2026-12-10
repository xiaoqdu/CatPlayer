"""用 Chrome + CDP 截获抖音视频详情接口的响应，拿无水印播放地址。

用法:
    python tools/douyin_cdp.py <视频ID或URL> [--headed] [--profile 目录]

无需登录：靠浏览器自己跑 JS 生成 ttwid / __ac_signature 等签名 cookie，
我们只在网络层把 aweme/detail 的 JSON 截下来，从里面取 play_addr。
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.pylibs'))
import websocket  # noqa: E402

CHROME_PATHS = [
    r'C:\Program Files\Google\Chrome\Application\chrome.exe',
    os.path.expandvars(r'%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe'),
]
DEFAULT_PROFILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.chromeprof')
OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'downloads')


def find_chrome():
    for p in CHROME_PATHS:
        if os.path.isfile(p):
            return p
    raise SystemExit('找不到 chrome.exe')


def wait_cdp(port, timeout=25):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/json/version', timeout=2) as r:
                return json.loads(r.read())
        except Exception:
            time.sleep(0.4)
    raise SystemExit('CDP 未就绪')


def extract_id(s):
    m = re.search(r'/video/(\d+)', s)
    if m:
        return m.group(1)
    m = re.search(r'modal_id=(\d+)', s)
    if m:
        return m.group(1)
    if s.isdigit():
        return s
    raise SystemExit(f'无法识别视频 ID: {s}')


class CDP:
    def __init__(self, ws_url):
        self.ws = websocket.create_connection(ws_url, timeout=60)
        self.id = 0
        self.session = None

    def send(self, method, params=None, session=None):
        self.id += 1
        msg = {'id': self.id, 'method': method, 'params': params or {}}
        if session:
            msg['sessionId'] = session
        self.ws.send(json.dumps(msg))
        return self.id

    def recv_until(self, req_id):
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get('id') == req_id:
                return msg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('target')
    ap.add_argument('--headed', action='store_true')
    ap.add_argument('--profile', default=DEFAULT_PROFILE)
    ap.add_argument('--port', type=int, default=9223)
    args = ap.parse_args()

    vid = extract_id(args.target)
    url = f'https://www.douyin.com/video/{vid}'
    print('目标视频:', vid)

    chrome = find_chrome()
    cmd = [chrome, f'--remote-debugging-port={args.port}', f'--user-data-dir={args.profile}',
           '--no-first-run', '--no-default-browser-check', '--disable-blink-features=AutomationControlled',
           'about:blank']
    if not args.headed:
        cmd.insert(1, '--headless=new')
    proc = subprocess.Popen(cmd)
    try:
        ver = wait_cdp(args.port)
        print('CDP:', ver.get('Browser'))
        cdp = CDP(ver['webSocketDebuggerUrl'])

        tid = cdp.recv_until(cdp.send('Target.createTarget', {'url': 'about:blank'}))['result']['targetId']
        # 用 flatten 模式拿到 sessionId，才能收该标签页的网络事件
        rid = cdp.send('Target.attachToTarget', {'targetId': tid, 'flatten': True})
        resp = cdp.recv_until(rid)
        sid = resp['result']['sessionId']

        cdp.send('Network.enable', {}, sid)
        cdp.send('Page.enable', {}, sid)
        cdp.send('Page.navigate', {'url': url}, sid)
        print('已打开页面，等待详情接口响应 ...')

        detail = None
        deadline = time.time() + 45
        while time.time() < deadline:
            try:
                raw = cdp.ws.recv()
            except Exception:
                break
            if not raw:
                continue
            msg = json.loads(raw)
            method = msg.get('method')
            if method == 'Network.responseReceived':
                u = msg['params']['response'].get('url', '')
                if 'aweme/v1/web/aweme/detail' in u:
                    print('命中详情接口:', u[:90])
                    body_id = cdp.send('Network.getResponseBody',
                                       {'requestId': msg['params']['requestId']}, sid)
                    body_msg = cdp.recv_until(body_id)
                    if 'result' in body_msg:
                        try:
                            detail = json.loads(body_msg['result']['body'])
                            break
                        except Exception as e:
                            print('body 解析失败:', e, body_msg['result'].get('body', '')[:120])
    finally:
        subprocess.run(['taskkill', '/IM', 'chrome.exe', '/F'], capture_output=True)
        try:
            proc.wait(timeout=5)
        except Exception:
            pass

    if not detail:
        raise SystemExit('没截到详情数据（可能需要人工过验证码，或用 --headed 再试）')

    aweme = detail.get('aweme_detail') or {}
    if not aweme:
        raise SystemExit(f'响应里没有 aweme_detail: {str(detail)[:200]}')

    desc = (aweme.get('desc') or 'douyin_video').strip().replace('/', '_').replace('\\', '_')
    video = aweme.get('video') or {}
    play = video.get('play_addr') or {}
    urls = play.get('url_list') or []
    bit_rates = video.get('bit_rate') or []
    if bit_rates:
        urls = (bit_rates[0].get('play_addr') or {}).get('url_list') or urls

    if not urls:
        raise SystemExit('详情里没有 play_addr')

    os.makedirs(OUT_DIR, exist_ok=True)
    safe = re.sub(r'[\\/:*?"<>|]', '', desc)[:50] or vid
    out = os.path.join(OUT_DIR, f'{safe}.mp4')

    req = urllib.request.Request(urls[0], headers={
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                      '(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36',
        'Referer': 'https://www.douyin.com/',
    })
    with urllib.request.urlopen(req, timeout=60) as r, open(out, 'wb') as f:
        total = int(r.headers.get('Content-Length') or 0)
        got = 0
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if total:
                print(f'\r下载中 {got * 100 // total}%  {got // 1024}KB / {total // 1024}KB', end='')
    print()
    print('描述:', desc[:60])
    print('时长:', round((video.get('duration') or 0) / 1000, 1), 's')
    print('保存:', out, f'({os.path.getsize(out) // 1024} KB)')


if __name__ == '__main__':
    main()