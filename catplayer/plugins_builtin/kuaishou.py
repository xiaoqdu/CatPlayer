"""快手：yt-dlp 没有快手解析器，改读分享页自带的 photoUrl（mp4 直链）。"""
import json
import re

NAME = '快手'
SITES = ['kuaishou.com', 'chenzhongtech.com']
API = 1
ORDER = 20
EXCLUSIVE = True

_UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
       '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36')


def _photo_id(u):
    s = str(u or '')
    for pat in (r'/short-video/([A-Za-z0-9_-]{8,32})', r'/fw/photo/([A-Za-z0-9_-]{8,32})',
                r'/photo/([A-Za-z0-9_-]{8,32})', r'[?&]photoId=([A-Za-z0-9_-]{8,32})'):
        m = re.search(pat, s)
        if m:
            return m.group(1)
    if re.fullmatch(r'[A-Za-z0-9_-]{10,32}', s.strip()):
        return s.strip()
    return ''


def match(url):
    low = str(url or '').lower()
    return 'kuaishou.com' in low or 'chenzhongtech.com' in low


def resolve(url, ctx):
    pid = _photo_id(url)
    if not pid:
        raise RuntimeError('这条快手链接里没有作品 ID')
    ctx.log(f'快手专用通道：作品 {pid}（读分享页里的 photoUrl）')
    last = ''
    for page in (f'https://v.m.chenzhongtech.com/fw/photo/{pid}',
                 f'https://www.kuaishou.com/short-video/{pid}'):
        try:
            raw = ctx.http_get(page, headers={
                'User-Agent': _UA, 'Referer': 'https://www.kuaishou.com/',
                'Accept-Language': 'zh-CN,zh;q=0.9'}).decode('utf-8', 'ignore')
        except Exception as e:                        # noqa: BLE001
            last = f'{type(e).__name__}: {e}'[:90]
            ctx.log(f'页面打不开（{page.split("/")[2]}）：{last}')
            continue
        plain = raw.replace('\\u002F', '/').replace('\\/', '/')
        m = re.search(r'"photoUrl":"(https?://[^"]+?\.mp4[^"]*)"', plain)
        if not m:
            last = '页面里没有 photoUrl'
            ctx.log(f'{last}（{len(raw)} 字节）')
            continue
        purl = m.group(1).replace('\\u0026', '&')
        title = ''
        t = re.search(r'"caption":"([^"]{0,300})"', plain)
        if t:
            try:
                title = json.loads('"' + t.group(1) + '"')
            except Exception:
                title = t.group(1)
        dur = 0
        d = re.search(r'"duration":(\d+)', plain)
        if d and int(d.group(1)) > 1000:
            dur = round(int(d.group(1)) / 1000.0, 1)
        ctx.log(f'取到直链：{purl.split("?")[0][:78]}')
        return {'url': purl, 'referer': 'https://www.kuaishou.com/', 'ua': _UA,
                'title': (title or '').strip() or f'快手 {pid}', 'duration': dur,
                'id': pid, 'protocol': 'https', 'format_id': 'kuaishou-web',
                'label': '快手直链'}
    raise RuntimeError(last or '快手页面里没找到播放地址')


def probe(url, ctx):
    r = resolve(url, ctx)
    return True, (r.get('title') or '').strip()