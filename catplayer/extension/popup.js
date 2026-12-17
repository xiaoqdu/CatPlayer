// 弹窗：显示当前页面信息 + 一键加入猫猫歌单（Chrome / Edge 通用）
const API = 'http://127.0.0.1:8765';
const SITES = [
  [/bilibili\.com/i, '哔哩哔哩'],
  [/youtube\.com|youtu\.be/i, 'YouTube'],
  [/music\.163\.com/i, '网易云音乐'],
  [/y\.qq\.com/i, 'QQ 音乐'],
  [/douyin\.com/i, '抖音'],
  [/kuaishou\.com/i, '快手'],
  [/ixigua\.com/i, '西瓜视频'],
  [/music\.apple\.com/i, 'Apple Music'],
  [/vimeo\.com/i, 'Vimeo'],
  [/weibo\.com/i, '微博'],
  [/xiaohongshu\.com/i, '小红书']
];

let current = null;
let inList = false;
let kindInfo = null;   // 后端 /classify 的结论

// 本地先粗判一次（没连上猫时也能给个提示）
function quickKind(u) {
  const low = (u || '').toLowerCase();
  if (!/^https?:/.test(low)) return { label: '不是网页链接', addable: false, hint: '只能在视频/音乐网页上用这个插件' };
  if (low.includes('/live/') || low.includes('live.bilibili')) return { label: '直播页', addable: false, hint: '直播流没法按首播放' };
  if (low.includes('modal_id=') || low.includes('/video/') || low.includes('watch?v=') || low.includes('/note/'))
    return { label: '单条视频/音频', addable: true, hint: '可以加，猫会先试着解析' };
  if (low.includes('/search') || low.includes('/results')) return { label: '搜索/发现页', addable: false, hint: '这是列表页，不是某一条内容' };
  if (low.includes('/user/') || low.includes('/@') || low.includes('/space/')) return { label: '用户主页', addable: false, hint: '主页里有很多条，请点开具体某一集再加' };
  if (low.includes('/playlist') || low.includes('list=')) return { label: '播放列表/合集', addable: true, hint: '会把第一条加进来' };
  return { label: '待判定', addable: true, hint: '猫会先解析一次再决定' };
}

function showKind(info, state) {
  const chip = document.getElementById('chip');
  const hint = document.getElementById('hint');
  chip.textContent = info.label || '未知类型';
  chip.className = 'chip ' + (state || (info.addable ? 'ok' : 'no'));
  hint.textContent = info.hint || '';
  kindInfo = info;
  const btn = document.getElementById('add');
  if (!info.addable && !inList) {
    btn.disabled = true;
    btn.textContent = '这个页面加不了';
  } else if (info.addable && !inList) {
    btn.disabled = false;
    btn.textContent = '加入歌单';
  }
}

// 去掉站内追踪参数（spm_id_from、vd_source、si 之类），yt-dlp 解析更稳
const JUNK_PARAMS = ['spm_id_from', 'vd_source', 'from', 'seid', 'share_source', 'share_medium',
  'share_plat', 'share_session_id', 'share_tag', 'share_times', 'bbid', 'ts', 'timestamp',
  'unique_k', 'spm', 'msource', 'pkg_id', 'si', 'feature', 'utm_source', 'utm_medium',
  'utm_campaign', 'wxfid', 'trackid', 'share_token', 'is_story_h5', 'app_id',
  'spm_id_from_last', 'share_from'];

function cleanUrl(u) {
  try {
    const x = new URL(u);
    JUNK_PARAMS.forEach(k => x.searchParams.delete(k));
    return x.toString();
  } catch (e) {
    return u;
  }
}

function siteOf(url) {
  try {
    const host = new URL(url).hostname.replace(/^www\./, '');
    for (const [re, name] of SITES) if (re.test(url)) return name;
    return host;
  } catch (e) {
    return '';
  }
}

function msg(text, isErr) {
  const el = document.getElementById('msg');
  el.textContent = text;
  el.className = isErr ? 'err' : '';
}

// 抓当前页的登录态：cookie（含 HttpOnly）、referer、UA。只发给本机猫，存进歌单供以后播放用。
async function gatherCtx(tab) {
  const ctx = { referer: tab.url, ua: navigator.userAgent, cookies: [] };
  try {
    const host = new URL(tab.url).hostname;
    const seen = new Set();
    const push = (arr) => {
      for (const c of (arr || [])) {
        const k = c.name + '|' + c.domain + '|' + c.path;
        if (seen.has(k)) continue;
        seen.add(k);
        ctx.cookies.push({
          name: c.name, value: c.value, domain: c.domain, path: c.path,
          expires: c.expirationDate ? Math.round(c.expirationDate) : 0,
          secure: !!c.secure, httpOnly: !!c.httpOnly
        });
      }
    };
    push(await chrome.cookies.getAll({ url: tab.url }));
    try { push(await chrome.cookies.getAll({ domain: host })); } catch (e) {}
  } catch (e) {
    /* 没给站点权限就只发 referer，猫照样能试着解析 */
  }
  return ctx;
}

