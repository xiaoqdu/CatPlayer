"""插件扫描、排序、执行。

插件就是一个 .py 文件（也可以是一个目录带 __init__.py），里面是模块级常量 + 三个函数：

    NAME    = '某某视频'           显示名
    SITES   = ['example.com']     站点列表（界面展示、地址归类用）
    API     = 1                   接口版本
    ORDER   = 50                  越小越先，内置站点 10~30，yt-dlp 100，录制 200
    EXCLUSIVE = False             True 表示这个站只走本插件，录制器不许再生成
    PROBE_MODE = 'strict'|'soft'  入库探活：strict 失败即拒，soft 失败也放行

    def match(url) -> bool
    def resolve(url, ctx) -> dict     （返回简化流 dict，或者直接回 ctx.ytdlp() 的 info）
    def probe(url, ctx) -> (bool, str)  可选

两个目录：内置（随安装包，只读）+ 用户（%LOCALAPPDATA%\\CatPlayer\\plugins）。
用户插件同名会覆盖内置插件，方便用户改内置行为。
"""
import importlib.util
import os
import re
import sys
import time

_DIR = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(_DIR)
BUILTIN_DIR = os.path.join(_DIR, 'plugins_builtin')

_DATA = os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'CatPlayer')
USER_DIR = os.path.join(_DATA, 'plugins')
SETTINGS_PATH = os.path.join(_DATA, 'settings.json')

API = 1
DEFAULT_TIMEOUT = 30


class PluginTimeout(RuntimeError):
    pass


class Plugin:
    def __init__(self, mod, path, builtin):
        self.mod = mod
        self.path = path
        self.builtin = builtin
        self.name = str(getattr(mod, 'NAME', os.path.splitext(os.path.basename(path))[0]))
        self.sites = [str(s) for s in (getattr(mod, 'SITES', []) or [])]
        self.api = int(getattr(mod, 'API', 1) or 1)
        self.order = int(getattr(mod, 'ORDER', 50) or 50)
        self.exclusive = bool(getattr(mod, 'EXCLUSIVE', False))
        self.probe_mode = str(getattr(mod, 'PROBE_MODE', 'strict') or 'strict')
        self.error = ''
        self._match = getattr(mod, 'match', None)
        self._resolve = getattr(mod, 'resolve', None)
        self._probe = getattr(mod, 'probe', None)

    @property
    def key(self):
        return os.path.splitext(os.path.basename(self.path))[0]

    def match(self, url):
        if not callable(self._match):
            return False
        try:
            return bool(self._match(url))
        except Exception:
            return False

    def has(self, func):
        return callable(getattr(self, '_' + func, None))

    def __repr__(self):
        return f'<Plugin {self.name} order={self.order} builtin={self.builtin}>'


