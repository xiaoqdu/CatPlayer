"""优酷取流兜底：用 Chrome + CDP 让页面自己跑一遍播放器，把 m3u8 截下来。

为什么不用 yt-dlp：yt-dlp 的优酷提取器走 mtop.youku.play.ups.appinfo.get，对
新闻/版权类视频经常返回 -6004「该账号检测到有可疑违规、侵权等行为，已限制播放」，
带不带登录 cookie 都一样；而浏览器页面走的是同一接口的另一套签名参数，能正常出流。
所以让真浏览器跑 JS，我们在网络层把 valipl.*.cbnitv.net 的 m3u8 抓下来。

只做「取地址」，不下载。调用：youku_play_url('https://v.youku.com/v_show/id_xxx.html')
返回 {'title','duration','url','referer','ua'}；失败抛 RuntimeError。
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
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


def _is_media(u):
    low = u.lower()
    if '.m3u8' not in low:
        return False
    if 'mmstat.com' in low or 'gm.mmstat' in low:
        return False
    return ('cibntv.net' in low or 'youku.com' in low or 'alicdn' in low)


def _vid_of(url):
    m = re.search(r'id_([0-9A-Za-z=]+?)\.html', str(url or ''))
    return m.group(1) if m else str(url or '')


_CACHE = os.path.join(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir(),
                      'CatPlayer', 'youku_cache.json')


def _load_cache():
    try:
        with open(_CACHE, 'r', encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save_cache(rec=None, key=None):
    d = _load_cache()
    if rec is None:
        d = {}
    else:
        d[key] = rec
        # 只留最近 40 条，避免文件无限长
        if len(d) > 40:
            keep = sorted(d.items(), key=lambda kv: kv[1].get('expire', 0), reverse=True)[:40]
            d = dict(keep)
    try:
        os.makedirs(os.path.dirname(_CACHE), exist_ok=True)
        with open(_CACHE, 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False)
    except Exception:
        pass


def cached_play(url):
    """缓存里仍有 2 分钟以上余量的直链就复用，避免每次播放都去撞频控。"""
    rec = _load_cache().get(_vid_of(url))
    if rec and rec.get('url') and rec.get('expire', 0) > time.time() + 120:
        return rec
    return None


def _page_title(url):
    """直链抓不到标题时，用普通 HTTP 拉一次页面 title（不碰播放器，不触发频控）。"""
    try:
        req = urllib.request.Request(str(url), headers={'User-Agent': UA})
        html = urllib.request.urlopen(req, timeout=10).read().decode('utf-8', 'ignore')
        m = re.search(r'<title[^>]*>(.*?)</title>', html, re.S)
        if m:
            t = re.sub(r'\s*[-_|]\s*优酷.*$', '', m.group(1)).strip()
            return t[:120]
    except Exception:
        pass
    return ''


def _walk_m3u8(obj, out):
    """在任意嵌套的 appinfo JSON 里把所有 m3u8 地址收出来（带清晰度标签）。"""
    if isinstance(obj, dict):
        url = obj.get('m3u8_url') or obj.get('m3u8url') or obj.get('url')
        if isinstance(url, str) and '.m3u8' in url:
            score = 0
            for k in ('width', 'height'):
                try:
                    score = max(score, int(obj.get(k) or 0))
                except Exception:
                    pass
            out.append((score, url.replace('\\/', '/').replace('&amp;', '&')))
        for v in obj.values():
            _walk_m3u8(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _walk_m3u8(v, out)


_CLICK_JS = """
(function () {
  var sels = ['.ykplayer .btn-play', '.ykplayer .ykp-btn', '.play-btn', '.bofang',
              '.xgplayer-play', '[class*="play"][class*="btn"]', '.ykplayer video'];
  for (var i = 0; i < sels.length; i++) {
    var el = document.querySelector(sels[i]);
    if (el) { try { el.click(); } catch (e) {} }
  }
  var v = document.querySelector('video');
  if (v) { try { v.muted = true; v.play(); } catch (e) {} return 'video'; }
  return 'none';
})()
"""


def _pick_from_appinfo(body):
    """appinfo 响应可能是 JSONP，也可能是纯 JSON；取清晰度最高的那条流。"""
    if not body:
        return ''
    txt = body.strip()
    if not txt.startswith('{') and not txt.startswith('['):
        i, j = txt.find('{'), txt.rfind('}')
        if i < 0 or j <= i:
            return ''
        txt = txt[i:j + 1]
    try:
        data = json.loads(txt)
    except Exception:
        m = re.search(r'https?://[^"\']+?\.m3u8[^"\']*', txt)
        return m.group(0).replace('\\/', '/') if m else ''
    found = []
    _walk_m3u8(data, found)
    if not found:
        return ''
    found.sort(key=lambda x: -x[0])
    return found[0][1]


def youku_play_url(url, timeout=22, headed=False, tries=2):
    """取优酷播放直链：先看本地缓存（直链 5 小时有效），没有再开浏览器抓。

    优酷对同一出口 IP 的连续访问有频控，连着抓十几次就会一直返回受限数据，
    所以这里带缓存 + 有限次重试，间隔 8 秒，失败抛 RuntimeError。
    """
    hit = cached_play(url)
    if hit:
        return hit
    err = None
    for i in range(max(1, tries)):
        try:
            return _play_once(url, timeout=timeout, headed=headed)
        except Exception as e:  # noqa: BLE001
            err = e
            if i + 1 < max(1, tries):
                time.sleep(8)
    raise err


def _play_once(url, timeout=22, headed=False):
    exe = find_browser()
    port = _free_port()
    profile = os.path.join(tempfile.gettempdir(), 'catplayer_yk_prof_%d' % port)
    cmd = [exe, f'--remote-debugging-port={port}', f'--user-data-dir={profile}',
           '--no-first-run', '--no-default-browser-check', '--mute-audio',
           '--window-size=1280,800',
           '--autoplay-policy=no-user-gesture-required',
           '--disable-blink-features=AutomationControlled', 'about:blank']
    if not headed:
        cmd.insert(1, '--headless=new')
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=(0x08000000 if os.name == 'nt' else 0))
    media = ''
    title = ''
    try:
        end = time.time() + 15
        ver = None
        last = None
        while time.time() < end:
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/json/version', timeout=1.5) as r:
                    ver = json.loads(r.read())
                break
            except Exception as e:
                last = e
                time.sleep(0.3)
        if not ver:
            raise RuntimeError('浏览器 CDP 没起来（退出码 %s，端口 %s，错误 %r）'
                               % (proc.poll(), port, last))
        # 直接用一个带目标地址的新标签页（前台），这样播放器才会真的初始化
        # 先在首页停一下，让站点种下 cna/__ysuid 等基础 cookie，
        # 否则直接从视频页进入会被判成异常环境（appinfo 返回空表）
        req = urllib.request.Request(
            f'http://127.0.0.1:{port}/json/new?{urllib.parse.quote("https://v.youku.com/", safe="")}',
            method='PUT')
        tab = json.loads(urllib.request.urlopen(req, timeout=15).read())
        time.sleep(3)
        ws = websocket.create_connection(tab['webSocketDebuggerUrl'], timeout=10)
        ws.settimeout(1.5)
        seq = [0]

        def send(method, params=None):
            seq[0] += 1
            ws.send(json.dumps({'id': seq[0], 'method': method, 'params': params or {}}))
            return seq[0]

        def wait_reply(req_id, budget=8):
            limit = time.time() + budget
            while time.time() < limit:
                try:
                    raw = ws.recv()
                except Exception:
                    continue
                if not raw:
                    continue
                try:
                    m = json.loads(raw)
                except Exception:
                    continue
                if m.get('id') == req_id:
                    return m
            raise RuntimeError('CDP 等响应超时')

        send('Network.enable')
        send('Page.enable')
        # 标签页自己已经开始加载，这里再导航一次，保证所有请求都在监听范围内
        send('Page.navigate', {'url': url})
        deadline = time.time() + timeout
        clicked = 0
        start = time.time()
        while time.time() < deadline and not media:
            # 页面常停在「点击播放/广告」，第 5、9、13 秒各试一次：
            # 先点 DOM 上的播放控件，再往播放器画面正中补一次真实鼠标点击
            if clicked < 3 and (time.time() - start) > (5, 9, 13)[min(clicked, 2)]:
                clicked += 1
                send('Runtime.evaluate', {'expression': _CLICK_JS, 'returnByValue': True})
                for cy in (300, 330):
                    send('Input.dispatchMouseEvent', {'type': 'mousePressed', 'x': 640, 'y': cy,
                                                      'button': 'left', 'clickCount': 1})
                    send('Input.dispatchMouseEvent', {'type': 'mouseReleased', 'x': 640, 'y': cy,
                                                      'button': 'left', 'clickCount': 1})
                continue
            try:
                raw = ws.recv()
            except Exception:
                continue
            if not raw:
                continue
            try:
                m = json.loads(raw)
            except Exception:
                continue
            method = m.get('method')
            if method == 'Network.requestWillBeSent':
                u = m['params']['request'].get('url', '')
                if _is_media(u):
                    media = u
                    break
                continue
            # 页面首屏必打 ups appinfo 接口，响应里就带整张 m3u8 清晰度表，
            # 比等播放器真正开始播更稳
            if method == 'Network.responseReceived':
                u = m['params']['response'].get('url', '')
                if 'appinfo' not in u:
                    continue
                rid = send('Network.getResponseBody',
                           {'requestId': m['params']['requestId']})
                try:
                    body = wait_reply(rid, budget=max(2, deadline - time.time()))
                except Exception:
                    continue
                cand = _pick_from_appinfo(body.get('result', {}).get('body') or '')
                if cand:
                    media = cand
                    break
        # 标题单独取一次（拿不到也不影响）
        try:
            r = wait_reply(send('Runtime.evaluate',
                                {'expression': 'document.title', 'returnByValue': True}, sid), budget=4)
            title = (r.get('result', {}).get('result', {}).get('value') or '').strip()
        except Exception:
            pass
        try:
            ws.close()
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

    if not media:
        raise RuntimeError('没抓到播放流（页面可能要求登录或弹了验证码）')
    dur = 0
    m = re.search(r'[?&]duration=(\d+)', media)
    if m:
        try:
            dur = int(m.group(1))
        except Exception:
            dur = 0
    if title:
        title = re.sub(r'\s*[-_|]\s*优酷.*$', '', title).strip()
    if not title:
        title = _page_title(url)
    vkey = re.search(r'^https?://[^/]+/([0-9A-F]+)/', media)
    exp = 18000
    me = re.search(r'[?&]expire=(\d+)', media)
    if me:
        try:
            exp = int(me.group(1))
        except Exception:
            exp = 18000
    rec = {'title': title, 'duration': dur, 'url': media,
           'referer': 'https://v.youku.com/', 'ua': UA,
           'id': vkey.group(1) if vkey else '',
           'expire': time.time() + exp - 900}
    _save_cache(rec, _vid_of(url))
    return rec


if __name__ == '__main__':
    r = youku_play_url(sys.argv[1], headed='--headed' in sys.argv)
    full = '--full' in sys.argv
    for k, v in r.items():
        print(f'{k}: {v}' if full else f'{k}: {str(v)[:160]}')