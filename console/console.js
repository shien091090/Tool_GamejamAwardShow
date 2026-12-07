'use strict';
// 網頁控制台: 編輯活動檔(自動存檔)並送指令給投影頁。
const $ = s => document.querySelector(s);
const SAVE_DELAY = 400;
const POLL_MS = 3000;
const OFFLINE = '連不到伺服器';
const BAD_NAME = /[\/\\:*?"<>|]/;

let S = {events: [], current: null, anims: []};  // 伺服器狀態(不含編輯中的活動)
let ev = null;          // 編輯中的活動資料
let tab = 'groups';
let pendingDel = null;  // {kind: 'group'|'ach', id}
let lastPlayed = null, muted = false;
let saveTimer = null, dirty = false, saving = Promise.resolve(true), retryDelay = 0;  // saving: 最近一次存檔是否成功

// ---- 小工具 ----
function h(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'test') e.dataset.test = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k in e && typeof v !== 'string') e[k] = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const k of kids.flat()) if (k != null && k !== false) e.append(k);
  return e;
}

async function api(path, body) {
  const opt = body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
  const r = await fetch(path, opt);
  let j = null;
  try { j = await r.json(); } catch (e) { /* 非 JSON 回應 */ }
  if (!r.ok) { const err = new Error((j && j.error) || String(r.status)); err.status = r.status; throw err; }
  return j;
}

const assetUrl = rel => rel ? `/events/${encodeURIComponent(S.current)}/${rel}` : '';
const animOf = id => S.anims.find(a => a.id === id);
const achOf = id => ev.achievements.find(a => a.id === id);

function nextId(items, prefix) {
  let n = 0;
  for (const it of items) { const m = new RegExp(`^${prefix}(\\d+)$`).exec(it.id || ''); if (m) n = Math.max(n, +m[1]); }
  return prefix + (n + 1);
}

function say(text, bad) { const m = $('#msg'); m.textContent = text || ''; m.className = bad ? 'bad' : ''; }
function setConn(n) {
  const c = $('#conn');
  c.textContent = n > 0 ? `投影連線: ${n}` : '投影連線: 0 · 投影頁未開啟';
  c.className = n > 0 ? 'ok' : 'bad';
  c.title = n > 0 ? '' : '投影頁沒有連線, 請按「開啟投影網頁」';
}
function setSaveState(text, bad) { const e = $('#saveState'); e.textContent = text; e.className = bad ? 'errtxt' : 'dim'; }

// ---- 存檔(去抖動) ----
function touch() {
  if (!ev) return;
  dirty = true;
  setSaveState('編輯中…');
  clearTimeout(saveTimer);
  saveTimer = setTimeout(flush, SAVE_DELAY);
}

// 回傳 Promise<boolean>: 目前的修改是否都已存進伺服器。失敗時保留修改並以退避間隔自動重試。
function flush() {
  clearTimeout(saveTimer);
  saveTimer = null;
  if (!ev || !S.current) return Promise.resolve(true);
  if (!dirty) return saving;
  dirty = false;
  const body = JSON.parse(JSON.stringify(ev));
  saving = saving.then(() => api('/api/event/save', body)).then(() => {
    retryDelay = 0;
    if (!dirty) setSaveState('✓ 已自動儲存');
    return true;
  }, e => {
    dirty = true;
    retryDelay = Math.min(retryDelay ? retryDelay * 2 : 2000, 15000);
    setSaveState(`⚠ 儲存失敗: ${e.message}(${retryDelay / 1000} 秒後重試)`, true);
    clearTimeout(saveTimer);
    saveTimer = setTimeout(flush, retryDelay);
    return false;
  });
  return saving;
}

// 存到沒有未存修改為止(存檔途中又有新修改時再存一次)
async function saveAll() {
  for (let i = 0; i < 5; i++) {
    if (!await flush()) return false;
    if (!dirty) return true;
  }
  return !dirty;
}

const NOT_SAVED = '修改還沒有存成功';

addEventListener('pagehide', () => {
  if (dirty && ev && S.current) navigator.sendBeacon('/api/event/save', new Blob([JSON.stringify(ev)], {type: 'application/json'}));
});

