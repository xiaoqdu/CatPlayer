"""实时搜索：输入片名 → 全网找可播页面 → 认出剧集/电影 → 交给主程序入库。

三层结构（谁先能用用谁）：
  L1 规则层   pagetools.find_episodes —— 便宜、零幻觉，多数字幕站直接命中
  L2 本地模型  Ollama 上的 qwen3-vl —— 结构奇葩的站点兜底，输出严格 JSON
  L3 浏览器     sniff.render_links / sniff_media —— 前端渲染页与取流只能靠真浏览器

本模块不 import PySide6，也不写歌单；只负责「给出了什么」，
入库、提示、重试调度都在 main.py 的 SearchManager 里，便于单测与命令行调试。

设计约定：
- 只把「裁剪后的候选链接列表」喂给模型，绝不喂整页 HTML——4B/8B 看不见的东西编不出来，
  但看得见的也爱乱改，所以每条返回的 url 都必须逐字出现在候选里（白名单校验）。
- 站点一旦被规则或模型解析成功，就把「怎么认出这部剧」写进 search_sites.json，
  下次同一站直接走缓存，不再花几十秒等模型。站点库越用越准。
"""

import json
import os
import re
import ssl
import time
import urllib.parse
import urllib.request

import pagetools

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')

# 搜索结果里出现的站点：这些不是「播放页」，直接跳过，省得浪费时间探测
SKIP_HOSTS = (
    'baidu.com', 'zhihu.com', 'douban.com', 'wikipedia.org', 'so.com',
    'sogou.com', 'bing.com', 'microsoft.com', 'google.com', '163.com',
    'sina.com.cn', 'weibo.com', 'bilibili.com', 'ixigua.com', 'toutiao.com',
    'taobao.com', 'jd.com', 'tmall.com', 'pianku', 'maoyan.com', 'mtime.com',
    'ys5.cdn', 'baike', 'csdn.net', 'jianshu.com',
)
# 站内搜索页 / 列表页：认不出具体某一部，跳过
SKIP_PATH_RE = re.compile(r'/(search|so|s/|vodsearch|vodshow|list|category)'
                          r'|[?&](wd|q|s|keyword|kw|search)=', re.I)


def _ssl_ctx():
    c = ssl.create_default_context()
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    return c


_CTX = _ssl_ctx()


def http_get(url, timeout=12, referer=''):
    """普通 HTTP 拉一次，返回 (html, final_url)；失败抛异常由调用方处理。"""
    headers = {'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9',
               'Accept': 'text/html,application/xhtml+xml,*/*;q=0.8'}
    if referer:
        headers['Referer'] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as r:
        raw = r.read()
        enc = 'utf-8'
        m = re.search(r'charset=([\w-]+)', r.headers.get('Content-Type') or '')
        if m:
            enc = m.group(1)
        else:
            m = re.search(rb'charset=["\']?([\w-]+)', raw[:3000])
            if m:
                enc = m.group(1).decode('ascii', 'ignore')
        try:
            text = raw.decode(enc, 'ignore')
        except LookupError:
            text = raw.decode('utf-8', 'ignore')
        return text, r.geturl()


def _host(url):
    try:
        return (urllib.parse.urlsplit(url).hostname or '').lower()
    except Exception:
        return ''


def _host_skipped(url):
    h = _host(url)
    if not h:
        return True
    return any(h == x or h.endswith('.' + x) for x in SKIP_HOSTS)


# ---------------------------------------------------------------- L0 搜索

