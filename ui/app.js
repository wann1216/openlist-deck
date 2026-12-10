// OpenList 掌机版前端（Switch 式横向图标）。
// 数据来自本地桥接服务（app.py）；键盘/鼠标在本文件底部翻译成 window.__luInput(act)。

const $ = (id) => document.getElementById(id);
const shelf = $('shelf');
const track = $('track');
const crumbEl = $('crumb');
const stateEl = $('state');
const kbEl = $('kb');
const loginEl = $('login');
const setupEl = $('setup');
const settingsEl = $('settings');
const instEl = $('install');
const instRowsEl = $('instRows');
const instName = $('instName');
const instTip = $('instTip');
let instOpen = false, instFocus = 0, instPath = '';
let sel = new Set();        // 多选的完整路径（分卷压缩包）
let retried = {};
let zipMode = null;         // {path, inner} 在压缩包内浏览
let readerOpen = false;

const READ_EXT = /\.(txt|md|markdown|log|csv|json|ini|conf|ya?ml|xml|sh|py|toml|cfg|docx|pdf|png|jpe?g|gif|webp|bmp)$/i;
const ZIP_EXT = /\.(zip|7z|rar|z\d\d|\d{3})$/i;
const setRowsEl = $('setRows');
const gearBtn = $('gear');
let cfg = { tile: '标准', sort: '名称', hideDots: true };
let setFocus = 0, setOpen = false;
const inUser = $('inUser');
const inPass = $('inPass');
const fUser = $('fUser');
const fPass = $('fPass');
const setupTip = $('setupTip');
let setupField = 0;   // 0=用户名 1=密码
const qrImg = $('qrImg');
const qrTip = $('qrTip');
const loginName = $('loginName');
const toastEl = $('toast');

let path = '/';
let items = [];
let focus = 0;
let kbOpen = false;
let kbRow = 0, kbCol = 0, kbShift = false;

const KB_ROWS = [
  ['1', '2', '3', '4', '5', '6', '7', '8', '9', '0'],
  ['q', 'w', 'e', 'r', 't', 'y', 'u', 'i', 'o', 'p'],
  ['a', 's', 'd', 'f', 'g', 'h', 'j', 'k', 'l', '@'],
  ['z', 'x', 'c', 'v', 'b', 'n', 'm', '.', '-', '_'],
  ['空格', '删除', '关闭']
];

function dlFmt(n) {
  if (!n) return '—';
  const u = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0, v = n;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return (v < 10 ? v.toFixed(1) : Math.round(v)) + u[i];
}

function glyph(it) {
  if (it.isDir) return '📁';
  const n = (it.name || '').toLowerCase();
  if (/\.(mp4|mkv|mov|avi|webm)$/.test(n)) return '🎬';
  if (/\.(jpg|jpeg|png|gif|webp|heic|svg)$/.test(n)) return '🖼';
  if (/\.(mp3|flac|wav|m4a|ogg)$/.test(n)) return '🎵';
  if (/\.(zip|7z|rar|tar|gz)$/.test(n)) return '🗜';
  if (/\.(pdf|epub|txt|md)$/.test(n)) return '📕';
  if (/\.(docx?|pptx?|xlsx?)$/.test(n)) return '📄';
  if (/\.(apk|exe|dmg|deb|rpm|appimage)$/.test(n)) return '📦';
  return '📄';
}

const TILES = { '小': 184, '标准': 232, '大': 288 };
const SORTS = ['名称', '时间', '大小'];

function setRows() {
  return [
    { k: '图标大小', v: cfg.tile, act: 'tile' },
    { k: '排序方式', v: cfg.sort, act: 'sort' },
    { k: '隐藏文件', v: cfg.hideDots ? '开' : '关', act: 'hideDots' },
    { k: '下载目录', v: '~/Downloads', act: 'reveal' },
    { k: '当前账号', v: window.__user || 'wann.', act: '' },
    { k: 'OpenList 版本', v: 'v4.2.10', act: '' },
  ];
}

function applyTile() {
  const px = TILES[cfg.tile] || 232;
  document.documentElement.style.setProperty('--tile', px + 'px');
}

function renderSettings() {
  setRowsEl.innerHTML = '';
  setRows().forEach((r, i) => {
    const el = document.createElement('div');
    el.className = 'srow' + (i === setFocus ? ' focus' : '');
    el.innerHTML = `<div class="k">${r.k}</div><div class="v">${r.v}</div>` +
      (r.act ? '<div class="chev">›</div>' : '');
    el.addEventListener('mouseenter', () => {
      if (setFocus !== i) { setFocus = i; setRowsEl.querySelectorAll('.srow').forEach((x, j) => x.classList.toggle('focus', j === i)); }
    });
    el.addEventListener('click', () => { setFocus = i; renderSettings(); if (r.act) adjustSetting(1); });
    el.addEventListener('contextmenu', (e) => { e.preventDefault(); window.__luInput && window.__luInput('B'); });
    setRowsEl.appendChild(el);
  });
}