async function loadTapes() {
  const sel = document.getElementById('tape');
  if (!sel) return;
  try {
    const r = await fetch(`${API}/tapes`, { cache: 'no-store' });
    const d = await r.json();
    const tapes = (d && d.tapes) || [];
    const keep = sel.value || (await chrome.storage.local.get('tape')).tape || '';
    sel.innerHTML = '';
    const zero = document.createElement('option');
    zero.value = '';
    zero.textContent = '（未命名磁带 · 自动）';
    sel.appendChild(zero);
    tapes.forEach((t) => {
      const o = document.createElement('option');
      o.value = t.id;
      o.textContent = `${t.name}（${t.count}）`;
      sel.appendChild(o);
    });
    if (keep && [...sel.options].some((o) => o.value === keep)) sel.value = keep;
    sel.onchange = () => chrome.storage.local.set({ tape: sel.value });
  } catch (e) { /* 猫没开就保持默认 */ }
}

async function init() {
  loadTapes();
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  current = tab;
  tab.url = cleanUrl(tab.url || '');
  const title = tab.title || tab.url || '';
  document.getElementById('title').textContent = title;
  document.getElementById('site').textContent = siteOf(tab.url || '');
  showKind(quickKind(tab.url || ''), 'wait');     // 先给个本地判断，别让弹窗空着
  try {
    const r = await fetch(`${API}/list`, { cache: 'no-store' });
    const list = await r.json();
    document.getElementById('status').textContent = '已连接';
    document.getElementById('status').classList.add('on');
    inList = list.some(x => x.url === tab.url);
    if (inList) {
      const btn = document.getElementById('add');
      btn.disabled = true;
      btn.textContent = '已在歌单里';
      msg('可以直接在猫那里点开听');
    }
  } catch (e) {
    msg('猫猫没启动，或本地端口 8765 没通', true);
    return;
  }
  // 猫在线：拿它的权威判断（站点名 / 类型 / 能不能加）
  try {
    const r = await fetch(`${API}/classify`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: tab.url })
    });
    const info = await r.json();
    if (info && info.label) {
      if (info.site) document.getElementById('site').textContent = info.site;
      const merged = Object.assign(quickKind(tab.url || ''), info);
      showKind(merged, inList ? 'wait' : (info.addable ? 'ok' : 'no'));
      if (inList) { document.getElementById('add').textContent = '已在歌单里'; document.getElementById('add').disabled = true; }
      msg(info.addable ? '' : '这个页面加不了：' + info.hint, !info.addable);
    }
  } catch (e) {
    /* 拿不到就用本地粗判，按钮照旧能点 */
  }
}

document.getElementById('add').addEventListener('click', async (ev) => {
  if (!current || inList) return;
  const btn = ev.currentTarget;
  btn.disabled = true;
  const old = btn.textContent;
  btn.textContent = '检测能不能播放…';
  msg('正在试解析这个链接，可能要几秒（会带上当前登录态）');
  try {
    const ctx = await gatherCtx(current);
    const tapeSel = document.getElementById('tape');
    const r = await fetch(`${API}/add`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: current.url, title: current.title || current.url, ctx,
                             tape: (tapeSel && tapeSel.value) || '' })
    });
    const data = await r.json().catch(() => ({}));
    if (r.ok && data.ok !== false) {
      const n = (ctx.cookies || []).length;
      msg(n ? `已加入歌单，连同 ${n} 条登录 cookie 一起存好了` : '已加入歌单，猫那边会提示一下');
      btn.textContent = '已在歌单里';
      inList = true;
    } else {
      btn.disabled = false;
      btn.textContent = old;
      msg('播不了，没加进歌单：' + (data.error || '取不到播放流'), true);
    }
  } catch (e) {
    btn.disabled = false;
    btn.textContent = old;
    msg('猫猫没启动，或本地端口 8765 没通', true);
  }
});

init();