// ---- 載入 ----
async function load() {
  S = await api('/api/state');
  ev = S.event ? JSON.parse(JSON.stringify(S.event)) : null;
  pendingDel = null;
  dirty = false;
  clearTimeout(saveTimer);
  retryDelay = 0;
  if (typeof S.stageClients === 'number') setConn(S.stageClients);
  setSaveState('');
  renderAll();
}

function renderAll() {
  const sel = $('#evSel');
  sel.replaceChildren(...(S.events.length ? S.events.map(n => h('option', {value: n}, n)) : [h('option', {value: ''}, '(尚無活動)')]));
  sel.value = S.current || '';
  const has = !!ev;
  $('#title').value = has ? ev.title : '';
  $('#title').disabled = !has;
  $('#vol').value = has ? ev.vol : 0.8;
  volLabel();
  $('#paneEmpty').hidden = has;
  $('#paneGroups').hidden = !has || tab !== 'groups';
  $('#paneAch').hidden = !has || tab !== 'ach';
  $('#tabGroups').classList.toggle('on', tab === 'groups');
  $('#tabAch').classList.toggle('on', tab === 'ach');
  if (!has) return;
  if (tab === 'groups') renderGroups(); else renderAchs();
}

// ---- 組別分頁 ----
function renderGroups() {
  const cards = ev.groups.map(groupCard);
  cards.push(h('button', {class: 'addcard', test: 'add-group', onclick: addGroup}, '＋ 新增組別'));
  $('#groups').replaceChildren(...cards);
}

function refreshCard(g) {
  const old = document.querySelector(`.gcard[data-id="${CSS.escape(g.id)}"]`);
  if (old) old.replaceWith(groupCard(g, ev.groups.indexOf(g)));
}

function groupCard(g, i) {
  const anim = animOf(g.anim);
  const fallback = S.anims[0];
  const max = anim ? anim.maxAch : null;
  const n = g.ach.length;
  const over = max != null && n > max;
  const card = h('div', {class: 'gcard' + (over ? ' warn' : '') + (lastPlayed === g.id ? ' playing' : ''), test: 'group-card'});
  card.dataset.id = g.id;

  const name = h('input', {class: 'gname', test: 'group-name', value: g.name, maxlength: '40', placeholder: '隊名',
    oninput: e => { g.name = e.target.value; touch(); }});
  const head = h('div', {class: 'ghead'},
    h('span', {class: 'gno', title: `投影頁按數字鍵 ${i + 1} 也能播這組`}, String(i + 1)), name,
    h('button', {class: 'small', title: '往前移', disabled: i === 0, onclick: () => moveItem(ev.groups, i, -1)}, '◀'),
    h('button', {class: 'small', title: '往後移', disabled: i === ev.groups.length - 1, onclick: () => moveItem(ev.groups, i, 1)}, '▶'),
    h('button', {class: 'small del', test: 'group-delete', onclick: () => askDelete('group', g.id)}, '刪除'));

  const sel = h('select', {test: 'group-anim', class: anim ? '' : 'bad', onchange: e => { g.anim = e.target.value; touch(); refreshCard(g); }},
    S.anims.map(a => h('option', {value: a.id}, a.name)));
  if (!anim) sel.prepend(h('option', {value: g.anim}, `(找不到: ${g.anim || '未設定'})`));
  sel.value = g.anim;

  const mid = h('div', {class: 'gmid'},
    thumb(g.img, '無形象圖'),
    h('div', {class: 'side'},
      h('div', {class: 'line'}, '形象圖', pickButton('team', g, 'img', g.img ? '換圖' : '選圖')),
      h('div', {class: 'line'}, '動畫', sel)));

  const set = new Set(g.ach);
  const list = h('div', {class: 'achlist'}, ev.achievements.length ? ev.achievements.map(a => {
    const box = h('input', {type: 'checkbox', test: 'ach-check', checked: set.has(a.id), onchange: e => toggleAch(g, a.id, e.target.checked)});
    box.dataset.id = a.id;
    return h('label', {class: set.has(a.id) ? 'checked' : '', title: a.name}, box, h('span', null, a.name || '(未命名)'));
  }) : h('div', {class: 'none'}, '還沒有成就, 到「成就列表」分頁新增'));

  const foot = h('div', {class: 'gfoot'},
    h('span', {class: 'cnt'}, '已勾 ', h('b', null, String(n)), max != null ? ` / 動畫上限 ${max}` : ''),
    h('button', {class: 'play', test: 'play', onclick: () => play(g.id)}, '▶ 播放'));

  card.append(head, mid, list, foot);
  if (!anim) card.append(h('div', {class: 'note bad'}, `找不到動畫「${g.anim || '未設定'}」` + (fallback ? `, 播放時會改用「${fallback.name}」` : ', 目前沒有任何可用動畫')));
  if (over) card.append(h('div', {class: 'note warn'}, `勾了 ${n} 個, 超過「${anim.name}」最多能顯示的 ${max} 個`));
  if (pendingDel && pendingDel.kind === 'group' && pendingDel.id === g.id) card.append(confirmRow(`確定刪除「${g.name || '這組'}」?`));
  return card;
}