async function pullSettings() {
  try {
    const r = await fetch('/api/settings');
    const d = await r.json();
    cfg = d.settings;
    window.__user = d.user;
    applyTile();
    renderSettings();
  } catch (e) { /* 忽略 */ }
}

async function pushSettings(patch) {
  Object.assign(cfg, patch);
  applyTile();
  renderSettings();
  try {
    const qs = Object.keys(patch).map(k => k + '=' + encodeURIComponent(
      k === 'hideDots' ? (patch[k] ? '1' : '0') : patch[k])).join('&');
    await fetch('/api/settings?' + qs);
  } catch (e) { /* 忽略 */ }
}

function openSettings() {
  setOpen = true; setFocus = 0;
  settingsEl.hidden = false;
  gearBtn.classList.add('on');
  renderSettings();
}

function closeSettings() {
  setOpen = false;
  settingsEl.hidden = true;
  gearBtn.classList.remove('on');
}

function adjustSetting(dir) {
  const rows = setRows();
  const act = rows[setFocus].act;
  if (!act) return;
  if (act === 'tile') {
    const keys = Object.keys(TILES);
    let i = keys.indexOf(cfg.tile);
    i = Math.min(keys.length - 1, Math.max(0, i + dir)) ;
    pushSettings({ tile: keys[i] });
  } else if (act === 'sort') {
    let i = SORTS.indexOf(cfg.sort);
    i = (i + dir + SORTS.length) % SORTS.length;
    pushSettings({ sort: SORTS[i] }).then(() => load(path, true));
  } else if (act === 'reveal') {
    fetch('/api/reveal?path=' + encodeURIComponent('~/Downloads'))
      .then((r) => r.json())
      .then((d) => { if (!d.ok) toast(d.msg || '打不开文件管理器'); })
      .catch((e) => toast('打不开文件管理器：' + e));
  } else if (act === 'hideDots') {
    pushSettings({ hideDots: !cfg.hideDots }).then(() => load(path, true));
  }
}

async function openReader(src) {
  const el = document.getElementById('reader');
  const body = document.getElementById('rBody');
  document.getElementById('rName').textContent = (src.name || '').split('/').pop();
  body.innerHTML = '<div class="pagetip">读取中…</div>';
  el.hidden = false;
  readerOpen = true;
  try {
    const d = src.zip
      ? await (await fetch('/api/zip/read?path=' + encodeURIComponent(src.zip) +
          '&inner=' + encodeURIComponent(src.inner || '') +
          '&entry=' + encodeURIComponent(src.entry))).json()
      : await (await fetch('/api/read?path=' + encodeURIComponent(src.path))).json();
    if (!d.ok) throw new Error(d.error || '打不开');
    if (d.kind === 'text') {
      body.innerHTML = '<pre></pre>';
      body.querySelector('pre').textContent = d.text;
      if (d.truncated) body.innerHTML += '<div class="pagetip">文件较大，只显示前 400 KB</div>';
    } else if (d.kind === 'html') {
      body.innerHTML = d.html;
    } else if (d.kind === 'img') {
      body.innerHTML = `<img src="${d.dataUrl}" />`;
    } else if (d.kind === 'pdf') {
      body.innerHTML = d.pages.map(p => `<img src="${p}" />`).join('') +
        (d.truncated ? `<div class="pagetip">共 ${d.total} 页，先显示前 ${d.pages.length} 页</div>` : '');
    }
    body.scrollTop = 0;
    updateReaderPct();
    if (!body.dataset.bound) { body.addEventListener('scroll', updateReaderPct); body.dataset.bound = '1'; }
  } catch (e) {
    body.innerHTML = '<div class="pagetip">打开失败：' + (e.message || e) + '</div>';
  }
}

function closeReader() {
  document.getElementById('reader').hidden = true;
  readerOpen = false;
}

function readerScroll(dir, big) {
  const body = document.getElementById('rBody');
  const step = body.clientHeight * (big ? 0.9 : 0.32);
  body.scrollBy({ top: dir * step, behavior: 'smooth' });
  setTimeout(updateReaderPct, 260);
}

function updateReaderPct() {
  const body = document.getElementById('rBody');
  const el = document.getElementById('rPct');
  if (!body || !el) return;
  const max = body.scrollHeight - body.clientHeight;
  el.textContent = max > 4 ? Math.round(body.scrollTop / max * 100) + '%' : '100%';
}

function d_path() {
  return path === '/' ? '' : path;
}

