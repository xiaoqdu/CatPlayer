"""抖音：yt-dlp 过不了 web 接口的签名校验，让真浏览器跑一遍、截 aweme/detail 拿 play_addr。"""
import os
import re
import sys

_PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PKG not in sys.path:
    sys.path.insert(0, _PKG)

NAME = '抖音'
SITES = ['douyin.com', 'iesdouyin.com']
API = 1
ORDER = 10
EXCLUSIVE = True


def _aweme_id(u):
    s = str(u or '')
    for pat in (r'modal_id=(\d{15,25})', r'/video/(\d{15,25})', r'/note/(\d{15,25})',
                r'[?&]vid=(\d{15,25})', r'item_ids=(\d{15,25})'):
        m = re.search(pat, s)
        if m:
            return m.group(1)
    if re.fullmatch(r'\d{15,25}', s.strip()):
        return s.strip()
    return ''


def match(url):
    low = str(url or '').lower()
    return 'douyin.com' in low or 'iesdouyin' in low


def resolve(url, ctx):
    try:
        import dy_probe
    except Exception:
        from . import dy_probe                          # noqa: F401
    vid = _aweme_id(url)
    if not vid:
        raise RuntimeError('这条抖音链接里没有视频 ID')
    ctx.log(f'抖音专用通道：无头浏览器打开 /video/{vid} 截播放地址')
    r = dy_probe.douyin_play_url(vid)
    ctx.log(f'截到直链：{r["url"].split("?")[0][:78]}')
    return {'url': r['url'], 'referer': r.get('referer') or 'https://www.douyin.com/',
            'ua': r.get('ua') or ctx.ua, 'title': (r.get('title') or '').strip(),
            'duration': r.get('duration') or 0, 'id': r.get('id') or vid,
            'protocol': 'https', 'format_id': 'douyin-cdp', 'label': '抖音 CDP 直链'}


def probe(url, ctx):
    r = resolve(url, ctx)
    return True, (r.get('title') or '').strip()