function toggleAch(g, id, on) {
  const set = new Set(g.ach);
  if (on) set.add(id); else set.delete(id);
  g.ach = ev.achievements.filter(a => set.has(a.id)).map(a => a.id);  // 依成就列表順序
  touch();
  refreshCard(g);
}

function addGroup() {
  const g = {id: nextId(ev.groups, 'g'), name: `第${ev.groups.length + 1}組`, img: '', anim: S.anims[0] ? S.anims[0].id : '', ach: []};
  ev.groups.push(g);
  touch();
  renderGroups();
  const inp = document.querySelector(`.gcard[data-id="${CSS.escape(g.id)}"] .gname`);
  if (inp) inp.scrollIntoView({block: 'nearest'});
}

// ---- 成就分頁 ----
function renderAchs() {
  $('#achs').replaceChildren(...ev.achievements.map(achRow));
}

function refreshRow(a) {
  const old = document.querySelector(`.arow[data-id="${CSS.escape(a.id)}"]`);
  if (old) old.replaceWith(achRow(a, ev.achievements.indexOf(a)));
}

function achRow(a, i) {
  const row = h('div', {class: 'arow', test: 'ach-row'});
  row.dataset.id = a.id;
  const note = h('div', {class: 'note warn', hidden: true});
  const img = thumb(a.card, '無圖', (w, ht) => {
    const bad = Math.abs(w - ht) / Math.max(w, ht) > 0.02;
    row.classList.toggle('warn', bad);
    note.hidden = !bad;
    note.textContent = bad ? `這張圖不是正方形(${w}×${ht}), 投影時會留邊; 建議換成正方形圖` : '';
  }, () => { row.classList.add('warn'); note.hidden = false; note.textContent = '圖片讀不到, 請重新選圖'; });
  const used = ev.groups.filter(g => g.ach.includes(a.id)).length;
  row.append(
    h('span', {class: 'ano'}, String(i + 1)), img,
    pickButton('card', a, 'card', a.card ? '換圖' : '選圖'),
    h('input', {class: 'aname', test: 'ach-name', value: a.name, maxlength: '40', placeholder: '成就名稱',
      oninput: e => { a.name = e.target.value; touch(); }}),
    h('span', {class: 'dim', title: '有幾組勾了這個成就'}, `${used} 組`),
    h('button', {class: 'small', title: '往上移', disabled: i === 0, onclick: () => moveItem(ev.achievements, i, -1)}, '▲'),
    h('button', {class: 'small', title: '往下移', disabled: i === ev.achievements.length - 1, onclick: () => moveItem(ev.achievements, i, 1)}, '▼'),
    h('button', {class: 'small del', test: 'ach-delete', onclick: () => askDelete('ach', a.id)}, '刪除'),
    note);
  if (pendingDel && pendingDel.kind === 'ach' && pendingDel.id === a.id)
    row.append(confirmRow(`確定刪除「${a.name || '這個成就'}」?` + (used ? ` 有 ${used} 組勾了它, 會一併取消勾選。` : '')));
  return row;
}

function addAch() {
  const a = {id: nextId(ev.achievements, 'a'), name: `成就${ev.achievements.length + 1}`, card: ''};
  ev.achievements.push(a);
  touch();
  renderAchs();
  const inp = document.querySelector(`.arow[data-id="${CSS.escape(a.id)}"] .aname`);
  if (inp) { inp.scrollIntoView({block: 'nearest'}); inp.focus(); inp.select(); }
}

