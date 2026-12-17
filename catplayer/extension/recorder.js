// 独立录制窗：自己活着，用户在页面上怎么点播放都不影响它。
// 后台负责收 webRequest，这里只负责显示进度、判断"抓够了"、把结果交给猫。
const API = 'http://127.0.0.1:8765';

const q = new URLSearchParams(location.search);
const TAB_ID = parseInt(q.get('tabId') || '-1', 10);
const PAGE_URL = q.get('pageUrl') || '';
const TITLE = q.get('title') || '';

let running = false;
let busy = false;
let timer = null;

const $ = (id) => document.getElementById(id);

function siteOf(u) {
  try { return new URL(u).hostname.replace(/^www\./, ''); } catch (e) { return u || '未知站点'; }
}

// 抓这个站的登录态，连同录制结果一起交给猫（有些站的流要带 cookie 才能播）
async function gatherCtx() {
  const ctx = { referer: PAGE_URL, ua: navigator.userAgent, cookies: [] };
  try {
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
    push(await chrome.cookies.getAll({ url: PAGE_URL }));
    try { push(await chrome.cookies.getAll({ domain: siteOf(PAGE_URL) })); } catch (e) {}
  } catch (e) { /* 没给站点权限就只发 referer */ }
  return ctx;
}

function pickMedia(urls) {
  const list = (urls || []).filter(Boolean);
  const m3u8 = list.filter(u => /\.m3u8(\?|$)/i.test(u));
  if (m3u8.length) return m3u8[m3u8.length - 1];      // 最后一条通常是真正在播的
  const mp4 = list.filter(u => /\.mp4(\?|$)/i.test(u));
  if (mp4.length) return mp4[mp4.length - 1];
  return list[list.length - 1] || '';
}

function showHosts(hosts) {
  const ul = $('hosts');
  ul.innerHTML = '';
  (hosts || []).forEach(h => {
    const li = document.createElement('li');
    li.textContent = h;
    ul.appendChild(li);
  });
}

async function start() {
  $('site').textContent = siteOf(PAGE_URL);
  $('result').textContent = '';
  $('result').className = '';
  $('again').hidden = true;
  $('go').disabled = false;
  $('go').textContent = '现在就生成插件';
  $('tip').textContent = '录制中：回到视频页面点一下播放。抓够一条会自动收尾，不用等。';
  try {
    await chrome.runtime.sendMessage({
      type: 'rec-start', tabId: TAB_ID, pageUrl: PAGE_URL, title: TITLE, seconds: 90
    });
  } catch (e) {
    $('result').className = 'err';
    $('result').textContent = '录制没启动，关掉这个窗口重开一次。';
    return;
  }
  running = true;
  poll();
}

async function poll() {
  if (!running || busy) return;
  let st = null;
  try { st = await chrome.runtime.sendMessage({ type: 'rec-status' }); } catch (e) { st = null; }
  if (st) {
    $('count').textContent = st.hits;
    $('left').textContent = st.on ? `剩 ${st.left}s` : '已停止';
    showHosts(st.hosts);
    // 抓到了、并且已经安静 6 秒（播放器不再发新请求）→ 够了
    if (st.hits > 0 && (!st.on || st.quiet >= 6)) {
      running = false;
      finish();
      return;
    }
    if (!st.on && st.hits === 0) {
      running = false;
      $('tip').textContent = '没抓到视频流：可能页面还在加载，或者要点一下播放按钮。再试一次？';
      $('go').disabled = true;
      $('again').hidden = false;
      return;
    }
  }
  timer = setTimeout(poll, 1000);
}

async function finish() {
  if (busy) return;
  busy = true;
  if (timer) { clearTimeout(timer); timer = null; }
  $('go').disabled = true;
  $('go').textContent = '正在生成插件…';
  $('tip').textContent = '抓到了，正在交给猫生成站点插件…';

  let hits = [];
  try {
    const res = await chrome.runtime.sendMessage({ type: 'rec-stop' });
    hits = (res && res.hits) || [];
  } catch (e) {}
  const media = pickMedia(hits);
  const ctx = await gatherCtx();

  try {
    const r = await fetch(`${API}/record`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        url: PAGE_URL, title: TITLE, media,
        hits: hits.slice(-200), ctx, ttl: 18000
      })
    });
    const d = await r.json().catch(() => ({}));
    if (r.ok && d.ok) {
      $('result').className = 'ok';
      $('result').innerHTML =
        `插件已${d.merged ? '更新' : '生成'}：<b>${d.plugin}</b>（${d.site}）<br>` +
        '这个站以后的视频都归它管，不用再录。' +
        (d.verified ? ' 这次的直链已经存好，能直接播。' : `<br>${d.message || ''}`);
      $('tip').textContent = '搞定，这个窗口可以关了。';
      $('go').textContent = '已完成';
      $('again').hidden = false;
      $('again').textContent = '再录一条（同一站点会合并）';
    } else {
      $('result').className = 'err';
      $('result').textContent = '没生成：' + (d.error || '后端没给出原因');
      $('go').disabled = false;
      $('go').textContent = '再试一次';
    }
  } catch (e) {
    $('result').className = 'err';
    $('result').textContent = '连不上猫：确认播放器开着，本地 8765 端口没被占。';
    $('go').disabled = false;
    $('go').textContent = '再试一次';
  }
  busy = false;
}

$('go').addEventListener('click', () => {
  if (busy) return;
  $('tip').textContent = '收尾中…';
  running = false;
  if (timer) { clearTimeout(timer); timer = null; }
  finish();
});

$('again').addEventListener('click', () => {
  if (busy) return;
  start();
});

// 打开就开录；如果上一次录到一半（状态还在 background 里），接着显示，不重开
(async () => {
  $('site').textContent = siteOf(PAGE_URL);
  let st = null;
  try { st = await chrome.runtime.sendMessage({ type: 'rec-status' }); } catch (e) {}
  if (st && st.on && st.hits > 0) {
    running = true;
    $('tip').textContent = '接着上次的录制…';
    poll();
  } else {
    start();
  }
})();