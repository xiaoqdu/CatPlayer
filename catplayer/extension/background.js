// 后台：快捷键 Alt+Shift+A 直接把当前标签页丢进猫猫歌单，不弹窗。
// 图标上出一个小角标（✓ / !）作为回执，Chrome 和 Edge 都支持。
const API = 'http://127.0.0.1:8765';

const JUNK_PARAMS = ['spm_id_from', 'vd_source', 'from', 'seid', 'share_source', 'share_medium',
  'share_plat', 'share_session_id', 'share_tag', 'share_times', 'bbid', 'ts', 'timestamp',
  'unique_k', 'spm', 'msource', 'pkg_id', 'si', 'feature', 'utm_source', 'utm_medium',
  'utm_campaign', 'wxfid'];

function cleanUrl(u) {
  try {
    const x = new URL(u);
    JUNK_PARAMS.forEach(k => x.searchParams.delete(k));
    return x.toString();
  } catch (e) {
    return u;
  }
}

async function classify(url) {
  try {
    const r = await fetch(`${API}/classify`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url })
    });
    return await r.json();
  } catch (e) {
    return null;
  }
}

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
  } catch (e) {}
  return ctx;
}

async function addTab(tab) {
  if (!tab || !/^https?:/i.test(tab.url || '')) {
    return { ok: false, error: '当前页面不是普通网页' };
  }
  const ctx = await gatherCtx({ url: cleanUrl(tab.url), title: tab.title });
  const r = await fetch(`${API}/add`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url: cleanUrl(tab.url), title: tab.title || tab.url, ctx })
  });
  return await r.json().catch(() => ({ ok: r.ok }));
}

function badge(text, color) {
  chrome.action.setBadgeBackgroundColor({ color });
  chrome.action.setBadgeText({ text });
  setTimeout(() => chrome.action.setBadgeText({ text: '' }), 1600);
}

chrome.commands.onCommand.addListener(async (cmd) => {
  if (cmd !== 'add-current-page') return;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  badge('…', '#F2A759');       // 正在检测能不能播
  try {
    // 先问一句"这是什么类型的链接"，明显不能播的（主页/搜索页）就不用等解析了
    const cls = await classify(cleanUrl(tab && tab.url || ''));
    if (cls && cls.addable === false) {
      badge('!', '#E53935');
      chrome.action.setTitle({ title: `加不了：${cls.label} · ${cls.hint}` });
      setTimeout(() => chrome.action.setTitle({ title: '加入猫猫歌单（Alt+Shift+A 免弹窗直接加）' }), 6000);
      return;
    }
    const res = await addTab(tab);
    const ok = res && res.ok !== false && res.ok !== undefined ? res.ok : false;
    badge(ok ? '✓' : '!', ok ? '#4CAF50' : '#E53935');
    if (!ok && res && res.error) {
      // 播不了时把原因挂在图标 title 上，鼠标悬停能看到
      chrome.action.setTitle({ title: '播不了：' + res.error });
      setTimeout(() => chrome.action.setTitle({ title: '加入猫猫歌单（Alt+Shift+A 免弹窗直接加）' }), 6000);
    }
  } catch (e) {
    badge('!', '#E53935');   // 播放器没开或者端口没通
  }
});

// ---------------- 录制 ----------------
// 录制界面是独立小窗 recorder.html，不是 action 弹窗：
// 弹窗一失焦就被销毁，用户回页面点播放的瞬间录制就断了。
// 录制状态同时写 chrome.storage.session，MV3 后台被休眠也不会丢。
const REC_SECONDS = 90;
const REC_EMPTY = () => ({ on: false, tabId: -1, until: 0, hits: [], pageUrl: '', title: '' });
let rec = null;

async function recLoad() {
  if (rec) return rec;
  try {
    const d = await chrome.storage.session.get('rec');
    rec = (d && d.rec) || REC_EMPTY();
  } catch (e) {
    rec = REC_EMPTY();
  }
  if (!Array.isArray(rec.hits)) rec.hits = [];
  return rec;
}

function recSave() {
  try { const p = chrome.storage.session.set({ rec }); if (p && p.catch) p.catch(() => {}); } catch (e) {}
}

function isMediaUrl(u) {
  const low = (u || '').toLowerCase();
  if (!/^https?:/.test(low)) return false;
  if (low.includes('mmstat.com') || low.includes('/log/') || low.includes('beacon')) return false;
  return /\.m3u8(\?|$)/.test(low) || /\.mp4(\?|$)/.test(low) || /\.flv(\?|$)/.test(low);
}

