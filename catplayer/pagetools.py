"""页面链接探测：从一张剧集页/列表页里，把「同一部剧的每一集」找出来。

分工：扩展负责把页面上的 <a> 收集上来（那是 JS 渲染之后的真实 DOM，静态抓页面拿不到），
后端只做归类——把链接按「路径模板」聚合，同一个模板下有一串只有编号不同的链接，
基本就是这个剧的剧集表。这样不用给每个站点写规则，通用性够用。
"""
import re
from urllib.parse import urlsplit

JUNK_Q = re.compile(r'^(utm_|spm|from=|share|vd_|bbid|ts=|si=|feature|wxfid|msource|'
                    r'pkg_id|seid|unique_k|trackid|is_story)', re.I)

_TXT_JUNK = ('下一页', '上一页', '首页', '登录', '注册', '下载', '客户端', '更多',
             '排行榜', '帮助', '关于我们', '隐私', '反馈', '广告', '举报', '版权',
             '返回顶部', '展开', '收起', '上一集下一集')

_EP_PATTERNS = (
    re.compile(r'第\s*(\d{1,4})\s*[集话話期回]'),        # 第12集 / 第3话
    re.compile(r'\bEP?\s*[.．:：]?\s*(\d{1,4})\b', re.I),  # EP12 / E12 / ep.12
    re.compile(r'^(\d{1,4})$'),                          # 纯数字 "12"
    # "2限免" "3会员" "12正片"：数字后面挂了个权限标签，也是集号
    re.compile(r'^(\d{1,4})\s*(?:限免|限定|会员|VIP|免费|正片|预告|PV|HD|高清)$', re.I),
    re.compile(r'[\[\(【]\s*(\d{1,4})\s*[\]\)】]'),        # [12]
)

_TITLE_TAIL = re.compile(r'\s*(?:限免|限定|会员|VIP|免费|正片|预告|独家|高清)\s*$', re.I)

_NAV_HINT = ('/login', '/register', '/help', '/about', '/privacy', '/download',
             '/search', '/user/', '/member/', '/space/', '/@')

# 「更新至第12话」「共24集」这类是累计信息，不是这一条的集号，判集数前先抹掉
_TOTAL_RE = re.compile(r'(?:更新至|已更新至|更新到|全|共)\s*\d{1,4}\s*[集话話期回]')


def _clean_query(q):
    """只留能区分内容、且带数字的参数，把追踪参数扔掉。"""
    keep = []
    for part in (q or '').split('&'):
        if not part or '=' not in part:
            continue
        k, _, v = part.partition('=')
        if JUNK_Q.match(k + '='):
            continue
        keep.append((k, v))
    return keep


def _tpl(seg):
    """把路径/参数里的编号抽象掉：ep123456 -> ep*，第 3 段数字 -> *。"""
    s = re.sub(r'[0-9]+', '*', seg)
    s = re.sub(r'[0-9a-fA-F]{12,}', '*', s)
    return s


def _key(u):
    """同族链接的指纹：host + 去掉编号的路径 + 带数字的查询参数。"""
    try:
        p = urlsplit(u)
    except Exception:
        return ''
    host = (p.netloc or '').lower()
    path = _tpl(p.path or '/')
    qk = []
    for k, v in _clean_query(p.query):
        if re.search(r'\d', v or ''):
            qk.append(k + '=' + _tpl(v))
    qk.sort()
    return host + path + ('?' + '&'.join(qk) if qk else '')


def _ep_of(text, href):
    """从链接文字或地址里猜集数，猜不到返回 0。"""
    t = _TOTAL_RE.sub(' ', (text or '')).strip()
    for pat in _EP_PATTERNS:
        m = pat.search(t)
        if m:
            try:
                return int(m.group(1))
            except Exception:
                pass
    # 地址里最后一段纯数字（/ep/12、/play/12.html）
    tail = re.split(r'[/?#&=]', (href or '').rstrip('/'))
    for seg in reversed(tail):
        seg = re.sub(r'\.\w+$', '', seg)
        if seg.isdigit() and len(seg) <= 4:
            return int(seg)
    return 0


def _host_of(u):
    try:
        h = (urlsplit(u).hostname or '').lower()
    except Exception:
        return ''
    return h[4:] if h.startswith('www.') else h


def _same_site(a, b):
    try:
        ha = (urlsplit(a).hostname or '').lower()
        hb = (urlsplit(b).hostname or '').lower()
    except Exception:
        return False
    if not ha or not hb:
        return False
    if ha == hb:
        return True
    strip = lambda h: '.'.join(h.split('.')[-2:])          # noqa: E731
    return strip(ha) == strip(hb)


def _title_of(raw, u):
    t = re.sub(r'\s+', ' ', (raw or '')).strip()
    t = _TITLE_TAIL.sub('', t).strip()
    if not t:
        t = u.rstrip('/').rsplit('/', 1)[-1] or u
    return t[:60]