// ---- 共用: 縮圖、選圖、排序、刪除 ----
function thumb(rel, emptyText, onSize, onFail) {
  const box = h('div', {class: 'thumb'});
  if (!rel) { box.textContent = emptyText; return box; }
  const img = h('img', {alt: ''});
  img.addEventListener('load', () => onSize && onSize(img.naturalWidth, img.naturalHeight));
  img.addEventListener('error', () => { box.title = '圖片讀不到'; if (onFail) onFail(); });
  img.src = assetUrl(rel);
  box.append(img);
  return box;
}

function pickButton(kind, item, field, label) {
  const inp = h('input', {type: 'file', accept: 'image/png,image/jpeg,image/webp,image/gif', hidden: true,
    onchange: () => { const f = inp.files[0]; inp.value = ''; if (f) upload(kind, item, field, f); }});
  return h('span', null, h('button', {class: 'small', onclick: () => inp.click()}, label), inp);
}

async function upload(kind, item, field, file) {
  const ev0 = ev;
  say(`上傳中: ${file.name}…`);
  try {
    const r = await fetch(`/api/upload?kind=${kind}&id=${encodeURIComponent(item.id)}`,
      {method: 'POST', headers: {'X-Filename': encodeURIComponent(file.name)}, body: file});
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(r.status === 413 ? '檔案太大(上限 20MB)' : r.status === 400 && /extension/.test(j.error || '') ? '只接受 png / jpg / webp / gif' : (j.error || r.status));
    if (ev !== ev0) return;  // 上傳途中切換了活動
    item[field] = j.path;
    touch();
    say(`已上傳: ${file.name}`);
    if (kind === 'team') refreshCard(item); else refreshRow(item);  // 只重畫這一項, 不打斷正在輸入的欄位
  } catch (e) {
    say(`上傳失敗: ${e.message}`, true);
  }
}

function moveItem(arr, i, d) {
  const j = i + d;
  if (j < 0 || j >= arr.length) return;
  [arr[i], arr[j]] = [arr[j], arr[i]];
  if (arr === ev.achievements) for (const g of ev.groups) g.ach = ev.achievements.filter(a => g.ach.includes(a.id)).map(a => a.id);
  touch();
  renderAll();
}

function askDelete(kind, id) { pendingDel = {kind, id}; renderAll(); }

function confirmRow(text) {
  return h('div', {class: 'confirm'}, h('span', null, text),
    h('button', {class: 'small yes', test: 'confirm-yes', onclick: doDelete}, '確定刪除'),
    h('button', {class: 'small', test: 'confirm-no', onclick: () => { pendingDel = null; renderAll(); }}, '取消'));
}

function doDelete() {
  const p = pendingDel;
  pendingDel = null;
  if (!p) return;
  if (p.kind === 'group') {
    ev.groups = ev.groups.filter(g => g.id !== p.id);
    if (lastPlayed === p.id) lastPlayed = null;
  } else {
    ev.achievements = ev.achievements.filter(a => a.id !== p.id);
    for (const g of ev.groups) g.ach = g.ach.filter(x => x !== p.id);
  }
  touch();
  renderAll();
}

// ---- 指令 ----
async function cmd(body) {
  try {
    const r = await api('/api/cmd', body);
    if (typeof r.clients === 'number') setConn(r.clients);
    if (r.msg) say(r.msg);
    else if (r.ok === false) say(r.error || '失敗', true);
    return r;
  } catch (e) {
    say(e.status === 501 ? '目前沒有接上主程式, 這個功能只在用 start.bat 開啟時能用' : `指令失敗: ${e.message}`, true);
    return null;
  }
}

async function play(gid) {
  // 投影頁會讀存檔, 先把最新修改存下去; 存不進去就不播, 免得播到舊資料
  if (!await saveAll()) return say(`${NOT_SAVED}, 先不播放(投影會播到舊資料), 存檔恢復後再按一次`, true);
  const g = ev && ev.groups.find(x => x.id === gid);
  if (!g) return;
  const prev = lastPlayed;
  lastPlayed = gid;
  if (prev && prev !== gid) { const p = ev.groups.find(x => x.id === prev); if (p) refreshCard(p); }
  refreshCard(g);
  const r = await cmd({cmd: 'play', g: gid});
  if (r && r.clients === 0) say('投影頁沒有連線, 請先按「開啟投影網頁」', true);
  else if (r) say(`播放中: ${g.name || '第' + (ev.groups.indexOf(g) + 1) + '組'}`);
}

