// 剧集挑选窗：列出探测结果，勾选后逐条交给猫入库。
// 逐条而不是一次打包，是因为猫那边每条都要解析一遍取流，串着来既不炸内存也能实时报进度。
const API = 'http://127.0.0.1:8765';

let data = { series: [], pageUrl: '', pageTitle: '', site: '', note: '' };
let running = false;
let stopFlag = false;
const rows = new Map();          // url -> {el, box, state}

const $ = (id) => document.getElementById(id);

function siteOf(u) {
  try { return new URL(u).hostname.replace(/^www\./, ''); } catch (e) { return u || ''; }
}

function label(it, idx) {
  const t = (it.title || '').trim();
  if (it.ep) return t || ('第 ' + it.ep + ' 集');
  return t || ('第 ' + (idx + 1) + ' 条');
}

function render() {
  $('site').textContent = data.site || siteOf(data.pageUrl);
  const t = (data.pageTitle || '').trim();
  $('sub').textContent = (t ? t + ' · ' : '') + `认出 ${data.series.length} 条` +
    (data.note ? ' · ' + data.note : '');
  const list = $('list');
  list.innerHTML = '';
  rows.clear();
  data.series.forEach((it, idx) => {
    const row = document.createElement('div');
    row.className = 'row';
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.checked = true;
    const ep = document.createElement('span');
    ep.className = 'ep';
    ep.textContent = it.ep ? (it.ep + '集') : (idx + 1) + '';
    const tt = document.createElement('span');
    tt.className = 'tt';
    tt.textContent = label(it, idx);
    tt.title = it.url;
    row.append(box, ep, tt);
    const n = (it.lines || []).length;
    if (n) {
      const ln = document.createElement('span');
      ln.className = 'lines';
      ln.textContent = (n + 1) + ' 线路';
      ln.title = [it.source, ...(it.lines || []).map((l) => l.source)]
        .filter(Boolean).join(' / ');
      row.appendChild(ln);
    }
    row.addEventListener('click', (e) => {
      if (e.target !== box) box.checked = !box.checked;
      updateCount();
    });
    list.appendChild(row);
    rows.set(it.url, { el: row, box, tt });
  });
  updateCount();
}

function selected() {
  return data.series.filter((it) => {
    const r = rows.get(it.url);
    return r && r.box.checked;
  });
}

function updateCount() {
  const n = selected().length;
  $('count').textContent = `选中 ${n} / 共 ${data.series.length} 集`;
  $('go').textContent = running ? '加入中…' : `加入选中（${n} 集）`;
  $('go').disabled = running || n === 0;
  $('all').checked = n === data.series.length && n > 0;
}

// 每集都带上当前页的登录态（同域只取一次 cookie，缓存起来）
const ctxCache = new Map();
async function ctxFor(url) {
  let host = '';
  try { host = new URL(url).hostname; } catch (e) { host = ''; }
  if (ctxCache.has(host)) return ctxCache.get(host);
  const ctx = { referer: data.pageUrl, ua: navigator.userAgent, cookies: [] };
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
    push(await chrome.cookies.getAll({ url }));
    try { push(await chrome.cookies.getAll({ domain: host })); } catch (e) {}
  } catch (e) { /* 没权限就只发 referer */ }
  ctxCache.set(host, ctx);
  return ctx;
}

async function addOne(item, skipProbe) {
  const ctx = await ctxFor(item.url);
  const tapeSel = $('tape');
  const r = await fetch(`${API}/add`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      url: item.url,
      title: item.title || '',
      ctx,
      source: item.source || '',
      lines: (item.lines || []).map((l) => ({ url: l.url, source: l.source || '' })),
      tape: (tapeSel && tapeSel.value) || '',
      skip_probe: !!skipProbe
    })
  });
  const d = await r.json().catch(() => ({}));
  return { ok: r.ok && d.ok !== false, error: d.error || '' };
}

async function loadTapes() {
  const sel = $('tape');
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

async function run() {
  const todo = selected();
  if (!todo.length) return;
  const skip = $('fast').checked;
  running = true;
  stopFlag = false;
  $('cancel').disabled = false;
  updateCount();
  $('msg').className = '';
  let okc = 0;
  const fails = [];
  for (let i = 0; i < todo.length; i++) {
    if (stopFlag) break;
    const item = todo[i];
    const r = rows.get(item.url);
    if (r) r.el.classList.remove('fail');
    $('msg').textContent = `加入中 ${i + 1}/${todo.length}：` +
      (label(item, i)) + (skip ? '（不验证）' : '（正在试解析）');
    try {
      const res = await addOne(item, skip);
      if (res.ok) {
        okc++;
        if (r) { r.el.classList.add('done'); r.box.checked = false; }
      } else {
        if (r) r.el.classList.add('fail');
        if (r) r.tt.title = res.error || item.url;
        fails.push({ item, error: res.error || '未知原因' });
      }
    } catch (e) {
      if (r) r.el.classList.add('fail');
      fails.push({ item, error: '连不上猫' });
      break;
    }
    updateCount();
  }
  running = false;
  $('cancel').disabled = true;
  $('msg').className = fails.length && !okc ? 'err' : '';
  const tail = stopFlag ? '（已停止）' : '';
  $('msg').textContent = `完成${tail}：成功 ${okc} 集` +
    (fails.length ? `，失败 ${fails.length} 集——鼠标悬停看原因` : '') +
    (okc ? '。回到猫那里就能按顺序听了。' : '');
  updateCount();
}

$('all').addEventListener('change', (e) => {
  const on = e.target.checked;
  data.series.forEach((it) => {
    const r = rows.get(it.url);
    if (r) r.box.checked = on;
  });
  updateCount();
});

$('go').addEventListener('click', () => {
  if (!running) run();
});

$('cancel').addEventListener('click', () => {
  stopFlag = true;
  $('msg').textContent = '正在收尾…';
});

(async () => {
  loadTapes();
  let stored = null;
  try {
    const d = await chrome.storage.session.get('probe_result');
    stored = d && d.probe_result;
  } catch (e) {}
  if (!stored || !stored.series || !stored.series.length) {
    $('sub').textContent = '没有探测结果了，回页面重新点一次「探测本页剧集」';
    $('go').disabled = true;
    $('cancel').disabled = true;
    return;
  }
  data = stored;
  render();
  $('cancel').disabled = true;
})();