def find_episodes(page_url, links, max_items=200, min_group=2):
    """links: [{'href': 'https://...', 'text': '第01集'}, ...]（扩展从 DOM 收上来的）

    返回：
        {ok, found, series:[{url, title, ep}], pattern, note}
    """
    seen, buckets = {}, {}
    for it in (links or []):
        if not isinstance(it, dict):
            continue
        u = str(it.get('href') or '').strip()
        raw = str(it.get('text') or '')
        if not u.lower().startswith(('http://', 'https://')):
            continue
        if u == page_url:
            continue
        low = u.lower()
        if any(h in low for h in _NAV_HINT):
            continue
        if any(j in raw for j in _TXT_JUNK):
            continue
        if len(raw) > 80:                                   # 简介、正文里混进来的链接
            continue
        k = _key(u)
        if not k:
            continue
        ep = _ep_of(raw, u)
        if u in seen:
            # 同一个地址在页面上常出现两次：顶部「立即播放」按钮（没集号）+ 下面的集号按钮。
            # 先到的那个可能正是没集号的，这里用后面的真集号补回去，否则第 1 集会被丢掉。
            old = seen[u]
            if old['ep'] == 0 and ep > 0:
                old['ep'] = ep
                old['title'] = _title_of(raw, u)
            continue
        item = {'url': u, 'title': _title_of(raw, u), 'ep': ep,
                'foreign': not _same_site(u, page_url)}
        seen[u] = item
        buckets.setdefault(k, []).append(item)

    groups = []
    for k, items in buckets.items():
        if len(items) < min_group:
            continue
        with_ep = sum(1 for x in items if x['ep'] > 0)
        ep_word = sum(1 for x in items if re.search(r'[集话話期回]|EP', x['title'], re.I))
        score = with_ep * 6 + ep_word * 2 + len(items) * 0.5
        if with_ep == 0:
            score *= 0.2        # 一条集号都没有的组，多半是推荐位/导航，不当作剧集表
        if all(x.get('foreign') for x in items):
            score *= 0.4        # 整组都在站外（广告/外链），只当备用线路的候选
        groups.append({'key': k, 'count': len(items), 'items': items, 'score': score,
                       'eps': {x['ep'] for x in items if x['ep'] > 0}})

    if not groups:
        return {'ok': True, 'found': 0, 'series': [], 'pattern': '',
                'note': '这个页面里没找到成组的剧集链接（可能是无限滚动还没加载完，'
                        '或者剧集是靠脚本异步拉取的）'}

    groups.sort(key=lambda g: g['score'], reverse=True)
    best = groups[0]
    items = best['items']
    # 同一集重复出现（封面 + 标题各一个链接）按集数去重
    if any(x['ep'] for x in items):
        uniq, seen_ep = [], set()
        for x in sorted(items, key=lambda y: (y['ep'] or 9999)):
            if x['ep'] and x['ep'] in seen_ep:
                continue
            if x['ep']:
                seen_ep.add(x['ep'])
            uniq.append(x)
        items = uniq
    # 组里大半条目都带集号时，把没集号的「花絮/周年回顾/混剪」从剧集表里剔掉
    if sum(1 for x in items if x['ep'] > 0) >= max(3, int(len(items) * 0.5)):
        items = [x for x in items if x['ep'] > 0]
    if len(items) > max_items:
        items = items[:max_items]

    for x in items:
        x['lines'] = []

    # 别的组里出现的「同一集」= 另一条线路，挂到这条记录上（一条记录多链接）
    main_eps = {x['ep'] for x in items if x['ep'] > 0}
    if len(main_eps) >= 2:
        done = set()
        for g in groups[1:]:
            if len(main_eps & g['eps']) < 2:
                continue                     # 集号对不上两部戏，别混进来
            for x in g['items']:
                if not x['ep'] or x['ep'] not in main_eps:
                    continue
                for m in items:
                    if m['ep'] != x['ep'] or x['url'] == m['url']:
                        continue
                    if (x['url'], m['url']) in done:
                        continue
                    if x['url'] in [l['url'] for l in m['lines']]:
                        continue
                    done.add((x['url'], m['url']))
                    m['lines'].append({'url': x['url'], 'source': _host_of(x['url'])})

    series = [{'url': x['url'], 'title': x['title'], 'ep': x['ep'],
               'source': _host_of(x['url']), 'lines': x['lines']} for x in items]
    lines_n = sum(len(x['lines']) for x in items)
    note = ''
    if len(series) < 3:
        note = (f'只认出 {len(series)} 条，可能页面还没加载完整——'
                f'先往下滚一滚让剧集列表出来，再点一次探测')
    elif lines_n:
        note = f'{len(series)} 集，另有 {lines_n} 条备用线路（同一集的不同来源）'
    groups_out = [{'count': g['count'], 'pattern': g['key']} for g in groups[:3]]
    return {'ok': True, 'found': len(series), 'series': series, 'lines': lines_n,
            'pattern': best['key'], 'other_groups': groups_out, 'note': note}


_A_TAG = re.compile(r'<a\b[^>]*?href\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                    re.I | re.S)


def links_from_html(html, base_url):
    """兜底：后端自己拉一次 HTML 解 <a>（扩展拿不到 DOM 时用）。"""
    from urllib.parse import urljoin
    out = []
    for href, inner in _A_TAG.findall(html or ''):
        href = href.strip()
        if not href or href.startswith(('#', 'javascript:', 'mailto:')):
            continue
        text = re.sub(r'<[^>]+>', ' ', inner)
        text = re.sub(r'&nbsp;?', ' ', text)
        out.append({'href': urljoin(base_url, href), 'text': text})
    return out