// ---------------- 录制本站点 → 由猫生成一个「站点插件」 ----------------
// 录制不在弹窗里做：action 弹窗只要失焦就被销毁，用户回页面点播放的瞬间
// 录制状态机连同定时器一起没了，这是之前"点播放录制窗就关掉"的根因。
// 这里只做两件事：申请「查看网页请求」权限，然后用独立小窗打开 recorder.html。
function recMsg(text, isErr) {
  const el = document.getElementById('recmsg');
  el.textContent = text;
  el.className = isErr ? 'err' : '';
}

const REC_IDLE_TEXT = '录制本站点（自动生成插件）';

document.getElementById('rec').addEventListener('click', async (ev) => {
  const btn = ev.currentTarget;
  if (!current || !/^https?:/i.test(current.url || '')) {
    recMsg('这个页面不是普通网页，没法录', true);
    return;
  }
  btn.disabled = true;
  btn.textContent = '正在开录制窗…';
  let granted = false;
  try {
    granted = await chrome.permissions.request({ origins: ['http://*/*', 'https://*/*'] });
  } catch (e) { granted = false; }
  if (!granted) {
    recMsg('需要「查看网页请求」权限才能看到视频流地址，点了取消就录不了', true);
    btn.disabled = false;
    btn.textContent = REC_IDLE_TEXT;
    return;
  }
  try {
    await chrome.runtime.sendMessage({
      type: 'rec-open',
      tabId: current.id,
      pageUrl: current.url,
      title: current.title || ''
    });
    window.close();          // 录制窗已经接上了，弹窗可以退场
  } catch (e) {
    recMsg('打不开录制窗，重开这个弹窗再试一次', true);
    btn.disabled = false;
    btn.textContent = REC_IDLE_TEXT;
  }
});

// ---------------- 探测本页剧集：一次把整部剧的链接抓成列表 ----------------
// 有些站一集一集排下来（电视剧、番剧、专辑 MV），这页上就有全部剧集链接。
// 这里把 DOM 里的 <a> 全收上来交给猫归类，猫再开一个挑选窗让你一次加完。
const PROBE_IDLE_TEXT = '探测本页剧集（整部一次加）';

async function collectPageLinks(tabId) {
  // 老版本扩展清单里没有 scripting 权限，这时就别硬来——交给猫用浏览器渲染抓页面
  if (!chrome.scripting || !chrome.scripting.executeScript) return [];
  const grab = () => Array.from(document.querySelectorAll('a[href]')).map(
    (a) => ({
      href: a.href,
      text: (a.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 80)
    })
  );
  try {
    const [res] = await chrome.scripting.executeScript({ target: { tabId }, func: grab });
    return (res && res.result) || [];
  } catch (e) {
    // popup 的 activeTab 不够时，申请一次「读取网页内容」再试
    let granted = false;
    try {
      granted = await chrome.permissions.request({ origins: ['http://*/*', 'https://*/*'] });
    } catch (e2) { granted = false; }
    if (!granted) return [];                 // 拿不到就退回后端渲染，别把整条路堵死
    try {
      const [res] = await chrome.scripting.executeScript({ target: { tabId }, func: grab });
      return (res && res.result) || [];
    } catch (e3) { return []; }
  }
}

document.getElementById('probe').addEventListener('click', async (ev) => {
  const btn = ev.currentTarget;
  if (!current || !/^https?:/i.test(current.url || '')) {
    recMsg('这个页面不是普通网页，没法探测', true);
    return;
  }
  btn.disabled = true;
  btn.textContent = '正在扫本页链接…';
  let links = [];
  try {
    links = await collectPageLinks(current.id);
  } catch (e) {
    recMsg('扫页面失败：' + (e.message || e), true);
    btn.disabled = false;
    btn.textContent = PROBE_IDLE_TEXT;
    return;
  }
  btn.textContent = links.length
    ? `扫到 ${links.length} 条，正在归类…`
    : '页面里抓不到链接，改用浏览器渲染（要十几秒）…';
  try {
    const r = await fetch(`${API}/probe_links`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: current.url, links })
    });
    const data = await r.json().catch(() => ({}));
    if (!data || !data.found) {
      recMsg((data && data.note) || '这个页面里没找到成组的剧集链接', true);
      btn.disabled = false;
      btn.textContent = PROBE_IDLE_TEXT;
      return;
    }
    await chrome.storage.session.set({
      probe_result: {
        pageUrl: current.url,
        pageTitle: current.title || '',
        site: siteOf(current.url),
        series: data.series,
        note: data.note || ''
      }
    });
    await chrome.runtime.sendMessage({ type: 'pick-open' });
    window.close();
  } catch (e) {
    recMsg('猫猫没启动，或本地端口 8765 没通', true);
    btn.disabled = false;
    btn.textContent = PROBE_IDLE_TEXT;
  }
});
