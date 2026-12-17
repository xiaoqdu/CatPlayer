"""插件模板 —— 复制到 %LOCALAPPDATA%\\CatPlayer\\plugins\\ 下改名就能用。

一个插件就是一个 .py 文件，主程序按下面的规则加载：
  NAME        显示名
  SITES       站点列表（界面展示、链接归类用）
  API         接口版本，当前写 1
  ORDER       越小越先被尝试：内置 10~40，yt-dlp 100，自己写的建议 60~90 或 200
  EXCLUSIVE   True 表示"这个站只归我管"，录制器不会再给它生成插件
  PROBE_MODE  'strict' 探活失败就不许入库；'soft' 失败也先收下（取流贵、有频控的站用）

  match(url) -> bool              这个链接归不归我
  resolve(url, ctx) -> dict       要么返回简化流，要么直接 return ctx.ytdlp(url)
  probe(url, ctx) -> (bool, str)  可选，不写就用 resolve 探活

ctx 能用的东西（不用 import 主程序）：
  ctx.ua                           UA 字符串
  ctx.http_get(url, headers=None, timeout=10) -> bytes
  ctx.http_json(url, headers=None, data=None, timeout=10) -> dict
  ctx.sniff_media(url, patterns=('.m3u8',), timeout=25) -> 媒体地址（开真浏览器截）
  ctx.cookie()                    插件入库时抓到的 cookie
  ctx.headers()                   {'Cookie','Referer','User-Agent'}
  ctx.ytdlp(url)                  yt-dlp 的完整 info（自动按歌单登录态试几轮）
  ctx.cache_get(key) / ctx.cache_set(key, value, ttl=18000)
  ctx.log(text)                   写进「播放探测日志」窗

简化流 dict 的字段：
  url（必填）、referer、ua、title、duration、id、
  protocol（'https' 或 'm3u8_native'）、format_id、label
"""

NAME = '示例站点'
SITES = ['example.com']
API = 1
ORDER = 60
EXCLUSIVE = False
PROBE_MODE = 'soft'


def match(url):
    from urllib.parse import urlsplit
    try:
        h = (urlsplit(url).hostname or '').lower()
    except Exception:
        return False
    return h == 'example.com' or h.endswith('.example.com')


def resolve(url, ctx):
    # 1) 直链有缓存就先用（注意站点直链通常带 expire，缓存期别给太长）
    m = ctx.cache_get('media')
    if m:
        return {'url': m, 'referer': url, 'ua': ctx.ua, 'duration': 0,
                'protocol': 'm3u8_native', 'label': '缓存直链'}

    # 2) 光看 HTML / 接口拿不到，就让真浏览器跑一遍，从网络层截
    m = ctx.sniff_media(url, patterns=('.m3u8', '.mp4'), timeout=25)
    ctx.cache_set('media', m, ttl=18000)
    return {'url': m, 'referer': url, 'ua': ctx.ua, 'duration': 0,
            'protocol': 'm3u8_native' if '.m3u8' in m.lower() else 'https',
            'label': '浏览器嗅探'}


def probe(url, ctx):
    # 'soft' 模式下返回值不影响入库，这里只用来提前拿标题
    hit = ctx.cache_get('media')
    return True, '' if not hit else ''