function renderCrumb() {
  if (zipMode) {
    const base = zipMode.path.split('/').pop();
    crumbEl.innerHTML = '<i>📦</i><b>' + base + '</b>' +
      (zipMode.inner ? '<i>›</i><b>' + zipMode.inner + '</b>' : '');
    return;
  }
  const parts = path.split('/').filter(Boolean);
  let html = '<i>/</i>';
  parts.forEach((p, i) => {
    html += `<b>${p}</b>` + (i < parts.length - 1 ? '<i>›</i>' : '');
  });
  if (!parts.length) html += '<b>全部文件</b>';
  crumbEl.innerHTML = html;
}

function render(keepFocus) {
  const prev = keepFocus ? focus : 0;
  track.innerHTML = '';
  if (!items.length) {
    track.innerHTML = '<div class="empty">这里没有内容</div>';
    stateEl.textContent = '空目录';
    return;
  }
  items.forEach((it, i) => {
    const t = document.createElement('div');
    t.className = 'tile ' + (it.isDir ? 'dir' : 'file');
    const full = (d_path() + '/' + it.name);
    const isZip = !it.isDir && /\.(zip|7z|rar|z\d\d|\d{3})$/i.test(it.name);
    const picked = sel.has(full);
    if (picked) t.classList.add('sel');
    t.innerHTML =
      `<div class="face">${glyph(it)}${isZip ? '<div class="badge">安装</div>' : ''}` +
      `${picked ? '<div class="tick">✓</div>' : ''}</div>
       <div class="cap">${it.name}${it.isDir ? '' : ' · ' + dlFmt(it.size)}</div>`;
    t.dataset.idx = i;
    t.addEventListener('mouseenter', () => { if (focus !== i) { focus = i; paint(); } });
    t.addEventListener('click', () => { focus = i; paint(); enter(); });
    t.addEventListener('contextmenu', (e) => { e.preventDefault(); window.__luInput && window.__luInput('B'); });
    track.appendChild(t);
  });
  focus = Math.min(prev, items.length - 1);
  paint();
}

// 一行能放几个（跟着 CSS 的 auto-fill 算，改 tile 尺寸不用同步改这里）
function cols() {
  const st = getComputedStyle(track);
  const gap = parseFloat(st.columnGap || '40');
  const tileW = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--tile')) || 232;
  const width = track.clientWidth - 16;
  const n = Math.floor((width + gap) / (tileW + gap));
  return Math.max(1, n);
}

function paint() {
  const tiles = track.querySelectorAll('.tile');
  tiles.forEach((t, i) => t.classList.toggle('focus', i === focus));
  const cur = tiles[focus];
  if (cur) {
    const top = cur.offsetTop;
    const bottom = top + cur.offsetHeight;
    const vTop = shelf.scrollTop;
    const vBottom = vTop + shelf.clientHeight;
    const pad = 40;
    if (top - pad < vTop) shelf.scrollTo({ top: Math.max(0, top - pad), behavior: 'smooth' });
    else if (bottom + pad > vBottom) shelf.scrollTo({ top: bottom + pad - shelf.clientHeight, behavior: 'smooth' });
  }
  stateEl.textContent = `${focus + 1} / ${items.length}`;
}

async function loadZip(inner, keepFocus) {
  stateEl.textContent = '读取中…';
  try {
    const d = await (await fetch('/api/zip?path=' + encodeURIComponent(zipMode.path) +
      '&inner=' + encodeURIComponent(inner || ''))).json();
    if (!d.ok) throw new Error(d.error || '打不开压缩包');
    zipMode.inner = d.inner;
    items = d.items || [];
    renderCrumb();
    render(keepFocus);
    shelf.scrollTo({ top: 0 });
  } catch (e) {
    toast('压缩包打不开：' + (e.message || e));
  }
}

async function load(p, keepFocus) {
  stateEl.textContent = '读取中…';
  try {
    const r = await fetch('/api/list?path=' + encodeURIComponent(p));
    const d = await r.json();
    if (!d.ok) throw new Error(d.error || '读取失败');
    path = d.path;
    delete retried[p];
    items = d.items || [];
    renderCrumb();
    render(keepFocus);
    shelf.scrollTo({ top: 0 });
  } catch (e) {
    // 网盘首次打开要等 OpenList 初始化，先重试一次再判断是不是真没登录
    if (/网盘/.test(p) && !retried[p]) {
      retried[p] = 1;
      stateEl.textContent = '正在连接…';
      setTimeout(() => load(p, keepFocus), 1500);
      return;
    }
    delete retried[p];
    stateEl.textContent = '未登录';
    maybeLogin(p);
  }
}

let toastTimer = 0;
function toast(msg) {
  toastEl.textContent = msg;
  toastEl.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toastEl.hidden = true; }, 2200);
}