let volSent = 0, volTimer = null;
function volLabel() { $('#volTxt').textContent = Math.round(+$('#vol').value * 100) + '%'; }
function onVol() {
  if (!ev) return;
  ev.vol = Math.round(+$('#vol').value * 100) / 100;
  volLabel();
  touch();
  clearTimeout(volTimer);  // 拖動中最多每 120ms 送一次
  const send = () => { volSent = Date.now(); cmd({cmd: 'setvol', v: ev.vol}); };
  if (Date.now() - volSent > 120) send(); else volTimer = setTimeout(send, 120);
}

// ---- 開新 / 切換活動 ----
function showNew(on) {
  $('#newForm').hidden = !on;
  $('#newErr').textContent = '';
  if (on) {
    $('#newCopy').checked = false;
    $('#newCopy').disabled = !S.current;
    $('#newName').value = '';
    $('#newName').focus();
  }
}

async function createEvent(e) {
  e.preventDefault();
  const name = $('#newName').value.trim();
  const err = t => { $('#newErr').textContent = t; };
  if (!name) return err('請輸入名稱');
  if (BAD_NAME.test(name) || name === '.' || name === '..') return err('名稱不能含有 / \\ : * ? " < > |');
  if (S.events.includes(name)) return err('已經有同名的活動');
  const copyFrom = $('#newCopy').checked && S.current ? S.current : null;
  if (!await saveAll()) return err(`${NOT_SAVED}, 先不建立新活動`);
  try {
    await api('/api/event/new', {name, copyFrom});
  } catch (x) {
    return err(x.status === 409 ? '已經有同名的活動' : `建立失敗: ${x.message}`);
  }
  showNew(false);
  lastPlayed = null;
  await load();
  say(`已建立活動「${name}」` + (copyFrom ? `(從「${copyFrom}」複製)` : ''));
}

async function switchEvent() {
  const name = $('#evSel').value;
  if (!name || name === S.current) return;
  if (!await saveAll()) {
    $('#evSel').value = S.current;
    return say(`${NOT_SAVED}, 先不切換活動; 存檔恢復後再切換`, true);
  }
  try {
    await api('/api/event/open', {name});
  } catch (x) {
    say(`開啟失敗: ${x.message}`, true);
  }
  lastPlayed = null;
  await load();
}

function setTab(t) {
  tab = t;
  pendingDel = null;
  renderAll();
}

// ---- 綁定 ----
$('#btnNew').addEventListener('click', () => showNew($('#newForm').hidden));
$('#newCancel').addEventListener('click', () => showNew(false));
$('#newForm').addEventListener('submit', createEvent);
$('#evSel').addEventListener('change', switchEvent);
$('#title').addEventListener('input', e => { if (ev) { ev.title = e.target.value; touch(); } });
$('#tabGroups').addEventListener('click', () => setTab('groups'));
$('#tabAch').addEventListener('click', () => setTab('ach'));
$('#btnAddAch').addEventListener('click', addAch);
$('#btnStandby').addEventListener('click', () => cmd({cmd: 'standby'}).then(r => r && say('已切到待機畫面')));
$('#btnReplay').addEventListener('click', () => lastPlayed ? play(lastPlayed) : say('還沒有播放過任何組別', true));
$('#btnMute').addEventListener('click', () => {
  muted = !muted;
  $('#btnMute').textContent = muted ? '🔈 取消靜音' : '🔇 靜音';
  $('#btnMute').classList.toggle('on', muted);
  cmd({cmd: 'mute', on: muted});
});
$('#vol').addEventListener('input', onVol);
$('#btnFull').addEventListener('click', () => cmd({cmd: 'fullscreen'}));
$('#btnStage').addEventListener('click', () => cmd({cmd: 'openStage'}));

// 控制台的事件連線: 伺服器靠它判斷控制台視窗是否還開著
new EventSource('/api/sse?role=console');

setInterval(async () => {
  try {
    const st = await api('/api/state');
    if (typeof st.stageClients === 'number') setConn(st.stageClients);
    if ($('#msg').textContent === OFFLINE) say('');
  } catch (e) { setConn(0); say(OFFLINE, true); }
}, POLL_MS);

load().then(() => { window.__consoleReady = true; }, e => say(`載入失敗: ${e.message}`, true));
