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