const INST_KINDS = [
  { k: '浏览压缩包', d: '进去看里面的文件，能直接打开', kind: 'browse' },
  { k: '安装为游戏', d: '→ levelup-apps + Steam 库', kind: 'game' },
  { k: '安装为插件', d: '→ Decky 插件目录', kind: 'plugin' },
  { k: '只下载不安装', d: '→ ~/Downloads', kind: 'dl' },
];

function toggleSel() {
  const it = items[focus];
  if (!it || it.isDir) { toast('只能选文件'); return; }
  const full = (d_path() + '/' + it.name);
  if (sel.has(full)) sel.delete(full); else sel.add(full);
  paintSel();
  render(true);
}

function paintSel() {
  const n = sel.size;
  const hint = document.getElementById('selHint');
  if (hint) {
    hint.hidden = n === 0;
    hint.textContent = n ? ('已选 ' + n + ' 个文件 · A 安装 · X 取消 · B 清空') : '';
  }
  stateEl.textContent = n ? ('已选 ' + n) : (focus + 1 + ' / ' + items.length);
}

function installSel() {
  const list = Array.from(sel);
  if (!list.length) return;
  instPath = list;
  instOpen = true; instFocus = 0;
  instName.textContent = list.length === 1
    ? list[0].split('/').pop()
    : (list.length + ' 个分卷');
  instTip.textContent = '把选中的文件当一个压缩包安装';
  instEl.hidden = false;
  paintInstall();
}

function openInstall(p, name) {
  instPath = p;
  instOpen = true;
  instFocus = 0;
  instName.textContent = name;
  instTip.textContent = '选择这个压缩包要做什么';
  instEl.hidden = false;
  paintInstall();
}

function paintInstall() {
  instRowsEl.innerHTML = '';
  INST_KINDS.forEach((r, i) => {
    const el = document.createElement('div');
    el.className = 'srow' + (i === instFocus ? ' focus' : '');
    el.addEventListener('mouseenter', () => {
      if (instFocus !== i) { instFocus = i; document.querySelectorAll('#instRows .srow').forEach((x, j) => x.classList.toggle('focus', j === i)); }
    });
    el.addEventListener('click', () => { instFocus = i; paintInstall(); });
    el.innerHTML = `<div class="k">${r.k}</div><div class="v desc">${r.d}</div>`;
    instRowsEl.appendChild(el);
  });
}

function closeInstall() {
  instOpen = false;
  instEl.hidden = true;
}

async function doInstall() {
  const r = INST_KINDS[instFocus];
  if (r.kind === 'browse') {
    closeInstall();
    zipMode = { path: Array.isArray(instPath) ? instPath[0] : instPath, inner: '' };
    loadZip('');
    return;
  }
  if (r.kind === 'dl') {
    closeInstall();
    (Array.isArray(instPath) ? instPath : [instPath]).forEach(download);
    return;
  }
  instTip.textContent = '正在解压安装…（大包会慢一点）';
  try {
    const qs = (Array.isArray(instPath) ? instPath : [instPath])
      .map(p => 'paths=' + encodeURIComponent(p)).join('&');
    const resp = await fetch('/api/install?kind=' + r.kind + '&' + qs);
    const d = await resp.json();
    if (!d.ok) throw new Error(d.error);
    if (d.kind === 'plugin') {
      instTip.textContent = d.deckyRefreshed ? '插件已安装，Decky 已刷新' : '插件已安装，但 Decky 重载失败';
    } else {
      instTip.textContent = '已安装，重启 Steam 后出现在库里';
    }
    toast(d.msg || '完成');
    sel.clear(); paintSel();
    setTimeout(() => { closeInstall(); render(true); }, 1400);
  } catch (e) {
    instTip.textContent = '安装失败：' + (e.message || e);
  }
}

// ---- 下载任务：带进度、可取消、完成后直接打开所在文件夹 ----
const DLS = new Map();
let dlTimer = 0;

function dlSizeTxt(n) {
  if (!n) return '0 B';
  const u = ['B', 'KB', 'MB', 'GB'];
  let i = 0, x = n;
  while (x >= 1024 && i < u.length - 1) { x /= 1024; i++; }
  return (i === 0 ? x : x.toFixed(1)) + ' ' + u[i];
}