function hostOf(u) {
  try { return new URL(u).hostname.toLowerCase(); } catch (e) { return ''; }
}

try {
  chrome.webRequest.onBeforeRequest.addListener(async (d) => {
    const r = await recLoad();
    if (!r.on) return;
    if (Date.now() > r.until) { r.on = false; recSave(); return; }
    if (r.tabId >= 0 && d.tabId !== r.tabId) return;   // 只收录制那一刻的标签页
    if (!isMediaUrl(d.url)) return;
    if (r.hits.some(h => h.url === d.url)) return;
    r.hits.push({ url: d.url, ts: Date.now(), host: hostOf(d.url) });
    if (r.hits.length > 400) r.hits.shift();
    recSave();
  }, { urls: ['<all_urls>'] });
} catch (e) { /* 没授权全站时注册会失败，录制时会先申请权限 */ }

function recSummary(r) {
  const last = r.hits.length ? r.hits[r.hits.length - 1].ts : 0;
  const hosts = [];
  for (let i = r.hits.length - 1; i >= 0 && hosts.length < 8; i--) {
    const h = r.hits[i].host;
    if (h && hosts.indexOf(h) < 0) hosts.push(h);
  }
  return {
    on: !!r.on,
    hits: r.hits.length,
    left: Math.max(0, Math.ceil((r.until - Date.now()) / 1000)),
    quiet: last ? Math.floor((Date.now() - last) / 1000) : -1,
    hosts,
    urls: r.hits.slice(-8).map(h => h.url),
    pageUrl: r.pageUrl,
    title: r.title
  };
}

async function openRecorder(tabId, pageUrl, title) {
  const url = chrome.runtime.getURL(`recorder.html?tabId=${tabId || -1}` +
    `&pageUrl=${encodeURIComponent(pageUrl || '')}` +
    `&title=${encodeURIComponent((title || '').slice(0, 120))}`);
  try {
    const wins = await chrome.windows.getAll({ populate: true, windowTypes: ['popup'] });
    for (const w of wins) {
      for (const t of (w.tabs || [])) {
        if ((t.url || '').startsWith(chrome.runtime.getURL('recorder.html'))) {
          await chrome.windows.remove(w.id);
        }
      }
    }
  } catch (e) {}
  return chrome.windows.create({ url, type: 'popup', width: 470, height: 470, focused: true });
}

// 挑选窗：一次把整部剧的剧集列出来，勾选后批量入库
async function openPicker() {
  const page = chrome.runtime.getURL('picker.html');
  try {
    const wins = await chrome.windows.getAll({ populate: true, windowTypes: ['popup'] });
    for (const w of wins) {
      for (const t of (w.tabs || [])) {
        if ((t.url || '').startsWith(page)) await chrome.windows.remove(w.id);
      }
    }
  } catch (e) {}
  return chrome.windows.create({ url: page, type: 'popup', width: 560, height: 640, focused: true });
}

chrome.runtime.onMessage.addListener((m, sender, reply) => {
  if (!m) return false;
  (async () => {
    try {
      if (m.type === 'rec-open') {
        const win = await openRecorder(m.tabId, m.pageUrl, m.title);
        reply({ ok: true, windowId: win && win.id });
      } else if (m.type === 'pick-open') {
        const win = await openPicker();
        reply({ ok: true, windowId: win && win.id });
      } else if (m.type === 'rec-start') {
        rec = { on: true, tabId: (typeof m.tabId === 'number' ? m.tabId : -1),
                until: Date.now() + (m.seconds || REC_SECONDS) * 1000,
                hits: [], pageUrl: m.pageUrl || '', title: m.title || '' };
        recSave();
        reply({ ok: true });
      } else if (m.type === 'rec-status') {
        const r = await recLoad();
        if (r.on && Date.now() > r.until) { r.on = false; recSave(); }
        reply(recSummary(r));
      } else if (m.type === 'rec-stop') {
        const r = await recLoad();
        r.on = false;
        recSave();
        reply({ ok: true, hits: r.hits.map(h => h.url), pageUrl: r.pageUrl, title: r.title });
      } else if (m.type === 'rec-clear') {
        rec = REC_EMPTY();
        recSave();
        reply({ ok: true });
      } else {
        reply({ ok: false, error: 'unknown' });
      }
    } catch (e) {
      reply({ ok: false, error: String(e) });
    }
  })();
  return true;      // 异步回复
});