def _bing_query(qtext, timeout=12):
    url = ('https://cn.bing.com/search?q=' + urllib.parse.quote(qtext) +
           '&setlang=zh-CN&count=30')
    html, _ = http_get(url, timeout=timeout)
    out = []
    for b in re.findall(r'<li class="b_algo".*?</li>', html, re.S):
        m = re.search(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not m:
            continue
        u = _html_unescape(m.group(1))
        t = _html_unescape(re.sub(r'<[^>]+>', '', m.group(2))).strip()
        if u.startswith('http'):
            out.append({'title': t[:120], 'url': u})
    return out


def _bing_results(title, timeout=12):
    q = title if re.search(r'(在线观看|全集|免费观看)', title) else title + ' 在线观看'
    return _bing_query(q, timeout=timeout)


def supported_hosts(limit=12):
    """已经装了插件的站点域名。这些站有专门的解析器，搜到就能播，优先用。

    按插件 order 排（主流站靠前），只取前 limit 个——定向搜索是每个域名都要发一条
    site: 查询，全取会慢得离谱。去掉 www. 前缀以减少重复。
    """
    try:
        import plugins as _pl
    except Exception:
        return []
    out = []
    try:
        for p in _pl.discover():
            if not getattr(p, 'enabled', True):
                continue
            for s in (getattr(p, 'sites', None) or []):
                s = (s or '').strip().lower()
                if s.startswith('www.'):
                    s = s[4:]
                if s and '.' in s and s not in out:
                    out.append(s)
    except Exception:                                # noqa: BLE001
        pass
    return out[:limit]


def _is_supported(url, hosts):
    h = _host(url)
    return any(h == x or h.endswith('.' + x) for x in hosts)


def site_search(title, hosts, timeout=12):
    """只在插件支持的站点里搜。用 Bing 的 (site:a OR site:b) 语法，三个域名一条查询。"""
    hosts = [h for h in hosts if h and '.' in h]
    out, seen = [], set()
    for i in range(0, len(hosts), 4):
        grp = hosts[i:i + 4]
        q = '(' + ' OR '.join('site:' + h for h in grp) + ') ' + title + ' 在线观看'
        try:
            got = _bing_query(q, timeout=timeout)
        except Exception:                            # noqa: BLE001
            got = []
        for r in got:
            u = r['url'].split('#')[0]
            if u not in seen:
                seen.add(u)
                out.append(r)
    return out


def _html_unescape(s):
    import html as _h
    return _h.unescape(s or '')


def web_search(title, timeout=12):
    """整网搜索，返回候选页面（按可信度粗排）。搜不到返回空列表。

    先按片名搜；一条都没解析出来（多半是被反爬挡了）就换一种说法再试一次。
    """
    raw = []
    for q in (title, title + ' 电视剧'):
        try:
            raw = _bing_results(q, timeout=timeout)
        except Exception:                            # noqa: BLE001
            raw = []
        if raw:
            break
    cands = []
    seen = set()
    for r in raw:
        u = r['url'].split('#')[0]
        if u in seen:
            continue
        seen.add(u)
        if _host_skipped(u):
            continue
        if SKIP_PATH_RE.search(urllib.parse.urlsplit(u).path + '?' +
                               (urllib.parse.urlsplit(u).query or '')):
            continue
        cands.append(r)
    return _rank(cands, title)


def _rank(cands, title):
    """排序：标题里带「在线观看/全集/电视剧」的、路径短的（多半是详情/目录页）优先。"""
    def score(r):
        s = 0.0
        t = r.get('title') or ''
        for kw, w in (('在线观看', 3), ('全集', 3), ('免费', 1), ('电视剧', 2),
                      ('电影', 2), ('高清', 1)):
            if kw in t:
                s += w
        p = urllib.parse.urlsplit(r['url'])
        s += max(0, 3 - len([x for x in p.path.split('/') if x]))
        if re.search(r'(play|vplay|vodplay)', p.path, re.I):
            s -= 1.5          # 单集播放页价值低，目录页更有用
        return -s
    return sorted(cands, key=score)


def candidate_pages(results, per_host=2, limit=8):
    """同域最多留几条，防止一个站刷屏。"""
    out, cnt = [], {}
    for r in results:
        h = _host(r['url'])
        if cnt.get(h, 0) >= per_host:
            continue
        cnt[h] = cnt.get(h, 0) + 1
        out.append(r)
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- L1 规则

# 分集地址有时只写在 JS 数据里，不在 <a> 里（聚美榜就是这样），从 HTML 原文补一遍
_EP_PATH_RE = re.compile(r'''["'(](/?[A-Za-z0-9_\-]+/(\d+)/(\d+)\.html)["')]''')


def _augment_links(html, base, links):
    """把 HTML 原文里「同一条剧路径下的第N集地址」补进候选，防止少数几集。"""
    have = {(l.get('href') or '') for l in links}
    groups = {}
    for m in _EP_PATH_RE.finditer(html or ''):
        rel, sid = m.group(1), m.group(2)
        groups.setdefault(sid, set()).add(rel)
    if not groups:
        return links
    _sid, rels = max(groups.items(), key=lambda kv: len(kv[1]))
    if len(rels) < 2:
        return links
    host = urllib.parse.urlsplit(base).netloc
    out = list(links)
    for rel in sorted(rels):
        u = urllib.parse.urljoin(base, '/' + rel)
        if urllib.parse.urlsplit(u).netloc != host or u in have:
            continue
        out.append({'href': u, 'text': ''})
        have.add(u)
    return out


def static_probe(url, timeout=12):
    """静态抓一次页面并用规则引擎认集数。前端渲染站会返回 found=0。"""
    html, final = http_get(url, timeout=timeout)
    links = pagetools.links_from_html(html, final)
    # 先把站内分类导航（/sortlist/ 之类）剔掉，否则这类「链接长得一模一样」的导航
    # 会以高分组抢走「最佳剧集表」的位置，把真正的分集挤掉
    links = [l for l in links
             if not _NAV_PATH.search(urllib.parse.urlsplit(l.get('href') or '').path or '')
             and not any(w in (l.get('text') or '') for w in NAV_WORDS)]
    links = _augment_links(html, final, links)
    res = pagetools.find_episodes(final, links)
    res['_links'] = links
    res['_final'] = final
    res['_html'] = html
    return res


# 站内导航文字：这类「集」其实是本页锚点，不是分集
NAV_WORDS = ('立即观看', '分集剧情', '演员表', '幕后花絮', '热播榜单', '剧情介绍',
             '首页', '登录', '注册', '更多', '排行榜', '播放列表', '评论',
             # 站内分类导航：聚美榜把「电影/电视/综艺/动漫/短剧…」全当成了分集
             '电影', '电视', '综艺', '动漫', '短剧', '记录片', '纪录片',
             '国产剧', '港台剧', '韩国剧', '日本剧', '欧美剧', '海外剧', '泰国剧',
             '喜剧片', '爱情片', '动作片', '科幻片', '恐怖片', '战争片', '剧情片',
             '动画片', '大陆综艺', '港台综艺', '日韩综艺', '欧美综艺',
             '国产动漫', '港台动漫', '日韩动漫', '欧美动漫', '专题', '标签', '全部影片')

# 分类/列表类路径：这些目录下的一堆链接长得一样，但都是导航不是分集
_NAV_PATH = re.compile(r'/(sortlist|sort|lists?|types?|categor(?:y|ies)|tags?|labels?|'
                       r'columns?|nav|channel)/', re.I)


def _tmpl(u):
    """把 URL 里的数字抹掉，得到「分集模板」：同模板才像同一部剧的分集。"""
    p = urllib.parse.urlsplit(u).path or ''
    return re.sub(r'\d+', '*', p.lower())


def _valid_series(items):
    """硬校验：锚点、重复路径、非 http、导航文字、模板不一致都当误报。

    返回 (是否可信, 原因)。甄嬛传专题站曾把 #feed/#article 当成 12 集，
    7B 模型也曾把 rss/so.xml 当成第 77 集——不加这道闸就会往磁带里灌垃圾。
    """
    if len(items) < 2:
        return False, '少于 2 集'
    paths = set()
    for it in items:
        u = it.get('url') or ''
        if '#' in u:
            return False, '站内锚点'
        p = urllib.parse.urlsplit(u)
        if not p.scheme.startswith('http'):
            return False, '非 http 链接'
        if _BAD_EXT.search(u):
            return False, '资源文件'
        key = (p.netloc + p.path).lower()
        if key in paths:
            return False, '路径重复'
        paths.add(key)
        t = it.get('title') or ''
        if any(w in t for w in NAV_WORDS):
            return False, '导航文字'
        # 纯短标题（2~5 个字、不带数字）多半是导航栏目，不是分集
        if 2 <= len(t) <= 5 and not any(ch.isdigit() for ch in t):
            return False, f'标题不像分集（{t}）'
    # 分类页整片都是 /sortlist/ 这种导航，先整体排掉
    nav_hits = sum(1 for it in items if _NAV_PATH.search(urllib.parse.urlsplit(it['url']).path or ''))
    if nav_hits >= max(2, len(items) * 0.8):
        return False, '全是分类导航链接'
    # 集号必须像集号：从 1 附近开始、不像页码、缺号不多
    eps = []
    for it in items:
        try:
            eps.append(int(str(it.get('ep')).strip()))
        except Exception:
            continue
    if len(eps) >= 2:
        eps.sort()
        if eps[0] > 2:
            return False, f'集号不从 1 开始（最小第 {eps[0]} 集，像是页面 ID）'
        if eps[-1] > 999:
            return False, f'集号大得不像电视剧（最大 {eps[-1]}）'
        gaps = sum(1 for a, b in zip(eps, eps[1:]) if b - a > 1)
        if gaps > max(2, len(eps) // 8):
            return False, f'集号缺口太多（{gaps} 处）'
    # 模板一致性：至少 80% 的条目共享同一个路径模板
    from collections import Counter
    c = Counter(_tmpl(it['url']) for it in items)
    _top, cnt = c.most_common(1)[0]
    if cnt / len(items) < 0.8:
        return False, '链接模板不一致'
    return True, ''


def _series_items(res, fallback_title=''):
    """把 find_episodes 的结果转成入库条目（已过滤导航/锚点）。"""
    items = []
    for s in res.get('series') or []:
        u = s.get('url') or ''
        if not u or '#' in u:
            continue
        t = (s.get('title') or '').strip()
        if any(w in t for w in NAV_WORDS):
            continue
        items.append({'url': u, 'title': t or
                      f"{fallback_title} 第{s.get('ep') or ''}集",
                      'ep': s.get('ep'),
                      'source': s.get('source') or '',
                      'lines': [l for l in (s.get('lines') or []) if l.get('url')]})
    # 有些站的分集地址只有长数字 ID（/play/<剧ID>/<9位ID>.html），_ep_of 认不出集号。
    # 这种整组都没有集号的情况，按 ID 升序补成 1..N，否则一盘剧全是「第集」。
    if len(items) >= 2 and all(not it.get('ep') for it in items):
        def _tail_num(it):
            for seg in reversed(re.split(r'[/?#&=]', (it.get('url') or '').rstrip('/'))):
                seg = re.sub(r'\.\w+$', '', seg)
                if seg.isdigit():
                    return int(seg)
            return 0
        items.sort(key=_tail_num)
        for i, it in enumerate(items, 1):
            it['ep'] = i
            it['title'] = f'{fallback_title} 第{i}集'
    return items


# ---------------------------------------------------------------- L2 本地模型

def ollama_alive(base='http://127.0.0.1:11434', timeout=3):
    try:
        with urllib.request.urlopen(base.rstrip('/') + '/api/tags',
                                    timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


LLM_PROMPT = (
    '下面是一个视频网站详情页里所有可点击链接，每行格式：\n'
    '#序号 文字 | 地址\n'
    '判断它是电影还是电视剧，并指出哪些行是分集。只输出 JSON，不要解释：\n'
    '{"kind":"series","title":"片名","eps":[[序号,集号],...]}\n'
    '要求：\n'
    '1. 序号必须原样来自下面列表；集号是整数，同一集只留一条；\n'
    '2. 只挑真正的分集链接，导航/演员表/首页/排行榜不要；\n'
    '3. 找不到分集就输出 {"kind":"movie","title":"...","eps":[]}。\n\n'
)


_EP_TEXT = re.compile(r'(第\s*\d+\s*[集话期回]|EP?\s*\d+|S\d+\s*E\d+|^\d{1,4}$)', re.I)
_BAD_EXT = re.compile(r'\.(xml|rss|json|css|js|jpe?g|png|gif|ico|svg|mp4|m3u8)(\?|#|$)', re.I)
_BAD_TEXT = re.compile(r'(rss|订阅|首页|登录|注册|返回|排行|搜索)', re.I)


def _pick_candidates(links, limit=120):
    """给模型的候选：只留「文字里带集号特征」的链接，最多 limit 条。

    8B/7B 喂 100+ 条完整 URL 时，光是读 prompt 就把上下文吃光，
    模型要么截断、要么直接把进程跑崩；挑 40~60 条最像分集的足够判断。
    """
    rows = []
    for x in (links or []):
        t = (x.get('text') or '').strip().replace('\n', ' ')
        h = (x.get('href') or '').strip()
        if not h or not t or len(t) > 24 or '#' in h:
            continue
        if _BAD_EXT.search(h) or _BAD_TEXT.search(t):
            continue
        s = 2 if _EP_TEXT.search(t) else (1 if re.search(r'\d', t) else 0)
        rows.append((s, t, h))
    strong = [r for r in rows if r[0] >= 2]
    if len(strong) >= 10:
        rows = strong
    elif not strong:
        rows = [r for r in rows if r[0] >= 1]
    rows = rows[:limit]
    return [(t, h) for _s, t, h in rows]


def llm_parse(url, links, model='qwen2.5vl:7b', base='http://127.0.0.1:11434',
              timeout=300, max_chars=5000):
    """把候选链接按行号喂给本地模型，让它只回「哪几行是第几集」。

    只回行号是为了把输出压到几百字符：让 8B 抄 76 条完整 URL 时，输出加思考
    能到 1.6 万 token，12G 卡直接崩（llama-server terminated）。
    行号方案输出量小一个数量级，崩的概率低，也能天然做白名单校验。
    """
    import urllib.error

    picked = _pick_candidates(links)
    if len(picked) < 3:
        return None
    lines, idx_map = [], {}
    for i, (t, h) in enumerate(picked, 1):
        idx_map[i] = h
        lines.append(f'#{i} {t} | {h[:70]}')
    body = '\n'.join(lines)[:max_chars]
    prompt = LLM_PROMPT + '页面：' + url + '\n\n' + body

    payload = {'model': model,
               # 思考型模型的 content 会一直为空，必须显式关掉；
               # qwen3-vl:8b 的模板不吃这套（强制思考），所以默认用 qwen2.5vl:7b。
               'messages': [{'role': 'user', 'content': '/no_think\n' + prompt}],
               'stream': False, 'format': 'json', 'think': False,
               'keep_alive': '30m',
               'options': {'temperature': 0, 'num_ctx': 8192}}
    req = urllib.request.Request(
        base.rstrip('/') + '/api/chat',
        data=json.dumps(payload).encode(),
        headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read().decode('utf-8', 'ignore'))
    msg = out.get('message') or {}
    txt = (msg.get('content') or '').strip()
    if not txt:
        # 兜底：万一思考没关掉，答案可能在 thinking 末尾
        txt = (msg.get('thinking') or '').strip()
    try:
        d = json.loads(txt)
    except Exception:
        m = re.search(r'\{.*\}', txt, re.S)
        if not m:
            return None
        try:
            d = json.loads(m.group(0))
        except Exception:
            return None
    if not isinstance(d, dict):
        return None

    eps, bad, seen = [], 0, set()
    for pair in (d.get('eps') or d.get('episodes') or []):
        i = n_ = None
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            try:
                i, n_ = int(pair[0]), int(pair[1])
            except Exception:
                continue
        elif isinstance(pair, dict):
            # 兼容旧格式：{"ep":1,"url":"..."}
            u0 = str(pair.get('url') or '').strip()
            try:
                n_ = int(pair.get('ep'))
            except Exception:
                continue
            i = next((k for k, v in idx_map.items() if v == u0), None)
            if i is None:
                bad += 1
                continue
        else:
            continue
        u = idx_map.get(i)
        if not u:                 # 序号不在候选里 = 模型编的
            bad += 1
            continue
        if n_ in seen:
            continue
        seen.add(n_)
        eps.append({'ep': n_, 'title': f'第{n_}集', 'url': u, 'lines': []})
    eps.sort(key=lambda x: x['ep'])
    return {'kind': str(d.get('kind') or ('series' if eps else 'movie')),
            'title': str(d.get('title') or '')[:60],
            'episodes': eps, 'dropped': bad}


def _llm_items(parsed, fallback_title=''):
    items = []
    for e in parsed.get('episodes') or []:
        items.append({'url': e['url'], 'title': e.get('title') or
                      f"{fallback_title} 第{e['ep']}集", 'ep': e.get('ep'),
                      'source': '', 'lines': []})
    return items


# ---------------------------------------------------------------- 站点缓存

class SiteCache:
    """站点 → 上次是怎么认出剧集的。命中就省掉模型和渲染。"""

    def __init__(self, path):
        self.path = path
        self.data = {}
        try:
            with open(path, 'r', encoding='utf-8') as f:
                d = json.load(f)
            if isinstance(d, dict):
                self.data = d
        except Exception:
            self.data = {}

    def get(self, host):
        return self.data.get(host)

    def put(self, host, info):
        if not host:
            return
        info = dict(info or {})
        info['at'] = int(time.time())
        self.data[host] = info
        self.save()

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path) or '.', exist_ok=True)
            with open(self.path, 'w', encoding='utf-8') as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
        except Exception:
            pass


# ---------------------------------------------------------------- 一次完整搜索

class Cfg:
    """从 settings 里取一份配置，缺省值都是能直接跑的。"""

    def __init__(self, d=None):
        d = dict(d or {})
        self.model = d.get('search_model') or 'qwen2.5vl:7b'
        self.use_llm = bool(d.get('search_llm', True))
        self.ollama = (d.get('search_ollama') or 'http://127.0.0.1:11434').rstrip('/')
        self.max_pages = int(d.get('search_max_pages') or 4)
        self.render = bool(d.get('search_render', True))
        self.render_wait = int(d.get('search_render_wait') or 7)
        self.max_retry = int(d.get('search_max_retry') or 0)      # 0 = 一直重试
        self.retry_sec = int(d.get('search_retry_sec') or 600)


def search_once(title, cfg=None, log=None, cache=None, stop=None, verify=None,
                ensure_plugin=None):
    """跑一次完整搜索。返回：

    {'ok': bool, 'kind': 'series'|'movie', 'title': str,
     'items': [{url,title,source,lines}], 'via': 'rule'|'llm'|'cache',
     'page': 命中的页面, 'note': 说明, 'tried': 探测过的站点数}

    stop 是可选的 callable() -> bool，用于用户取消。
    verify 是可选的 callable(url) -> (ok, msg)，用来抽查首集能不能播。
    ensure_plugin 是可选的 callable(url, title) -> str，命中一个没插件的站点时
    先给它生成插件再入库；返回一句说明（失败就抛异常，不影响入库）。
    """
    cfg = cfg or Cfg()
    say = log or (lambda _m: None)
    t0 = time.time()

    def _stopped():
        return bool(stop and stop())

    def _check_first(items):
        """首集能不能播：必须过，没过这一站就不要。失败重试一次，滤掉偶发抖动。"""
        if verify is None or not items:
            return True, ''
        last = ''
        for _ in range(2):
            try:
                ok, why = verify(items[0]['url'])
            except Exception as e:                   # noqa: BLE001
                ok, why = False, str(e)[:60]
            if ok:
                return True, ''
            last = (why or '拿不到可播地址')[:60]
            time.sleep(0.6)
        return False, last

    def _pluginize(url):
        """这站原来没插件就现做一个，做完这条路以后就不用再靠页面直链硬抠。"""
        if not ensure_plugin:
            return
        try:
            note = ensure_plugin(url, title)
            if note:
                say(f'    这站原来没有插件，已自动生成：{note}')
        except Exception as e:                       # noqa: BLE001
            say(f'    自动生成插件失败（不影响入库）：{str(e)[:50]}')

    # ---- 第一轮：插件已经支持、有专门解析器的站点，这些站搜到就能直接播
    hosts = supported_hosts()
    pages, seen_pages, tried_hosts = [], set(), 0
    if hosts:
        say(f'第一轮：只搜插件支持的 {len(hosts)} 个站点（{"、".join(hosts[:5])}…）')
        try:
            raw1 = [r for r in site_search(title, hosts) if _is_supported(r['url'], hosts)]
        except Exception as e:                       # noqa: BLE001
            raw1 = []
            say(f'  插件站点定向搜索失败：{str(e)[:50]}')
        raw1 = [r for r in raw1 if not _host_skipped(r['url']) and
                not SKIP_PATH_RE.search(urllib.parse.urlsplit(r['url']).path +
                                        (urllib.parse.urlsplit(r['url']).query or ''))]
        tried_hosts = len(raw1)
        for p in candidate_pages(_rank(raw1, title), per_host=2, limit=cfg.max_pages):
            if p['url'] not in seen_pages:
                seen_pages.add(p['url'])
                pages.append(p)
        say(f'  插件站点命中 {tried_hosts} 条，挑出 {len(pages)} 个页面')

    # ---- 第二轮：整网搜索，补插件没覆盖的站
    try:
        results = web_search(title)
    except Exception:                                # noqa: BLE001
        results = []
    more = [p for p in candidate_pages(results, per_host=2, limit=cfg.max_pages)
            if p['url'] not in seen_pages]
    if more:
        seen_pages.update(p['url'] for p in more)
        pages.extend(more)
    say(f'搜索「{title}」：整网 {len(results)} 条结果，共 {len(pages)} 个待探测页面')
    if not pages:
        return {'ok': False, 'note': '搜索引擎没有返回可用站点', 'tried': 0,
                'items': [], 'kind': '', 'title': title, 'via': ''}

    tried, last_note = 0, ''
    rejects = []           # 认出剧集但首集没通过探活的站点：一律不入库，只用于报原因
    for i, p in enumerate(pages):
        if _stopped():
            return {'ok': False, 'note': '已取消', 'tried': tried,
                    'items': [], 'kind': '', 'title': title, 'via': ''}
        tried += 1
        page = p['url']
        host = _host(page)
        say(f'[{i + 1}/{len(pages)}] 探测 {host}')

        # --- 站点缓存：上次这个站是怎么认的，直接按同样的套路再来一次
        cached = (cache.get(host) if cache else None)
        # --- L1 静态
        try:
            res = static_probe(page)
        except Exception as e:
            say(f'    页面打不开：{str(e)[:60]}')
            last_note = f'{host} 打不开'
            continue

        final = res.get('_final') or page
        found = res.get('found', 0)
        if found >= 2:
            items = _series_items(res, title)
            okv, why = _valid_series(items)
            if okv:
                say(f'    规则层命中：{len(items)} 集，抽查首集能不能播…')
                okp, why = _check_first(items)
                if not okp:
                    say(f'    首集播不了（{why}），这一站不收，继续找别的站')
                    last_note = f'{host} 认出 {len(items)} 集，但首集播不了'
                    rejects.append({'host': host, 'count': len(items), 'why': why,
                                    'page': final, 'via': 'rule'})
                    continue
                if cache:
                    cache.put(host, {'via': 'rule', 'pattern': res.get('pattern') or '',
                                     'page': final, 'count': len(items)})
                _pluginize(items[0]['url'])
                return {'ok': True, 'kind': 'series',
                        'title': title,
                        'items': items, 'via': 'rule', 'page': final,
                        'note': f'{len(items)} 集，规则层识别',
                        'tried': tried, 'elapsed': round(time.time() - t0, 1)}
            say(f'    规则层结果不可信（{why}），换站点继续')

        # --- 前端渲染后再用规则试一次
        rlinks = []
        if cfg.render:
            try:
                import sniff
                say('    规则层没命中，开浏览器渲染一遍（约 10 秒）')
                rlinks = sniff.render_links(final, wait=cfg.render_wait)
            except Exception as e:
                say(f'    渲染失败：{str(e)[:60]}')
                rlinks = []
            if rlinks and not _stopped():
                try:
                    res2 = pagetools.find_episodes(final, rlinks)
                except Exception:
                    res2 = {'found': 0}
                if res2.get('found', 0) >= 2:
                    items = _series_items(res2, title)
                    okv2, why2 = _valid_series(items)
                    if okv2:
                        say(f'    规则层（渲染后）命中：{len(items)} 集，抽查首集…')
                        okp2, why2b = _check_first(items)
                        if not okp2:
                            say(f'    首集播不了（{why2b}），这一站不收，继续找别的站')
                            last_note = f'{host} 认出 {len(items)} 集，但首集播不了'
                            rejects.append({'host': host, 'count': len(items),
                                            'why': why2b, 'page': final,
                                            'via': 'rule'})
                            continue
                        if cache:
                            cache.put(host, {'via': 'rule', 'need_render': True,
                                             'pattern': res2.get('pattern') or '',
                                             'page': final, 'count': len(items)})
                        _pluginize(items[0]['url'])
                        return {'ok': True, 'kind': 'series', 'title': title,
                                'items': items, 'via': 'rule', 'page': final,
                                'note': f'{len(items)} 集，渲染后规则识别',
                                'tried': tried,
                                'elapsed': round(time.time() - t0, 1)}
                    say(f'    渲染后结果不可信（{why2}），换站点继续')

        # --- L2 本地模型
        if cfg.use_llm and not _stopped():
            src = rlinks or res.get('_links') or []
            name = cfg.model
            if cached and cached.get('via') == 'llm':
                name = cfg.model
            say(f'    规则层没结果，交给本地模型 {name}（{len(src)} 条候选链接）')
            try:
                parsed = llm_parse(final, src, model=cfg.model, base=cfg.ollama)
            except Exception as e:
                say(f'    模型调用失败：{str(e)[:80]}')
                parsed = None
            if parsed and len(parsed.get('episodes') or []) >= 2:
                items = _llm_items(parsed, title)
                okv3, why3 = _valid_series(items)
                if not okv3:
                    say(f'    模型结果不可信（{why3}），换站点继续')
                    last_note = f'{host} 模型结果不可信'
                    continue
                drop = parsed.get('dropped') or 0
                say(f'    模型认出 {len(items)} 集' +
                    (f'（丢弃 {drop} 条编造的链接）' if drop else '') + '，抽查首集…')
                okp3, why3b = _check_first(items)
                if not okp3:
                    say(f'    首集播不了（{why3b}），这一站不收，继续找别的站')
                    last_note = f'{host} 认出 {len(items)} 集，但首集播不了'
                    rejects.append({'host': host, 'count': len(items), 'why': why3b,
                                    'page': final, 'via': 'llm'})
                    continue
                if cache:
                    cache.put(host, {'via': 'llm', 'pattern': '', 'page': final,
                                     'count': len(items), 'model': cfg.model})
                _pluginize(items[0]['url'])
                return {'ok': True, 'kind': 'series',
                        'title': parsed.get('title') or title,
                        'items': items, 'via': 'llm', 'page': final,
                        'note': f'{len(items)} 集，本地模型识别', 'tried': tried,
                        'elapsed': round(time.time() - t0, 1)}

        # --- 电影：单页单条（先验一次能不能播，不能播就换下一个候选）
        if _looks_like_movie(final, title, res):
            if verify is not None:
                try:
                    playable, why = verify(final)
                except Exception as e:
                    playable, why = False, str(e)[:60]
                if not playable:
                    say(f'    像电影但播不了（{why}），换站点继续')
                    last_note = f'{host} 播不了'
                    continue
            say('    判为电影（单条，已验证可播）')
            if cache:
                cache.put(host, {'via': 'movie', 'page': final})
            _pluginize(final)
            return {'ok': True, 'kind': 'movie', 'title': title,
                    'items': [{'url': final, 'title': title, 'source': host,
                               'lines': []}],
                    'via': 'movie', 'page': final, 'note': '电影，单条入库',
                    'tried': tried, 'elapsed': round(time.time() - t0, 1)}

        last_note = f'{host} 没认出剧集'
        say(f'    {last_note}')

    if rejects:
        best = max(rejects, key=lambda r: r['count'])
        say(f'共 {len(rejects)} 个站点认出了剧集，但首集都没通过探活，一律不入库')
        say(f'  最接近的是 {best["host"]}：{best["count"]} 集，原因 {best["why"]}')
        return {'ok': False,
                'note': f'认出 {best["count"]} 集但首集播不了（{best["why"]}），未入库',
                'items': [], 'kind': 'series', 'title': title, 'via': '',
                'rejects': rejects, 'tried': tried,
                'elapsed': round(time.time() - t0, 1)}
    return {'ok': False, 'note': last_note or '所有候选站点都没认出剧集',
            'tried': tried, 'items': [], 'kind': '', 'title': title, 'via': '',
            'elapsed': round(time.time() - t0, 1)}


_MOVIE_HINT = re.compile(r'(电影|高清|HD|正片|完整版)', re.I)
_PLAY_PATH = re.compile(r'(play|vplay|vodplay|/video/|v_show|/watch)', re.I)


def _looks_like_movie(final, title, res):
    """保守判断：只有像播放页/正片页才认成电影，避免把「剧集详情页只显示1集」误判。"""
    path = urllib.parse.urlsplit(final).path or ''
    html = res.get('_html') or ''
    head = html[:6000]
    m = re.search(r'<title[^>]*>(.*?)</title>', head, re.S | re.I)
    page_title = _html_unescape(re.sub(r'<[^>]+>', '', m.group(1))) if m else ''
    if not page_title:
        return False
    if title[:4] and title[:4] not in page_title:
        return False
    # 页面上只要写了「第N集 / 全N集 / 共N集 / 更新至 / 剧集」，就绝不可能是电影。
    # 优酷 v_show 这种剧集详情页曾经因为路径像播放页被判成「电影，单条入库」。
    if re.search(r'(第\s*\d{1,3}\s*[集话期]|全\s*\d{1,3}\s*集|共\s*\d{1,3}\s*集|'
                 r'更新至|剧集|分集|电视剧)', head):
        return False
    if _PLAY_PATH.search(path) and res.get('found', 0) <= 1:
        if re.search(r'/v_show/|/album/|/cover/', path):     # 剧集容器页，不是单片
            return False
        return True
    if _MOVIE_HINT.search(page_title) and re.search(r'(正片|完整版|HD)', page_title):
        return True
    return False


if __name__ == '__main__':
    import sys
    q = sys.argv[1] if len(sys.argv) > 1 else '流浪地球'
    cfg = Cfg({'search_llm': '--no-llm' not in sys.argv})
    r = search_once(q, cfg, log=lambda m: print(m, flush=True))
    print(json.dumps({k: v for k, v in r.items() if k != 'items'},
                     ensure_ascii=False, indent=1))
    print('items:', len(r.get('items') or []))
    for it in (r.get('items') or [])[:5]:
        print('  ', it['title'], it['url'][:90])