function renderDls() {
  let box = document.getElementById('dlbox');
  if (!DLS.size) { if (box) box.remove(); return; }
  if (!box) {
    box = document.createElement('div');
    box.id = 'dlbox';
    box.className = 'dlbox';
    document.body.appendChild(box);
  }
  box.innerHTML = '';
  DLS.forEach((t, id) => {
    const pct = t.total ? Math.min(100, Math.round(t.done * 100 / t.total)) : (t.state === 'done' ? 100 : 0);
    const row = document.createElement('div');
    row.className = 'dlrow ' + (t.state || '');
    const tail = t.state === 'done'
      ? '<button class="dlbtn ok" data-open="' + id + '">打开文件夹</button>'
      : (t.state === 'error'
          ? '<button class="dlbtn" data-close="' + id + '">关闭</button>'
          : '<button class="dlbtn" data-cancel="' + id + '">取消</button>');
    row.innerHTML =
      '<div class="dlhead"><span class="dlname">' + t.name + '</span>' + tail + '</div>' +
      '<div class="dlbar"><i style="width:' + pct + '%"></i></div>' +
      '<div class="dlmeta">' + (t.state === 'error'
          ? ('失败：' + (t.error || ''))
          : (t.state === 'done'
              ? ('已完成 · ' + dlSizeTxt(t.done))
              : (pct + '% · ' + dlSizeTxt(t.done) + (!t.total ? '' : ' / ' + dlSizeTxt(t.total)) +
                 (t.speed ? ' · ' + dlSizeTxt(t.speed) + '/s' : '')))) + '</div>';
    box.appendChild(row);
  });
  box.querySelectorAll('[data-cancel]').forEach((b) => {
    b.onclick = () => { fetch('/api/dl/cancel?id=' + b.dataset.cancel); };
  });
  box.querySelectorAll('[data-close]').forEach((b) => {
    b.onclick = () => { DLS.delete(b.dataset.close); renderDls(); };
  });
  box.querySelectorAll('[data-open]').forEach((b) => {
    b.onclick = () => {
      const t = DLS.get(b.dataset.open);
      fetch('/api/reveal?path=' + encodeURIComponent((t && t.path) || '~/Downloads'))
        .then((r) => r.json())
        .then((d) => { if (!d.ok) toast(d.msg || '打不开文件管理器'); });
    };
  });
}

async function pollDls() {
  try {
    const r = await fetch('/api/dl/progress');
    const d = await r.json();
    if (d && d.items) {
      d.items.forEach((it) => {
        const cur = DLS.get(it.id);
        if (cur) Object.assign(cur, it);
      });
      // 已结束又不在列表里的清理掉（保留 recent 30 秒）
      renderDls();
      const anyRunning = [...DLS.values()].some((t) => t.state !== 'done' && t.state !== 'error');
      if (!anyRunning && dlTimer) { clearInterval(dlTimer); dlTimer = 0; }
    }
  } catch (e) { /* 忽略 */ }
}

function download(p) {
  fetch('/api/dl/start?path=' + encodeURIComponent(p))
    .then((r) => r.json())
    .then((d) => {
      if (!d.ok) throw new Error(d.error || '启动失败');
      DLS.set(d.id, { id: d.id, name: d.name, path: d.path, done: 0, total: 0, state: 'starting', speed: 0 });
      renderDls();
      if (!dlTimer) dlTimer = setInterval(pollDls, 700);
      toast('开始下载 ' + d.name);
    })
    .catch((e) => toast('下载失败：' + (e.message || e)));
}

function enter() {
  if (sel.size) { installSel(); return; }
  const it = items[focus];
  if (!it) return;
  if (zipMode) {
    if (it.isDir) {
      loadZip((zipMode.inner ? zipMode.inner + '/' : '') + it.name);
    } else {
      openReader({ zip: zipMode.path, inner: zipMode.inner, entry: it.name, name: it.name });
    }
    return;
  }
  if (it.isDir) {
    load((path === '/' ? '' : path) + '/' + it.name);
  } else if (READ_EXT.test(it.name)) {
    openReader({ path: (path === '/' ? '' : path) + '/' + it.name, name: it.name });
  } else {
    const full = (path === '/' ? '' : path) + '/' + it.name;
    if (/\.zip$/i.test(it.name)) openInstall(full, it.name);
    else download(full);
  }
}

// 打不开网盘目录时：百度走扫码，夸克先给出提示
let qrSign = '', qrTimer = 0, loginTarget = '', loginMode = '';

function maybeLogin(p) {
  loginTarget = p;
  if (p.indexOf('夸克网盘') >= 0) return openQuarkLogin();
  if (p.indexOf('百度') >= 0) return openBaiduInfo();
  toast('打不开：' + (p.split('/').filter(Boolean).pop() || p));
}

/* 夸克：OpenList 的 Quark 驱动认 cookie，粘贴即可（扫码接口未公开） */
function setLoginTitle(prefix, name) {
  const h = loginEl.querySelector('.h');
  h.innerHTML = prefix + '<span>' + name + '</span>';
}

function openQuarkLogin() {
  loginMode = 'quark';
  setLoginTitle('登录 ', '夸克网盘');
  document.getElementById('qrImg').hidden = true;
  document.getElementById('ckField').hidden = false;
  document.getElementById('ckLabel').textContent = 'Cookie';
  document.getElementById('qrAct').textContent = '保存';
  document.getElementById('ckInput').value = '';
  qrTip.textContent = '点下方「网页登录」用手机号+验证码登录，或直接在输入框粘贴 cookie';
  loginEl.hidden = false;
  qrImg.src = '';
}

