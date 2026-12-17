"""通用媒体嗅探：开一个真浏览器，让页面自己跑播放器，从网络层截媒体地址。

为什么要有这一层：有些站点（优酷就是）的播放地址是页面里的 JS 现算签名拿到的，
纯 HTTP 反推不出来，yt-dlp 也会被服务端以 -6004 之类的理由拒掉；但让真浏览器跑一遍
页面，播放器自己会请求 m3u8/mp4，我们在 CDP 网络层把它截下来就行——不需要懂算法。

插件体系里，插件只写一行 ctx.sniff_media(url)，启动浏览器、点播放、等出流、清理
进程全在这里。「扩展录制」生成的长尾插件走的也是它。

对外只有一个函数：sniff_media(url, ...) -> str，失败抛 RuntimeError。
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
try:
    import websocket  # noqa: E402
except Exception:                                    # 打包缺依赖时给出人话
    websocket = None

CHROME_PATHS = [
    r'C:\Program Files\Google\Chrome\Application\chrome.exe',
    os.path.expandvars(r'%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe'),
    r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
]
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36')

DEFAULT_PATTERNS = ('.m3u8', '.mp4', '.flv')

# 页面常停在「点击播放」或者盖着一层广告，隔几秒点一次：先点 DOM 上的播放控件，
# 再往画面正中补两次真实鼠标点击（有些播放器的按钮在 canvas 里，DOM 点不到）
_CLICK_JS = """
(function () {
  var sels = ['.ykplayer .btn-play', '.ykplayer .ykp-btn', '.play-btn', '.bofang',
              '.xgplayer-play', '.vjs-big-play-button', '[class*="play"][class*="btn"]',
              '[class*="play-btn"]', 'video'];
  for (var i = 0; i < sels.length; i++) {
    var el = document.querySelector(sels[i]);
    if (el) { try { el.click(); } catch (e) {} }
  }
  var v = document.querySelector('video');
  if (v) { try { v.muted = true; v.play(); } catch (e) {} return 'video'; }
  return 'none';
})()
"""


def find_browser():
    for p in CHROME_PATHS:
        if os.path.isfile(p):
            return p
    raise RuntimeError('找不到 Chrome/Edge，嗅探取流需要本机装一个 Chromium 内核浏览器')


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


def _origin(url):
    try:
        p = urllib.parse.urlsplit(url)
        return f'{p.scheme}://{p.netloc}/'
    except Exception:
        return ''


def _is_media(u, patterns):
    low = u.lower()
    if not any(p in low for p in patterns):
        return False
    # 统计/埋点接口里也常带 .mp4 字样，排除掉
    if 'mmstat.com' in low or '/log/' in low or 'beacon' in low:
        return False
    return low.startswith('http')


def _host_ok(u, hosts):
    """媒体地址是不是来自这些域（录制时见过的域名族）。"""
    try:
        h = (urllib.parse.urlsplit(u).hostname or '').lower()
    except Exception:
        return False
    for x in hosts:
        x = str(x).strip().lower().lstrip('.')
        if x and (h == x or h.endswith('.' + x)):
            return True
    return False


def sniff_media(url, patterns=DEFAULT_PATTERNS, timeout=25, headed=False,
                warm_home=True, click_at=(5, 9, 13), window=(1280, 800),
                hosts=None, click_play=True):
    """打开页面，截一条媒体地址回来。

    patterns    想截的后缀，默认 m3u8/mp4/flv
    warm_home   先在站点首页停一下再进详情页——直接进详情页有些站会判成异常环境
                （表现为接口返回空表、永不出流），代价是多 3 秒
    click_at    第几秒点一次播放，按顺序取
    hosts       优先只认这些域发出的流（录制插件带来）。前 45% 的时间里只用它们，
                之后放宽到全量——换 CDN、广告视频混进来时两边都照顾得到
    click_play  False 表示不替用户点播放（页面本身自动播的站）
    """
    strict_hosts = [str(h).strip() for h in (hosts or []) if str(h).strip()]
    if websocket is None:
        raise RuntimeError('嗅探组件缺失（websocket-client 没打进包）')
    exe = find_browser()
    port = _free_port()
    profile = os.path.join(tempfile.gettempdir(), 'catplayer_sniff_%d' % port)
    cmd = [exe, f'--remote-debugging-port={port}', f'--user-data-dir={profile}',
           '--no-first-run', '--no-default-browser-check', '--mute-audio',
           f'--window-size={window[0]},{window[1]}',
           '--autoplay-policy=no-user-gesture-required',
           '--disable-blink-features=AutomationControlled', 'about:blank']
    if not headed:
        cmd.insert(1, '--headless=new')
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=(0x08000000 if os.name == 'nt' else 0))
    media = ''
    try:
        end = time.time() + 15
        ver = None
        last = None
        while time.time() < end:
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/json/version',
                                            timeout=1.5) as r:
                    ver = json.loads(r.read())
                break
            except Exception as e:                   # noqa: BLE001
                last = e
                time.sleep(0.3)
        if not ver:
            raise RuntimeError('浏览器没起来（端口 %s，%r）' % (port, last))

        home = _origin(url) if warm_home else ''
        first = home or url
        req = urllib.request.Request(
            f'http://127.0.0.1:{port}/json/new?{urllib.parse.quote(first, safe="")}',
            method='PUT')
        tab = json.loads(urllib.request.urlopen(req, timeout=15).read())
        if home:
            time.sleep(3)                            # 种基础 cookie（cna/__ysuid 那类）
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
        # 标签页自己已经在加载，再导航一次，保证所有请求都在监听范围内
        send('Page.navigate', {'url': url})
        start = time.time()
        deadline = start + timeout
        relax_at = start + max(6, timeout * 0.45)   # 域名族放宽到全量的时间点
        clicked = 0
        fallback = ''
        while time.time() < deadline:
            if click_play and clicked < len(click_at) and \
                    (time.time() - start) > click_at[min(clicked, len(click_at) - 1)]:
                clicked += 1
                send('Runtime.evaluate', {'expression': _CLICK_JS, 'returnByValue': True})
                for cy in (int(window[1] * 0.38), int(window[1] * 0.42)):
                    send('Input.dispatchMouseEvent', {'type': 'mousePressed', 'x': window[0] // 2,
                                                      'y': cy, 'button': 'left', 'clickCount': 1})
                    send('Input.dispatchMouseEvent', {'type': 'mouseReleased', 'x': window[0] // 2,
                                                      'y': cy, 'button': 'left', 'clickCount': 1})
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
            if m.get('method') != 'Network.requestWillBeSent':
                continue
            u = m['params']['request'].get('url', '')
            if not _is_media(u, patterns):
                continue
            if not strict_hosts or _host_ok(u, strict_hosts):
                media = u
                break
            if not fallback:
                fallback = u                     # 域名族之外的先记着
            if time.time() >= relax_at:
                break                            # 放宽时间到了，用它
        if not media:
            media = fallback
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
        raise RuntimeError('没抓到播放流（页面可能要求登录、弹了验证码，或者被站点限流了）')
    return media.replace('\\/', '/')


def page_eval(url, expression, wait=6, headed=False, window=(1400, 900)):
    """打开页面等它渲染完，在页面里执行一段 JS 并取回结果（剧集列表就是这样抓的）。

    和 sniff_media 用的是同一套浏览器基础设施，只是这里不盯网络、只等渲染完执行表达式。
    返回 expression 的字符串结果；失败抛 RuntimeError。
    """
    if websocket is None:
        raise RuntimeError('渲染组件缺失（websocket-client 没打进包）')
    exe = find_browser()
    port = _free_port()
    profile = os.path.join(tempfile.gettempdir(), 'catplayer_eval_%d' % port)
    cmd = [exe, f'--remote-debugging-port={port}', f'--user-data-dir={profile}',
           '--no-first-run', '--no-default-browser-check', '--mute-audio',
           f'--window-size={window[0]},{window[1]}',
           '--disable-blink-features=AutomationControlled', 'about:blank']
    if not headed:
        cmd.insert(1, '--headless=new')
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=(0x08000000 if os.name == 'nt' else 0))
    out = ''
    try:
        end = time.time() + 15
        ver = None
        last = None
        while time.time() < end:
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/json/version',
                                            timeout=1.5) as r:
                    ver = json.loads(r.read())
                break
            except Exception as e:                   # noqa: BLE001
                last = e
                time.sleep(0.3)
        if not ver:
            raise RuntimeError('浏览器没起来（端口 %s，%r）' % (port, last))
        req = urllib.request.Request(
            f'http://127.0.0.1:{port}/json/new?{urllib.parse.quote(url, safe="")}',
            method='PUT')
        tab = json.loads(urllib.request.urlopen(req, timeout=15).read())
        ws = websocket.create_connection(tab['webSocketDebuggerUrl'], timeout=10)
        ws.settimeout(2.0)
        seq = [0]

        def send(method, params=None):
            seq[0] += 1
            ws.send(json.dumps({'id': seq[0], 'method': method, 'params': params or {}}))
            return seq[0]

        send('Page.enable')
        send('Page.navigate', {'url': url})
        time.sleep(max(1, wait))                     # 等首屏 + 剧集列表渲染
        rid = send('Runtime.evaluate', {'expression': expression,
                                        'returnByValue': True, 'awaitPromise': True})
        limit = time.time() + 15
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
            if m.get('id') != rid:
                continue
            res = (m.get('result') or {}).get('result') or {}
            out = res.get('value') or ''
            if isinstance(out, (dict, list)):
                out = json.dumps(out, ensure_ascii=False)
            break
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
    return out if isinstance(out, str) else str(out)


_COLLECT_LINKS_JS = """
(function () {
  var out = [], as = document.querySelectorAll('a[href]');
  for (var i = 0; i < as.length && out.length < 3000; i++) {
    var a = as[i];
    var t = (a.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 80);
    out.push({href: a.href, text: t});
  }
  return JSON.stringify(out);
})()
"""


def render_links(url, wait=7):
    """真浏览器渲染一遍再把 <a> 收回来（前端渲染的剧集页只能这么抓）。"""
    import json as _json
    raw = page_eval(url, _COLLECT_LINKS_JS, wait=wait)
    try:
        data = _json.loads(raw) if raw else []
    except Exception:
        data = []
    return [x for x in data if isinstance(x, dict) and x.get('href')]


def sniff_title(url, timeout=10):
    """普通 HTTP 拉一次页面标题，不碰播放器、不触发取流频控。"""
    try:
        req = urllib.request.Request(str(url), headers={'User-Agent': UA})
        html = urllib.request.urlopen(req, timeout=timeout).read().decode('utf-8', 'ignore')
        m = re.search(r'<title[^>]*>(.*?)</title>', html, re.S)
        if m:
            t = re.sub(r'\s*[-_|]\s*(优酷|哔哩哔哩|爱奇艺|腾讯视频).*$', '', m.group(1))
            return t.strip()[:120]
    except Exception:
        pass
    return ''


if __name__ == '__main__':
    print(sniff_media(sys.argv[1], headed='--headed' in sys.argv))