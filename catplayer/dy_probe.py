"""抖音取流兜底：用 Chrome + CDP 截 aweme/detail 响应拿 play_addr。

为什么不用 yt-dlp：抖音 web 详情接口要 s_v_web_id / a_bogus 这类浏览器里生成的
签名，匿名和伪造 cookie 都会被拒（实测三种 cookie 组合全失败）。让真浏览器跑一遍
JS，我们在网络层把 JSON 截下来，这是目前唯一稳定的路。

只做「取地址」，不下载。调用：douyin_play_url('7696469935035321638')
返回 {'title','duration','url','referer','ua'}；失败抛 RuntimeError。
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, '.pylibs'))
import websocket  # noqa: E402

CHROME_PATHS = [
    r'C:\Program Files\Google\Chrome\Application\chrome.exe',
    os.path.expandvars(r'%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe'),
    r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
]
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36')


def find_browser():
    for p in CHROME_PATHS:
        if os.path.isfile(p):
            return p
    raise RuntimeError('找不到 Chrome/Edge')


def aweme_id(s):
    """从各种抖音链接里抠出 aweme_id（modal_id / vid / /video/ / /note/ 都认）。"""
    s = str(s or '').strip()
    for pat in (r'modal_id=(\d{15,25})', r'/video/(\d{15,25})', r'/note/(\d{15,25})',
                r'[?&]vid=(\d{15,25})', r'item_ids=(\d{15,25})'):
        m = re.search(pat, s)
        if m:
            return m.group(1)
    if re.fullmatch(r'\d{15,25}', s):
        return s
    return ''


def _free_port():
    import socket
    s = socket.socket()
    try:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]
    finally:
        s.close()


def _rmtree(p):
    import shutil
    try:
        shutil.rmtree(p, ignore_errors=True)
    except Exception:
        pass


class _CDP:
    def __init__(self, ws_url, timeout=8):
        self.ws = websocket.create_connection(ws_url, timeout=timeout)
        self.ws.settimeout(2)
        self.id = 0

    def send(self, method, params=None, session=None):
        self.id += 1
        msg = {'id': self.id, 'method': method, 'params': params or {}}
        if session:
            msg['sessionId'] = session
        self.ws.send(json.dumps(msg))
        return self.id

    def recv_until(self, req_id, budget=10):
        """等到指定 id 的响应；最多等 budget 秒，等不到就抛错，绝不无限转圈。"""
        end = time.time() + budget
        while time.time() < end:
            try:
                raw = self.ws.recv()
            except Exception:
                continue
            if not raw:
                continue
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            if msg.get('id') == req_id:
                return msg
        raise RuntimeError('CDP 等响应超时')


def douyin_play_url(vid, timeout=40, headed=False):
    vid = aweme_id(vid) or str(vid)
    url = f'https://www.douyin.com/video/{vid}'
    exe = find_browser()
    port = _free_port()          # 每回换端口：固定 9333 会撞上上次没退干净的浏览器
    profile = os.path.join(tempfile.gettempdir(), 'catplayer_dy_prof_%d' % port)
    cmd = [exe, f'--remote-debugging-port={port}', f'--user-data-dir={profile}',
           '--no-first-run', '--no-default-browser-check',
           '--disable-blink-features=AutomationControlled', 'about:blank']
    if not headed:
        cmd.insert(1, '--headless=new')
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=(0x08000000 if os.name == 'nt' else 0))
    detail = None
    try:
        end = time.time() + 15
        ver = None
        while time.time() < end:
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/json/version', timeout=1.5) as r:
                    ver = json.loads(r.read())
                break
            except Exception:
                time.sleep(0.3)
        if not ver:
            raise RuntimeError('浏览器 CDP 没起来')
        cdp = _CDP(ver['webSocketDebuggerUrl'])
        tid = cdp.recv_until(cdp.send('Target.createTarget', {'url': 'about:blank'}))['result']['targetId']
        sid = cdp.recv_until(cdp.send('Target.attachToTarget', {'targetId': tid, 'flatten': True}))['result']['sessionId']
        cdp.send('Network.enable', {}, sid)
        cdp.send('Page.enable', {}, sid)
        cdp.send('Page.navigate', {'url': url}, sid)
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                raw = cdp.ws.recv()
            except Exception:
                continue          # 单次 2 秒没消息不算失败，整体 deadline 兜底
            if not raw:
                continue
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            if msg.get('method') != 'Network.responseReceived':
                continue
            u = msg['params']['response'].get('url', '')
            if 'aweme/v1/web/aweme/detail' in u or 'aweme/detail' in u:
                rid = cdp.send('Network.getResponseBody', {'requestId': msg['params']['requestId']}, sid)
                body = cdp.recv_until(rid, budget=max(2, deadline - time.time()))
                if 'result' in body:
                    try:
                        detail = json.loads(body['result']['body'])
                        if detail.get('aweme_detail'):
                            break
                    except Exception:
                        pass
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=4)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        _rmtree(profile)

    if not detail:
        raise RuntimeError('没截到详情数据（抖音可能弹了验证码）')
    aw = detail.get('aweme_detail') or {}
    video = aw.get('video') or {}
    urls = (video.get('play_addr') or {}).get('url_list') or []
    br = video.get('bit_rate') or []
    if br:
        for b in sorted(br, key=lambda x: -(x.get('bit_rate') or 0)):
            u2 = (b.get('play_addr') or {}).get('url_list') or []
            if u2:
                urls = u2
                break
    if not urls:
        raise RuntimeError('详情里没有 play_addr')
    return {'title': (aw.get('desc') or '').strip() or vid,
            'duration': round((video.get('duration') or 0) / 1000, 1),
            'url': urls[0], 'referer': 'https://www.douyin.com/', 'ua': UA,
            'id': aw.get('aweme_id') or vid}


if __name__ == '__main__':
    r = douyin_play_url(sys.argv[1] if len(sys.argv) > 1 else '7696469935035321638',
                        headed='--headed' in sys.argv)
    for k, v in r.items():
        print(f'{k}: {str(v)[:120]}')