def _settings():
    try:
        import json
        with open(SETTINGS_PATH, 'r', encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def disabled_keys():
    v = _settings().get('plugins_disabled')
    return set(str(x) for x in (v or []))


def _load_file(path, builtin):
    name = 'catplayer_plugin_' + re.sub(r'[^0-9A-Za-z_]', '_', os.path.splitext(os.path.basename(path))[0])
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    except Exception as e:                           # noqa: BLE001
        p = Plugin.__new__(Plugin)
        p.mod = None
        p.path = path
        p.builtin = builtin
        p.name = os.path.splitext(os.path.basename(path))[0]
        p.sites, p.api, p.order = [], 0, 999
        p.exclusive, p.probe_mode = False, 'strict'
        p._match = p._resolve = p._probe = None
        p.error = f'{type(e).__name__}: {str(e)[:160]}'
        return p
    return Plugin(mod, path, builtin)


def _scan_dir(d, builtin, out, seen):
    if not os.path.isdir(d):
        return
    for ent in sorted(os.listdir(d)):
        if ent.startswith('_') or ent.startswith('.'):
            continue
        p = os.path.join(d, ent)
        if os.path.isdir(p):
            init = os.path.join(p, '__init__.py')
            if os.path.isfile(init):
                key = ent
                if key in seen:
                    continue
                seen.add(key)
                out.append(_load_file(init, builtin))
            continue
        if not ent.lower().endswith('.py'):
            continue
        key = os.path.splitext(ent)[0]
        if key in seen:
            continue
        seen.add(key)
        out.append(_load_file(p, builtin))


_CACHE = {}


def discover(force=False):
    """扫一遍两个目录。用户插件同名覆盖内置（先扫内置，后扫用户并把同名顶掉）。"""
    if _CACHE.get('list') is not None and not force:
        return _CACHE['list']
    try:
        os.makedirs(USER_DIR, exist_ok=True)
    except Exception:
        pass
    res, seen = [], set()
    _scan_dir(BUILTIN_DIR, True, res, seen)
    _scan_dir(USER_DIR, False, res, seen)
    off = disabled_keys()
    for p in res:
        p.enabled = (p.key not in off) and (0 < p.api <= API) and not p.error
    res.sort(key=lambda p: (p.order, p.name))
    _CACHE['list'] = res
    return res


def all_plugins():
    return discover()


def matched(url):
    """按 ORDER 返回所有能处理这个链接、且启用着的插件（generic 一定在最后）。"""
    return [p for p in discover() if p.enabled and p.match(url)]


def call(plugin, func, url, ctx, timeout=DEFAULT_TIMEOUT):
    """跑插件里的一个函数，带超时。插件写错只影响这一次，不会带崩主程序。"""
    import concurrent.futures as cf
    fn = getattr(plugin.mod, func, None)
    if not callable(fn):
        raise AttributeError(f'{plugin.name} 没有实现 {func}()')
    ex = cf.ThreadPoolExecutor(max_workers=1)
    try:
        return ex.submit(fn, url, ctx).result(timeout=timeout)
    except cf.TimeoutError:
        raise PluginTimeout(f'{plugin.name} {func} 超时（>{timeout}s）') from None
    finally:
        ex.shutdown(wait=False)


def owner_of(url):
    """这个域名是不是已经被某个启用着的 EXCLUSIVE 内置插件包了（录制器据此拒绝生成）。

    注意只看启用的：用户在设置里停掉内置插件后，应该允许录制接管这个站。
    """
    for p in discover():
        if p.exclusive and getattr(p, 'enabled', True) and p.match(url):
            return p
    return None


# ---------------- 录制生成的插件 ----------------
# 一个站点一个插件。插件本身是「模板」：按域名接管整个站，按每条链接各自缓存直链，
# 缓存没有/过期就重新用真浏览器嗅探一次。所以录过一次之后，这个站的新视频不用再录。

_TEMPLATE = '''"""{name} —— 由 CatPlayer 录制生成（站点模板，一个站一个插件）。

这份插件不是"只认录制那一条视频"：
    * match()  按域名接管整个站（PATTERNS 留空就是整站；想收窄就填正则）
    * resolve() 每条链接分别缓存直链，缓存没有或过期就重新嗅探
所以同一个站的新视频不用再录，直接加进歌单就能播。

{note}
"""
NAME = {name!r}
SITES = {sites!r}
PATTERNS = {patterns!r}       # 留空 = 整站接管；填正则 = 只管这些页面
API = 1
ORDER = {order}
PROBE_MODE = 'soft'           # 入库不阻塞，点播放那一刻才真取流
SNIFF_HOSTS = {hosts!r}       # 媒体流可能来自这些域（录制时见过的）
SNIFF_EXTS = {exts!r}         # 想截什么后缀
WARM_HOME = True              # 先开站点首页停 3 秒养 cookie，再去详情页
CLICK_PLAY = True             # 第 5/9/13 秒替用户点一下播放
_MEDIA_TTL = {ttl}
_SEED = {seed!r}              # 录制当时抓到的直链，过期自动作废

import re as _re
import urllib.parse as _up

# 页面源码里直接写着的播放地址（zanpiancms / maccms 那套模板都是内联 player 配置）
_MEDIA_RE = _re.compile(r'https?://[!-~]+?[.](?:m3u8|mp4)', _re.I)
_STOP = (' ', chr(9), chr(10), chr(13), chr(34), chr(39), '<', '>', ')')


def _host(u):
    try:
        return (_up.urlsplit(u).hostname or '').lower()
    except Exception:
        return ''


def match(url):
    h = _host(url)
    if not any(h == s or h.endswith('.' + s) for s in SITES):
        return False
    if not PATTERNS:
        return True
    return any(_re.search(p, url) for p in PATTERNS)


def _wrap(media, via):
    return {{'url': media, 'referer': '', 'duration': 0,
            'protocol': 'm3u8_native' if '.m3u8' in media.lower() else 'https',
            'format_id': 'recorded-' + via,
            'label': '录制直链' if via in ('seed', 'cache') else
                     ('页面直链' if via == 'static' else '浏览器嗅探')}}


def _static_media(url, ctx):
    """先不动浏览器：源码里就写着播放地址的站，直接抠出来，省掉 20 多秒嗅探。"""
    try:
        raw = ctx.http_get(url, timeout=12)
    except Exception:
        return ''
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode('utf-8', 'ignore')
    text = str(raw or '').replace(chr(92) + '/', '/')
    m = _MEDIA_RE.search(text)
    if not m:
        return ''
    out = m.group(0)
    rest = text[m.end():]
    if rest.startswith('?'):                      # 有些站把 token 放在 query 里
        j = 0
        while j < len(rest) and j < 160 and rest[j] not in _STOP:
            j += 1
        out += rest[:j]
    return out


def resolve(url, ctx):
    key = 'media|' + url
    hit = ctx.cache_get(key)
    if hit:
        ctx.log('{{}}：命中这条链接的直链缓存'.format(NAME))
        return _wrap(hit, 'cache')
    seed = _SEED.get(url) or ''
    if seed:
        ctx.cache_set(key, seed, ttl=_MEDIA_TTL)
        ctx.log('{{}}：用录制时留下的直链'.format(NAME))
        return _wrap(seed, 'seed')
    m = _static_media(url, ctx)
    if m:
        ctx.cache_set(key, m, ttl=_MEDIA_TTL)
        ctx.log('{{}}：页面源码里直接拿到直链'.format(NAME))
        return _wrap(m, 'static')
    ctx.log('{{}}：没有缓存，开浏览器嗅探（域名族 {{}} 个）'.format(NAME, len(SNIFF_HOSTS)))
    m = ctx.sniff_media(url, patterns=SNIFF_EXTS, timeout=28,
                        hosts=SNIFF_HOSTS, warm_home=WARM_HOME, click_play=CLICK_PLAY)
    ctx.cache_set(key, m, ttl=_MEDIA_TTL)
    ctx.log('{{}}：嗅探拿到流'.format(NAME))
    return _wrap(m, 'sniff')


def probe(url, ctx):
    # 录制型站点一律放行入库：真正能不能播，点播放那一刻才知道
    return True, ''
'''

_SEED_LIMIT = 40          # 每个插件最多记住多少条录制直链
_JUNK_HOSTS = ('mmstat.com', 'doubleclick.net', 'google-analytics.com',
               'googlesyndication.com', 'googleadservices.com')
_JUNK_URL_BITS = ('/log/', 'beacon', 'mmstat', '.gif', 'analytics', '/track')
# 这些二级后缀不能当成"注册域"，否则 example.com.cn 会把整个 .com.cn 都吞进来
_PUBLIC_SUFFIX2 = {'com.cn', 'net.cn', 'org.cn', 'gov.cn', 'edu.cn', 'co.uk', 'org.uk',
                   'com.hk', 'com.tw', 'com.sg', 'com.my', 'co.jp', 'co.kr', 'com.au'}


def _registrable(host):
    """取一个站点的注册域：www.example.com -> example.com。"""
    parts = (host or '').split('.')
    if len(parts) < 2:
        return host or ''
    tail2 = '.'.join(parts[-2:])
    if tail2 in _PUBLIC_SUFFIX2 and len(parts) >= 3:
        return '.'.join(parts[-3:])
    return tail2


_SUB_LABELS = ('www', 'm', 'v', 'k', 'wap', '3g', 'mip', 'music', 'video', 'mqq')


def _brand(host):
    """站点品牌标记，用来决定插件文件名：k.sina.cn 和 k.sina.com.cn 都归到 sina。"""
    parts = (host or '').lower().split('.')
    if len(parts) > 2 and parts[0] in _SUB_LABELS:
        parts = parts[1:]
    reg = _registrable('.'.join(parts))
    return (reg.split('.')[0] if reg else '') or re.sub(r'[^0-9A-Za-z_-]', '', host or '')


def _media_hosts(urls):
    """从抓到的媒体地址里提炼域名族：先给注册域（cibntv.net），再给完整 host。"""
    fam, full = [], []
    for u in urls or []:
        low = str(u).lower()
        if any(b in low for b in _JUNK_URL_BITS):
            continue
        h = (urllib_parse_host(u) or '').lower()
        if not h or any(j in h for j in _JUNK_HOSTS):
            continue
        full.append(h)
        fam.append(_registrable(h))
    out = []
    for x in fam + full:
        if x and x not in out:
            out.append(x)
    return out[:12]


def _read_recorded(path):
    """读旧插件的元数据（只做字面量解析，绝不执行文件）。"""
    try:
        import ast
        with open(path, 'r', encoding='utf-8') as f:
            tree = ast.parse(f.read())
    except Exception:
        return {}
    got = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for t in node.targets:
            if isinstance(t, ast.Name) and t.id in ('NAME', 'SITES', 'PATTERNS',
                                                    'SNIFF_HOSTS', '_SEED'):
                try:
                    got[t.id] = ast.literal_eval(node.value)
                except Exception:
                    pass
    return {'name': got.get('NAME'), 'sites': got.get('SITES'),
            'patterns': got.get('PATTERNS'), 'hosts': got.get('SNIFF_HOSTS'),
            'seed': got.get('_SEED') if isinstance(got.get('_SEED'), dict) else {}}


def recorded_path(host):
    """同一个品牌永远只有这一个插件文件（k.sina.cn 和 k.sina.com.cn 都算 sina）。"""
    brand = _brand(host) or _registrable(host) or host
    return os.path.join(USER_DIR, 'recorded_' + re.sub(r'[^0-9A-Za-z_.-]', '_', brand) + '.py')


def _write_plugin(path, name, sites, patterns, hosts, exts, seed, ttl, order, note):
    src = _TEMPLATE.format(name=name, sites=list(sites), patterns=list(patterns),
                           order=int(order), hosts=list(hosts), exts=tuple(exts),
                           ttl=int(ttl), seed=dict(seed), note=note)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(src)
    return path


def save_recorded(url, media_url='', title='', ttl=18000, order=200, hits=None):
    """把一次录制落成「站点插件」，返回 (路径, 站点域名, 是否合并了旧的)。

    同一家站点已经录过就合并（补域名族、补直链、更新显示名），不会生成第二个文件。
    """
    host = ''
    try:
        host = (urllib_parse_host(url) or '').lower()
    except Exception:
        host = ''
    if not host:
        raise ValueError('这个链接取不到域名，没法生成插件')

    os.makedirs(USER_DIR, exist_ok=True)
    path = recorded_path(host)
    existed = os.path.isfile(path)
    old = _read_recorded(path) if existed else {}

    sites = [str(s) for s in (old.get('sites') or [])] or [host]
    # 同时记完整 host 和注册域：www./m./v. 这些子域都算同一个站
    for s in (host, _registrable(host)):
        if s and s not in sites:
            sites.append(s)
    patterns = list(old.get('patterns') or [])

    hosts = [str(h) for h in (old.get('hosts') or [])]
    for h in _media_hosts([media_url] + list(hits or [])):
        if h not in hosts:
            hosts.append(h)
    hosts = hosts[:16]

    seed = dict(old.get('seed') or {})
    media_url = (media_url or '').strip()
    if media_url:
        seed[str(url)] = media_url
    while len(seed) > _SEED_LIMIT:                      # 只留最近的
        seed.pop(next(iter(seed)))

    name = (old.get('name') or '').strip() or (title or host).strip()[:40]
    exts = ('.m3u8',) if '.m3u8' in media_url.lower() else ('.m3u8', '.mp4', '.flv')
    note = ('录这条的时候抓到的是 M3U8 直链，已经先存着，能秒播。'
            if media_url else
            '这次没抓到能用的直链，直接走嗅探；等你在真机上播一次就会开始缓存。')
    _write_plugin(path, name, sites, patterns, hosts, exts, seed, ttl, order, note)
    discover(force=True)
    return path, host, bool(existed)

def urllib_parse_host(url):
    import urllib.parse
    return urllib.parse.urlsplit(str(url)).hostname or ''


def user_dir():
    try:
        os.makedirs(USER_DIR, exist_ok=True)
    except Exception:
        pass
    return USER_DIR


def migrate_legacy():
    """把录制插件收敛成「一家站点一个文件」。

    处理两种历史遗留：
      1. v1.3.0 的旧模板——一条视频一个插件、直链写死、按完整 host 命名
      2. 新模板但文件名不是品牌名（recorded_sina.cn.py 和 recorded_sina.com.cn.py 并存的）
    文件不删，挪到 plugins/_legacy/ 留底，确认没问题可以自己清理。
    """
    if not os.path.isdir(USER_DIR):
        return []
    plans = {}
    for ent in sorted(os.listdir(USER_DIR)):
        if not ent.lower().endswith('.py') or ent.startswith('_'):
            continue
        path = os.path.join(USER_DIR, ent)
        try:
            with open(path, 'r', encoding='utf-8') as f:
                src = f.read()
        except Exception:
            continue
        is_new = 'SNIFF_HOSTS' in src
        if not is_new and '_MEDIA_KIND' not in src:
            continue                                  # 用户自己写的插件，不碰
        meta = _read_recorded(path)
        sites = [str(s) for s in (meta.get('sites') or []) if s]
        if not sites:
            continue
        target = recorded_path(sites[0])
        if os.path.abspath(target) == os.path.abspath(path):
            continue                                  # 名字已经规范
        plans.setdefault(target, []).append((path, meta))

    moved = []
    for target, items in plans.items():
        base = _read_recorded(target) if os.path.isfile(target) else {}
        name = (base.get('name') or '').strip()
        sites = [str(s) for s in (base.get('sites') or [])]
        hosts = [str(h) for h in (base.get('hosts') or [])]
        patterns = list(base.get('patterns') or [])
        seed = dict(base.get('seed') or {})
        for path, m in items:
            if not name and m.get('name'):
                name = str(m['name']).strip()
            for s in (m.get('sites') or []):
                if s and s not in sites:
                    sites.append(s)
            for h in (m.get('hosts') or []):
                if h and h not in hosts:
                    hosts.append(h)
            for k, v in (m.get('seed') or {}).items():
                if k and v:
                    seed.setdefault(k, v)
        if not sites:
            continue
        try:
            _write_plugin(target, name or sites[0], sites, patterns, hosts[:16],
                          ['.m3u8', '.mp4', '.flv'], seed, 18000, 200,
                          '这是自动合并出来的站点插件：同一品牌下的多个域名归到了一起，'
                          '以后这个站的新视频不用再录。')
        except Exception:
            continue
        bdir = os.path.join(USER_DIR, '_legacy')
        try:
            os.makedirs(bdir, exist_ok=True)
        except Exception:
            pass
        for path, _ in items:
            try:
                import shutil
                shutil.move(path, os.path.join(bdir, os.path.basename(path)))
                moved.append(os.path.basename(path))
            except Exception:
                pass
    if moved:
        discover(force=True)
    return moved

def site_labels():
    """给 classify_url / site_of 用的 (正则, 显示名) 列表，由插件汇总。"""
    out = []
    for p in discover():
        if not p.sites:
            continue
        pats = []
        for s in p.sites:
            esc = re.escape(s).replace(r'\.', r'\.')
            pats.append(esc)
        out.append(('|'.join(pats), p.name))
    return out