/* 百度：这个驱动走开放平台，BDUSS 用不了，先把原因讲清楚 */
function openBaiduInfo() {
  loginMode = 'baidu';
  setLoginTitle('登录 ', '百度网盘');
  document.getElementById('qrImg').hidden = true;
  document.getElementById('ckField').hidden = false;
  document.getElementById('ckLabel').textContent = '凭据';
  document.getElementById('ckInput').value = '';
  document.getElementById('qrAct').textContent = '保存凭据';
  qrTip.textContent =
    '第一步：在输入框填 client_id,client_secret；第二步：点「网页登录」走开放平台授权（页面里登录即可）。' +
    '已有 refresh_token 时可直接填 client_id,client_secret,refresh_token 后点「保存凭据」。';
  loginEl.hidden = false;
}

async function webLogin(kind) {
  try {
    // 百度：填了 client_id,secret 就走开放平台 OAuth；没填才退回网页登录
    if (kind === 'baidu') {
      const spec = document.getElementById('ckInput').value.trim();
      if (spec) {
        const d = await (await fetch('/api/baidu/oauth?spec=' + encodeURIComponent(spec))).json();
        if (!d.ok) throw new Error(d.error);
        closeLogin();
        toast('已打开百度授权页，登录同意后会自动完成');
        return;
      }
    }
    const d = await (await fetch('/api/login/open?kind=' + kind)).json();
    if (!d.ok) throw new Error(d.error);
    closeLogin();
    toast('已打开登录窗口，登录成功后会自动返回');
  } catch (e) {
    qrTip.textContent = '打不开登录窗口：' + (e.message || e);
  }
}

async function saveBaiduCreds() {
  const spec = document.getElementById('ckInput').value.trim();
  if (!spec) { qrTip.textContent = '先在输入框填 client_id,client_secret'; return; }
  qrTip.textContent = '保存并验证中…';
  try {
    const d = await (await fetch('/api/login?kind=baidu&spec=' + encodeURIComponent(spec))).json();
    if (!d.ok) throw new Error(d.error);
    qrTip.textContent = d.msg;
    if (d.verify && d.verify.ok) {
      setTimeout(() => { closeLogin(); load('/百度网盘', false); }, 900);
    } else if (d.verify) {
      qrTip.textContent = '已写入，但列目录失败：' + d.verify.error;
    }
  } catch (e) {
    qrTip.textContent = '失败：' + (e.message || e);
  }
}

async function saveQuarkCookie() {
  const ck = document.getElementById('ckInput').value.trim();
  if (!ck) { qrTip.textContent = '先在输入框粘贴 cookie'; return; }
  qrTip.textContent = '保存并验证中…';
  try {
    const d = await (await fetch('/api/login?kind=quark&cookie=' + encodeURIComponent(ck))).json();
    if (!d.ok) throw new Error(d.error);
    qrTip.textContent = d.msg;
    if (d.verify && d.verify.ok) {
      setTimeout(() => { closeLogin(); load(loginTarget || '/夸克网盘', false); }, 900);
    } else if (d.verify) {
      qrTip.textContent = '已写入，但列目录失败：' + d.verify.error;
    }
  } catch (e) {
    qrTip.textContent = '失败：' + (e.message || e);
  }
}

async function openLogin() {
  loginMode = 'qr';
  setLoginTitle('扫码登录 ', '百度网盘');
  document.getElementById('qrImg').hidden = false;
  document.getElementById('ckField').hidden = true;
  document.getElementById('qrAct').textContent = '重新获取';
  loginEl.hidden = false;
  qrTip.textContent = '正在获取二维码…';
  try {
    const r = await fetch('/api/qr/baidu/new');
    const d = await r.json();
    if (!d.ok) throw new Error(d.error);
    qrSign = d.sign;
    qrImg.src = d.img;
    qrTip.textContent = '用百度 App 扫一扫，登录后自动进入';
    clearInterval(qrTimer);
    qrTimer = setInterval(pollLogin, 2000);
  } catch (e) {
    qrTip.textContent = '获取二维码失败：' + (e.message || e);
  }
}

async function pollLogin() {
  if (!qrSign) return;
  try {
    const r = await fetch('/api/qr/baidu/poll?sign=' + encodeURIComponent(qrSign));
    const d = await r.json();
    if (d.status === 'scanned') qrTip.textContent = '已扫码，请在手机上确认';
    else if (d.status === 'ok') {
      clearInterval(qrTimer); qrTimer = 0;
      qrTip.textContent = '登录成功，正在进入…';
      setTimeout(() => { closeLogin(); load(loginTarget || '/', false); }, 900);
    }
  } catch (e) { /* 网络抖动就忽略，继续轮询 */ }
}

