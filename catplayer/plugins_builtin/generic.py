"""兜底：任何链接最后都交给 yt-dlp 试一轮（网易云、YouTube、Vimeo 这些全靠它）。

ORDER 给到 100，排在抖音/快手/优酷/B站之后、用户录制的插件之前——能秒开的就不
让用户去等十几秒的浏览器嗅探。
"""

NAME = '通用（yt-dlp）'
SITES = []
API = 1
ORDER = 100


def match(url):
    return str(url or '').lower().startswith('http')


def resolve(url, ctx):
    return ctx.ytdlp(url)


def probe(url, ctx):
    info = resolve(url, ctx)
    return True, str((info or {}).get('title') or '').strip()