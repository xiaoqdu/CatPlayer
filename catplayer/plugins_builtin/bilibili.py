"""哔哩哔哩：沿用 yt-dlp 解析（和改造前完全一样），只是套成插件形式。"""

NAME = '哔哩哔哩'
SITES = ['bilibili.com', 'b23.tv']
API = 1
ORDER = 40
EXCLUSIVE = True


def match(url):
    low = str(url or '').lower()
    return 'bilibili.com' in low or 'b23.tv' in low


def resolve(url, ctx):
    info = ctx.ytdlp(url)
    if isinstance(info, dict):
        info.setdefault('_cat_label', 'B站 yt-dlp')
    return info


def probe(url, ctx):
    info = resolve(url, ctx)
    return True, str((info or {}).get('title') or '').strip()