function closeLogin() {
  loginEl.hidden = true;
  kbEl.hidden = true; kbOpen = false;
  clearInterval(qrTimer); qrTimer = 0; qrSign = ''; loginMode = '';
}

function up() {
  if (!zipMode && path === '/') { toast('已经在最上层'); return; }
  if (zipMode) {
    if (zipMode.inner) {
      const parts = zipMode.inner.split('/');
      parts.pop();
      loadZip(parts.join('/'));
    } else {
      zipMode = null;
      load(path, true);
    }
    return;
  }
  if (path === '/') return;
  const parts = path.split('/').filter(Boolean);
  parts.pop();
  load('/' + parts.join('/'));
}

function kbRender() {
  kbEl.innerHTML = '';
  KB_ROWS.forEach((row, r) => {
    const line = document.createElement('div');
    line.className = 'kbrow';
    row.forEach((k, c) => {
      const b = document.createElement('div');
      const on = r === kbRow && c === Math.min(kbCol, row.length - 1);
      b.className = 'key' + (k.length > 1 ? ' wide' : '') + (on ? ' focus' : '');
      b.textContent = kbShift && k.length === 1 ? k.toUpperCase() : k;
      b.addEventListener('click', () => { kbRow = r; kbCol = c; kbRender(); window.__luInput && window.__luInput('A'); });
      line.appendChild(b);
    });
    kbEl.appendChild(line);
  });
  kbEl.hidden = false;
}

function kbTarget() {
  if (!setupEl.hidden) return setupField === 0 ? inUser : inPass;
  if (!loginEl.hidden && (loginMode === 'quark' || loginMode === 'baidu')) return document.getElementById('ckInput');
  return null;
}

function kbType(ch) {
  const el = kbTarget();
  if (!el) return;
  el.value += ch;
  el.dispatchEvent(new Event('input', { bubbles: true }));
}

function kbBack() {
  const el = kbTarget();
  if (!el) return;
  el.value = el.value.slice(0, -1);
  el.dispatchEvent(new Event('input', { bubbles: true }));
}

function paintSetup() {
  fUser.classList.toggle('focus', setupField === 0);
  fPass.classList.toggle('focus', setupField === 1);
}

async function checkInit() {
  try {
    const r = await fetch('/api/init/status');
    const d = await r.json();
    if (!d.initialized) {
      setupEl.hidden = false;
      setupField = 0;
      paintSetup();
      inUser.focus();
    }
  } catch (e) { /* 忽略，按已初始化处理 */ }
}

async function doCreate() {
  const u = inUser.value.trim(), p = inPass.value;
  if (!u || p.length < 6) { setupTip.textContent = '用户名不能空，密码至少 6 位'; return; }
  setupTip.textContent = '正在创建…';
  try {
    const r = await fetch('/api/init/create?u=' + encodeURIComponent(u) + '&p=' + encodeURIComponent(p));
    const d = await r.json();
    if (!d.ok) throw new Error(d.error);
    setupTip.textContent = '已创建，正在进入…';
    setTimeout(() => { setupEl.hidden = true; load('/', false); }, 900);
  } catch (e) {
    setupTip.textContent = '创建失败：' + (e.message || e);
  }
}

gearBtn.addEventListener('click', () => (setOpen ? closeSettings() : openSettings()));

