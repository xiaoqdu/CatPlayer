"""插件能用的东西都收在这里：插件拿到的 ctx 就是这个对象。

原则：插件不需要 import 主程序里的任何东西，能做的事全由 ctx 暴露。这样主程序
内部随便重构，只要 ctx 的方法签名不变，用户写的插件就不会坏。

    ctx.ua                     当前浏览器的 UA 字符串
    ctx.http_get(url, ...)     -> bytes
    ctx.http_json(url, ...)    -> dict/list
    ctx.sniff_media(url, ...)  -> 媒体地址（真浏览器跑页面，网络层截）
    ctx.cookie(url=None)       -> 'k=v; k2=v2'
    ctx.headers(url=None)      -> {'Cookie','Referer','User-Agent'}
    ctx.ytdlp(url, **opts)     -> yt-dlp 的 info dict（已按歌单登录态试过几轮）
    ctx.cache_get(key) / ctx.cache_set(key, value, ttl=...)
    ctx.log(text)              写进「播放探测日志」窗
"""
import json
import os
import re
import time
import urllib.parse
import urllib.request

try:
    from . import sniff as _sniff
except Exception:                                    # 插件以独立文件形式被加载时
    import sniff as _sniff


def _data_dir():
    base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
    d = os.path.join(base, 'CatPlayer', 'plugin_cache')
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


class PluginCtx:
    """一次取流/探活过程中的上下文。thread-safe 靠「一个插件一个实例」保证。"""

    def __init__(self, url='', raw=None, plugin='', ytdlp=None, logger=None):
        self.url = url or ''
        self.raw = raw if isinstance(raw, dict) else {}
        self.plugin = plugin or ''
        self.ua = (self.raw.get('ua') or '').strip() or _sniff.UA
        self._ytdlp = ytdlp
        self._logger = logger
        self._cache = None

    # ---- 日志 -------------------------------------------------------------
    def log(self, text):
        t = str(text)[:300]
        if self._logger:
            try:
                self._logger(t)
                return
            except Exception:
                pass
        print(f'[{self.plugin or "plugin"}] {t}', flush=True)

    # ---- 登录态 -----------------------------------------------------------
    def cookie(self, url=None):
        """插件入库时从浏览器抓下来的 cookie；没有就返回空串。"""
        return (self.raw.get('cookie') or '').strip()

    def headers(self, url=None, with_cookie=True):
        h = {'User-Agent': self.ua}
        ref = (self.raw.get('referer') or '').strip()
        if ref:
            h['Referer'] = ref
        if with_cookie:
            c = self.cookie(url)
            if c:
                h['Cookie'] = c
        return h

    # ---- 网络 -------------------------------------------------------------
    def http_get(self, url, headers=None, timeout=10):
        req = urllib.request.Request(url, headers=headers or self.headers(url))
        return urllib.request.urlopen(req, timeout=timeout).read()

    def http_json(self, url, headers=None, data=None, timeout=10):
        h = dict(headers or self.headers(url))
        body = None
        if data is not None:
            body = json.dumps(data).encode()
            h.setdefault('Content-Type', 'application/json')
        req = urllib.request.Request(url, data=body, headers=h)
        raw = urllib.request.urlopen(req, timeout=timeout).read().decode('utf-8', 'ignore')
        # 有些接口会包一层 JSONP：mtopjsonp1({...})
        m = re.match(r'^\s*[\w$.]+\((.*)\)\s*;?\s*$', raw, re.S)
        if m:
            raw = m.group(1)
        return json.loads(raw)

    def sniff_media(self, url, patterns=None, timeout=25, hosts=None,
                    warm_home=True, click_play=True, window=(1280, 800)):
        """开真浏览器跑页面，从网络层截媒体地址。

        hosts       只优先认这些域发出的流（录制生成的插件会带上）
        warm_home   先开站点首页停 3 秒养 cookie，再进详情页
        click_play  False 表示页面自己会播，不替用户点
        """
        pats = tuple(patterns or _sniff.DEFAULT_PATTERNS)
        return _sniff.sniff_media(url, patterns=pats, timeout=timeout,
                                 hosts=hosts, warm_home=warm_home,
                                 click_play=click_play, window=window)

    def ytdlp(self, url, **opts):
        if not self._ytdlp:
            raise RuntimeError('当前环境没有 yt-dlp 能力')
        return self._ytdlp(url, **opts)

    # ---- 缓存 -------------------------------------------------------------
    def _cache_path(self):
        name = re.sub(r'[^0-9A-Za-z_.-]', '_', self.plugin or 'default')
        return os.path.join(_data_dir(), f'{name}.json')

    def _load(self):
        if self._cache is None:
            try:
                with open(self._cache_path(), 'r', encoding='utf-8') as f:
                    d = json.load(f)
                self._cache = d if isinstance(d, dict) else {}
            except Exception:
                self._cache = {}
        return self._cache

    def cache_get(self, key):
        rec = self._load().get(key)
        if isinstance(rec, dict) and rec.get('expire', 0) > time.time():
            return rec.get('value')
        return None

    def cache_set(self, key, value, ttl=18000):
        d = self._load()
        d[key] = {'value': value, 'expire': time.time() + max(60, int(ttl))}
        if len(d) > 200:
            keep = sorted(d.items(), key=lambda kv: kv[1].get('expire', 0), reverse=True)[:200]
            d = dict(keep)
        self._cache = d
        try:
            with open(self._cache_path(), 'w', encoding='utf-8') as f:
                json.dump(d, f, ensure_ascii=False)
        except Exception:
            pass