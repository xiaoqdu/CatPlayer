"""优酷：yt-dlp 对新闻/版权类视频稳定返回 -6004，改由真浏览器跑页面、网络层截 m3u8。

站点对同一出口 IP 有频控，所以：直链缓存 5 小时；入库不阻塞（PROBE_MODE='soft'）；
播放时才取流，抓不到就提示等几分钟。
"""
import os
import re
import sys

_PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PKG not in sys.path:
    sys.path.insert(0, _PKG)

NAME = '优酷'
SITES = ['youku.com']
API = 1
ORDER = 30
EXCLUSIVE = True
PROBE_MODE = 'soft'

_TTL = 18000 - 900


def _vid(u):
    m = re.search(r'id_([0-9A-Za-z=]+?)\.html', str(u or ''))
    return m.group(1) if m else ''


def match(url):
    return 'youku.com' in str(url or '').lower()


def resolve(url, ctx):
    hit = ctx.cache_get('media')
    if hit:
        ctx.log('优酷：命中直链缓存')
        return hit
    try:
        m = ctx.sniff_media(url, patterns=('.m3u8',), timeout=25)
    except Exception as e:                            # noqa: BLE001
        if '没抓到播放流' in str(e):
            raise RuntimeError('优酷临时限流，等两三分钟再点一次播放') from None
        raise
    dur = 0
    d = re.search(r'[?&]duration=(\d+)', m)
    if d:
        try:
            dur = int(d.group(1))
        except Exception:
            dur = 0
    title = ''
    try:
        from sniff import sniff_title
    except Exception:
        try:
            from ..sniff import sniff_title
        except Exception:
            sniff_title = None
    if sniff_title:
        title = sniff_title(url)
    rec = {'url': m, 'referer': 'https://v.youku.com/', 'ua': ctx.ua,
           'title': title, 'duration': dur, 'id': _vid(url),
           'protocol': 'm3u8_native', 'format_id': 'youku-cdp',
           'label': '优酷 m3u8 直链'}
    ctx.cache_set('media', rec, ttl=_TTL)
    ctx.log(f'截到流：{m.split("?")[0][:78]}')
    return rec


def probe(url, ctx):
    hit = ctx.cache_get('media')
    if hit:
        return True, (hit.get('title') or '').strip()
    return True, ''                                    # 先入库，播放时再取流