window.__luInput = function (act) {
  if (readerOpen) {
    if (act === 'UP') readerScroll(-1, false);
    else if (act === 'DOWN') readerScroll(1, false);
    else if (act === 'LB') readerScroll(-1, true);
    else if (act === 'RB') readerScroll(1, true);
    else if (act === 'B' || act === 'A' || act === 'Y') closeReader();
    return;
  }
  if (instOpen) {
    if (act === 'UP') { instFocus = (instFocus + INST_KINDS.length - 1) % INST_KINDS.length; paintInstall(); }
    else if (act === 'DOWN') { instFocus = (instFocus + 1) % INST_KINDS.length; paintInstall(); }
    else if (act === 'A') doInstall();
    else if (act === 'B') closeInstall();
    return;
  }
  if (setOpen) {
    if (act === 'UP') { setFocus = (setFocus + setRows().length - 1) % setRows().length; renderSettings(); }
    else if (act === 'DOWN') { setFocus = (setFocus + 1) % setRows().length; renderSettings(); }
    else if (act === 'LEFT') adjustSetting(-1);
    else if (act === 'RIGHT') adjustSetting(1);
    else if (act === 'A') adjustSetting(1);
    else if (act === 'B' || act === 'Y') closeSettings();
    else if (act === 'START') { load(path, true); }
    return;
  }
  if (!setupEl.hidden) {
    if (act === 'UP' || act === 'DOWN') { setupField = 1 - setupField; paintSetup(); }
    else if (act === 'SELECT') { kbOpen = !kbOpen; if (kbOpen) kbRender(); else kbEl.hidden = true; }
    else if (act === 'A') {
      if (kbOpen) { kbEl.hidden = true; kbOpen = false; } else { doCreate(); }
    }
    else if (act === 'B') { inUser.value = ''; inPass.value = ''; setupTip.textContent = '已清空'; }
    return;
  }
  if (!loginEl.hidden) {
    if (act === 'B') { closeLogin(); return; }
    if (act === 'SELECT' && (loginMode === 'quark' || loginMode === 'baidu')) {
      kbOpen = !kbOpen; if (kbOpen) kbRender(); else kbEl.hidden = true; return;
    }
    if (act === 'X') { webLogin(loginMode === 'quark' ? 'quark' : 'baidu'); return; }
    if (act === 'A') {
      if (loginMode === 'quark') saveQuarkCookie();
      else if (loginMode === 'baidu') saveBaiduCreds();
      else if (loginMode === 'qr') openLogin();
    }
    return;
  }
  if (kbOpen) {
    if (act === 'UP') { kbRow = (kbRow + KB_ROWS.length - 1) % KB_ROWS.length; kbCol = Math.min(kbCol, KB_ROWS[kbRow].length - 1); kbRender(); }
    else if (act === 'DOWN') { kbRow = (kbRow + 1) % KB_ROWS.length; kbCol = Math.min(kbCol, KB_ROWS[kbRow].length - 1); kbRender(); }
    else if (act === 'LEFT') { kbCol = Math.max(0, kbCol - 1); kbRender(); }
    else if (act === 'RIGHT') { kbCol = Math.min(KB_ROWS[kbRow].length - 1, kbCol + 1); kbRender(); }
    else if (act === 'A') {
      const k = KB_ROWS[kbRow][kbCol];
      if (k === '关闭') { kbOpen = false; kbEl.hidden = true; return; }
      if (k === '删除') { kbBack(); return; }
      if (k === '空格') { kbType(' '); return; }
      kbType(kbShift ? k.toUpperCase() : k);
    } else if (act === 'B') { kbOpen = false; kbEl.hidden = true; }
    return;
  }
  const c = cols();
  if (act === 'LEFT') { if (focus > 0) { focus--; paint(); } }
  else if (act === 'RIGHT') { if (focus < items.length - 1) { focus++; paint(); } }
  else if (act === 'UP') { focus = Math.max(0, focus - c); paint(); }
  else if (act === 'DOWN') { focus = Math.min(items.length - 1, focus + c); paint(); }
  else if (act === 'LB') { focus = Math.max(0, focus - 12); paint(); }
  else if (act === 'RB') { focus = Math.min(items.length - 1, focus + 12); paint(); }
  else if (act === 'X') toggleSel();
  else if (act === 'A') enter();
  else if (act === 'B') { if (sel.size) { sel.clear(); paintSel(); render(true); } else up(); }
  else if (act === 'SELECT') { kbOpen = !kbOpen; if (kbOpen) kbRender(); else kbEl.hidden = true; }
  else if (act === 'START') { toast('已刷新'); load(path, true); }
  else if (act === 'Y') openSettings();
};

/* ---- 阅读器滚轮 ---- */
document.getElementById('reader').addEventListener('wheel', (e) => {
  e.preventDefault();
  const act = e.shiftKey ? (e.deltaY > 0 ? 'RB' : 'LB') : (e.deltaY > 0 ? 'DOWN' : 'UP');
  window.__luInput && window.__luInput(act);
}, { passive: false });

/* ---- 键盘映射（键鼠版）：方向键/Enter/Esc… → act；输入框聚焦时直通 ---- */
const KEY2ACT = {
  ArrowUp: 'UP', ArrowDown: 'DOWN', ArrowLeft: 'LEFT', ArrowRight: 'RIGHT',
  Enter: 'A', NumpadEnter: 'A', Escape: 'B', Backspace: 'B', Delete: 'X',
  PageUp: 'LB', PageDown: 'RB', F5: 'START', Tab: 'SELECT',
  s: 'Y', S: 'Y', ' ': 'A'
};
document.addEventListener('keydown', (e) => {
  const el = document.activeElement;
  const typing = !!el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || !!el.isContentEditable);
  if (typing && e.key !== 'Escape') return;   // 正在输入：打字/Tab/方向键全部直通
  const act = KEY2ACT[e.key];
  if (!act) return;
  e.preventDefault();
  window.__luInput && window.__luInput(act);
});

/* ---- 弹窗底部动作（data-act）：鼠标可点 ---- */
document.querySelectorAll('.acts span[data-act]').forEach((s) => {
  s.style.cursor = 'pointer';
  s.addEventListener('click', () => window.__luInput && window.__luInput(s.dataset.act));
});

pullSettings().then(() => { load('/'); checkInit(); });
