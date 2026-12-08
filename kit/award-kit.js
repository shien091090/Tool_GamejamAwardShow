/* award-kit: 頒獎動畫共用工具包。接口說明見 docs/ANIM_API.md。
   動畫頁: <script src="../../kit/award-kit.js"></script> 後呼叫 AwardKit.run((stage, data, kit) => {...})
   投影外殼: 只用 AwardKit.audio(不呼叫 run)。 */
(() => {
'use strict';
const KIT = new URL('.', (document.currentScript && document.currentScript.src) || location.href).href;
const Q = new URLSearchParams(location.search);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const SPEED = (() => { const k = parseFloat(Q.get('speed')); return isFinite(k) && k > 0 ? k : 1; })();
const T = ms => (+ms || 0) / SPEED;   // 所有排程時間都經過這裡, ?speed=k 才能全面生效

/* ---------- 音效(Web Audio, 預先解碼) ---------- */
const AU = {ctx: null, master: null, banks: [], vol: .8, muted: false, mus: null, want: null, timers: [], loops: []};
const ensureCtx = () => {
  if (AU.ctx) return AU.ctx;
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    AU.ctx = new AC();
    AU.master = AU.ctx.createGain();
    AU.master.gain.value = AU.muted ? 0 : AU.vol;
    AU.master.connect(AU.ctx.destination);
  } catch (e) { console.warn('音效關閉', e); AU.ctx = null; }
  return AU.ctx;
};
const resume = () => { if (AU.ctx && AU.ctx.state !== 'running') AU.ctx.resume().catch(() => {}); };
addEventListener('pointerdown', resume);
addEventListener('keydown', resume);

const decode = async url => {
  try {
    const r = await fetch(url);
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return await AU.ctx.decodeAudioData(await r.arrayBuffer());
  } catch (e) { console.warn('音檔讀取失敗', url, e && e.message); return null; }
};
// 一個 sound.json = 一個 bank; 檔案路徑相對於該 sound.json
const loadBank = async (url, keep) => {
  let cfg;
  try {
    const r = await fetch(url, {cache: 'no-store'});
    if (!r.ok) return null;
    cfg = await r.json();
  } catch (e) { return null; }
  const bank = {url, cfg, buf: {}}, jobs = [];
  for (const kind of ['sfx', 'music']) {
    for (const [name, v] of Object.entries((cfg && cfg[kind]) || {})) {
      if (!v || !v.file || (keep && !keep(kind, name))) continue;
      const files = [[`${kind}.${name}`, v.file]];
      if (kind === 'sfx' && Array.isArray(v.variants)) v.variants.forEach((f, i) => files.push([`${kind}.${name}#${i}`, f]));
      for (const [key, f] of files) jobs.push(decode(new URL(f, url).href).then(b => { if (b) bank.buf[key] = b; }));
    }
  }
  await Promise.all(jobs);
  return bank;
};
// 依 bank 順序(動畫自己的優先)找第一個有解碼好音檔的條目
const find = (kind, name, variant) => {
  for (const bk of AU.banks) {
    const c = bk.cfg[kind] && bk.cfg[kind][name];
    if (!c) continue;
    let key = `${kind}.${name}`;
    if (variant != null && Array.isArray(c.variants) && c.variants.length) key += '#' + (Math.abs(variant | 0) % c.variants.length);
    const b = bk.buf[key];
    if (b) return {b, c};
  }
  return null;
};
const applyVol = () => { if (AU.master) AU.master.gain.setTargetAtTime(AU.muted ? 0 : AU.vol, AU.ctx.currentTime, .05); };

const sfx = (name, o = {}) => {
  if (!AU.ctx) return null;
  const hit = find('sfx', name, o.variant);
  if (!hit) return null;
  resume();
  const {b, c} = hit, src = AU.ctx.createBufferSource(), g = AU.ctx.createGain();
  src.buffer = b;
  src.playbackRate.value = o.rate || 1;
  g.gain.value = (c.vol ?? .8) * (o.vol ?? 1);
  src.connect(g).connect(AU.master);
  const off = c.offset || 0;
  if (o.dur || c.loop) {
    src.loop = true; src.loopStart = off; src.loopEnd = b.duration;
    src.start(0, off);
    if (o.dur) src.stop(AU.ctx.currentTime + T(o.dur) / 1000);
    AU.loops.push(src);
  } else src.start(0, off);
  return src;
};
const stopMusic = (fade = 1.2) => {
  if (!AU.mus) return;
  const o = AU.mus, now = AU.ctx.currentTime;
  o.g.gain.cancelScheduledValues(now);
  o.g.gain.setValueAtTime(o.g.gain.value, now);
  o.g.gain.linearRampToValueAtTime(0, now + fade);
  try { o.src.stop(now + fade + .1); } catch (e) { /* 已停止 */ }
  AU.mus = null;
};
const music = name => {
  if (!AU.ctx) return;
  const hit = find('music', name);
  if (!hit) { AU.want = name; return; }   // 還沒載完: 載完後補播
  AU.want = null;
  if (AU.mus && AU.mus.name === name) return;
  resume();
  stopMusic();
  const {b, c} = hit, now = AU.ctx.currentTime, src = AU.ctx.createBufferSource(), g = AU.ctx.createGain();
  src.buffer = b; src.loop = true; src.loopStart = c.start || 0; src.loopEnd = b.duration;
  g.gain.setValueAtTime(0, now);
  g.gain.linearRampToValueAtTime(c.vol ?? .5, now + 1.2);
  src.connect(g).connect(AU.master);
  src.start(now, c.start || 0);
  AU.mus = {name, src, g};
};
const clearCues = () => {
  AU.timers.forEach(clearTimeout); AU.timers = [];
  AU.loops.forEach(s => { try { s.stop(); } catch (e) { /* 已停止 */ } }); AU.loops = [];
};
const audio = {
  // 載入多個 sound.json, 陣列順序 = 查找優先順序; 檔案缺漏只 warn, 永不 reject
  // keep(kind, name) 可選: 回傳 false 的條目不解碼(動畫 iframe 只需要自己用到的音樂)
  init: async (urls = [], keep) => {
    if (!ensureCtx()) return;
    const banks = await Promise.all(urls.map(u => loadBank(new URL(u, location.href).href, keep)));
    AU.banks = banks.filter(Boolean);
    applyVol();
    if (AU.want) music(AU.want);
  },
  cue: (ms, name, o) => { AU.timers.push(setTimeout(() => sfx(name, o || {}), T(ms))); },
  music,
  setVol: v => { const x = parseFloat(v); if (isFinite(x)) { AU.vol = clamp(x, 0, 1.5); applyVol(); } },
  mute: on => { AU.muted = on == null ? !AU.muted : !!on; applyVol(); },
  stopAll: () => { clearCues(); AU.want = null; if (AU.ctx) stopMusic(.3); },
};

/* ---------- 畫面工具(由現行 index.html 搬來, 時間一律經過 T()) ---------- */
const EZ = 'cubic-bezier(.2,.8,.2,1)', POP = 'cubic-bezier(.3,1.6,.5,1)';
const A = (el, kf, o = {}) => {
  const op = Object.assign({duration: 600, fill: 'both', easing: EZ}, o);
  if (typeof op.duration === 'number') op.duration = T(op.duration);
  if (op.delay) op.delay = T(op.delay);
  if (op.endDelay) op.endDelay = T(op.endDelay);
  return el.animate(kf, op);
};
const h = (p, cls, txt) => { const e = document.createElement('div'); if (cls) e.className = cls; if (txt != null) e.textContent = txt; p.appendChild(e); return e; };
const C = s => 'translate(-50%,-50%) ' + s;
const at = (e, x, y) => { e.style.left = x + '%'; e.style.top = y + '%'; return e; };
const inn = (e, t, d = 400) => A(e, [{opacity: 0}, {opacity: 1}], {delay: t, duration: d});
const out = (e, t, d = 400) => A(e, [{opacity: 1}, {opacity: 0}], {delay: t, duration: d, fill: 'forwards'});
const stp = (b, n) => n <= 5 ? b : Math.round(b * Math.max(.55, 5 / n));
const layout = (n, [x0, y0, x1, y1], w, hh, maxC = 5, maxS = 1) => {
  let b = null;
  for (let c = 1; c <= Math.min(n, maxC); c++) {
    const r = Math.ceil(n / c), sc = Math.min(maxS, (x1 - x0) / (c * w), (y1 - y0) / (r * hh)), sco = sc - (c * r - n) * .03;
    if (!b || sco >= b.sco - 1e-6) b = {c, r, sc, sco};
  }
  if (!b) return {sc: 1, p: []};
  const {c, r, sc} = b, dx = Math.min((x1 - x0) / c, w * sc * 1.25), dy = Math.min((y1 - y0) / r, hh * sc * 1.35), cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
  return {sc, p: [...Array(n)].map((_, i) => {
    const ri = Math.floor(i / c), ci = i % c, inRow = Math.min(c, n - ri * c);
    return [cx + (ci - (inRow - 1) / 2) * dx, cy + (ri - (r - 1) / 2) * dy];
  })};
};
const fitW = (el, maxPx) => { const w = el.offsetWidth; if (w > maxPx) { const fs = parseFloat(getComputedStyle(el).fontSize); el.style.fontSize = fs * maxPx / w + 'px'; } };
const stars = (p, n) => { let s = 7; const R = () => (s = s * 16807 % 2147483647) / 2147483647; for (let k = 0; k < n; k++) { const d = at(h(p, 'dust'), R() * 100, R() * 100); d.style.opacity = .15 + R() * .5; } };
const burst = (s, x, y, c, t, n = 18, r = 6) => {
  for (let k = 0; k < n; k++) {
    const p = at(h(s, 'spark'), x, y); p.style.background = c;
    const a = k / n * Math.PI * 2, rr = k % 2 ? r : r * .7;
    A(p, [{transform: C(''), opacity: 1}, {transform: `translate(calc(-50% + ${(Math.cos(a) * rr).toFixed(2)}em),calc(-50% + ${(Math.sin(a) * rr).toFixed(2)}em))`, opacity: 0}],
      {delay: t, duration: 1000, fill: 'forwards', easing: 'cubic-bezier(.1,.7,.3,1)'});
  }
};
const popIn = (e, x, y, t, from, sc = 1) => A(e, [
  {left: (from ? from[0] : x) + '%', top: (from ? from[1] : y) + '%', opacity: 0, transform: C(`scale(${.2 * sc})`)},
  {left: x + '%', top: y + '%', opacity: 1, transform: C(`scale(${1.1 * sc})`), offset: .75},
  {left: x + '%', top: y + '%', opacity: 1, transform: C(`scale(${sc})`)}], {delay: t, duration: 650});
// 成就卡片: 正方形 div.ach-card, 內含 contain 的圖; 沒圖(或圖載入失敗)時顯示名稱方塊
const card = (p, ach) => {
  const e = h(p, 'ach-card'), name = (ach && ach.name) || '';
  const textBox = () => { e.textContent = ''; h(e, 'ach-name', name); };
  if (ach && ach.card) {
    const img = document.createElement('img');
    img.alt = name; img.draggable = false; img.onerror = textBox; img.src = ach.card;
    e.appendChild(img);
  } else textBox();
  return e;
};

/* ---------- 一次播放的 kit 物件 ---------- */
let timers = [], finished = false, onEnded = () => {}, playToken = 0;
const later = (ms, fn) => { timers.push(setTimeout(fn, T(ms))); };
const makeKit = (data, tok) => ({
  A, h, C, at, inn, out, stp, fitW, stars, burst, popIn, layout, card, EZ, POP, later,
  speed: SPEED,
  cue: audio.cue,
  music: audio.music,
  art: p => {
    if (data.teamImg) { const e = document.createElement('img'); e.src = data.teamImg; e.alt = data.team || ''; p.appendChild(e); return e; }
    return h(p, 'noart', data.team || '');
  },
  ended: (ms = 0) => later(ms, () => { if (tok !== playToken || finished) return; finished = true; AwardKit.done = true; onEnded(); }),
});

const normData = d => {
  d = Object.assign({team: '', teamImg: null, achievements: [], allAchievements: [], total: 0, vol: null, muted: null}, d || {});
  if (!Array.isArray(d.achievements)) d.achievements = [];
  if (!Array.isArray(d.allAchievements)) d.allAchievements = [];
  if (typeof d.total !== 'number') d.total = d.allAchievements.length;
  return d;
};
const demoData = n => {
  const noImg = Q.get('img') === '0';
  const all = [...Array(Math.max(n, 10))].map((_, i) => ({name: `成就 ${i + 1}`, card: noImg ? null : `${KIT}demo/ach-${(i % 10) + 1}.png`}));
  return {team: '示範隊伍', teamImg: noImg ? null : KIT + 'demo/team.png', achievements: all.slice(0, n),
          allAchievements: all, total: all.length, vol: AU.vol, muted: AU.muted};
};

let fontReady = Promise.resolve();
const loadCss = () => new Promise(res => {
  const l = document.createElement('link');
  l.rel = 'stylesheet'; l.href = KIT + 'award-kit.css';
  l.onload = l.onerror = () => res();
  document.head.appendChild(l);
  const f = document.createElement('link');   // 字型: 不等待, 離線時退回系統字型
  f.rel = 'stylesheet'; f.href = 'https://fonts.googleapis.com/css2?family=Noto+Sans+TC:wght@400;700;900&display=swap';
  fontReady = new Promise(r => { f.onload = f.onerror = () => r(); })
    .then(() => document.fonts.load('700 1em "Noto Sans TC"')).catch(() => {});
  document.head.appendChild(f);
});
const withTimeout = (p, ms) => Promise.race([p, new Promise(r => setTimeout(r, ms))]);

let started = false;
const run = play => {
  if (started) return; started = true;
  (async () => {
    if (document.readyState === 'loading') await new Promise(r => addEventListener('DOMContentLoaded', r, {once: true}));
    await loadCss();
    const wrap = h(document.body, ''); wrap.id = 'wrap';
    const stageEl = h(wrap, ''); stageEl.id = 'stage';
    let meta = {};
    try { const r = await fetch('anim.json', {cache: 'no-store'}); if (r.ok) meta = (await r.json()) || {}; } catch (e) { /* 沒有 anim.json 也能跑 */ }
    // iframe 模式: 只解碼音效與 anim.json 指定的音樂, 待機音樂是外殼的事, 不重複解碼
    const keep = window.parent !== window ? (kind, name) => kind === 'sfx' || name === meta.music : null;
    await withTimeout(audio.init([new URL('audio/sound.json', location.href).href, KIT + 'audio/sound.json'], keep), 8000);

    const start = raw => {
      const data = normData(raw);
      const tok = ++playToken;   // 每次播放一個 token, 舊的 ended/排程不能結束新的一次
      timers.forEach(clearTimeout); timers = [];
      clearCues();
      if (AU.mus) stopMusic(.3);   // 重播/換組: 先停掉上一次的音樂, 沒有 anim.json 的 music 時才不會殘留
      stageEl.getAnimations({subtree: true}).forEach(a => a.cancel());
      stageEl.innerHTML = '';
      finished = false; AwardKit.done = false;
      if (typeof data.vol === 'number') audio.setVol(data.vol);
      if (data.muted != null) audio.mute(!!data.muted);
      const sc = h(stageEl, 'sc'), kit = makeKit(data, tok);
      AwardKit._kit = kit;
      if (meta.music) audio.music(meta.music);
      try { play(sc, data, kit); } catch (e) { console.error('動畫執行錯誤', e); kit.ended(0); }
      return {sc, data};
    };

    if (window.parent !== window) {
      onEnded = () => window.parent.postMessage({type: 'ended'}, '*');
      addEventListener('message', e => {
        if (e.source !== window.parent) return;
        const m = e.data || {};
        if (m.type === 'play') start(m.data);
        else if (m.type === 'setvol') audio.setVol(m.vol);
        else if (m.type === 'mute') audio.mute(m.on);
      });
      await withTimeout(fontReady, 1500);   // 等字型, fitW/layout 才量得到正確寬度
      // 鍵盤焦點若落在 iframe 內, 把按鍵轉給外殼(外殼的快捷鍵才不會失效)
      addEventListener('keydown', e => window.parent.postMessage({type: 'key', key: e.key, repeat: e.repeat,
        ctrlKey: e.ctrlKey, metaKey: e.metaKey, altKey: e.altKey}, '*'));
      window.parent.postMessage({type: 'ready'}, '*');
      return;
    }

    // 示範模式: 單獨開啟動畫頁
    document.body.classList.add('kit-demo');
    let n = clamp(parseInt(Q.get('n') ?? '4', 10) || 0, 0, 15), cur = null;
    onEnded = () => {
      const {sc, data} = cur;
      h(sc, 'kit-end', `結束(解鎖 ${data.achievements.length} / ${data.total})`);
      audio.cue(0, 'finale');
    };
    const box = h(document.body, ''); box.id = 'kit-demo';
    h(box, '', '成就數');
    const inp = document.createElement('input');
    inp.type = 'number'; inp.min = 0; inp.max = 15; inp.value = n;
    box.appendChild(inp);
    const btn = document.createElement('button');
    btn.type = 'button'; btn.textContent = '重播';
    box.appendChild(btn);
    const replay = () => { n = clamp(parseInt(inp.value, 10) || 0, 0, 15); inp.value = n; cur = start(demoData(n)); };
    btn.onclick = replay;
    inp.onkeydown = e => { if (e.key === 'Enter') replay(); };
    replay();
  })().catch(e => console.error('award-kit 啟動失敗', e));
};

window.AwardKit = {run, audio, done: false, _decodedKeys: () => AU.banks.flatMap(b => Object.keys(b.buf)), _kit: makeKit(normData({}), 0)};
})();
