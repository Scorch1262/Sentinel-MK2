/* Sentinel MK2 – Weboberfläche */
'use strict';
const $ = s => document.querySelector(s);
const $$ = s => Array.from(document.querySelectorAll(s));
function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  if (attrs) for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'style' && typeof v === 'object') Object.assign(e.style, v);
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'html') e.innerHTML = v;
    else if (k in e && typeof v !== 'string') e[k] = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const k of kids.flat()) if (k !== null && k !== undefined && k !== false) e.append(k.nodeType ? k : String(k));
  return e;
}
async function api(path, opts) {
  const o = opts || {};
  const r = await fetch(path, {method: o.method || (o.body ? 'POST' : 'GET'),
    headers: o.body ? {'Content-Type': 'application/json'} : {}, body: o.body ? JSON.stringify(o.body) : undefined});
  let d = null;
  try { d = await r.json(); } catch (e) { d = null; }
  if (!r.ok) throw new Error((d && d.error) || ('HTTP ' + r.status));
  return d;
}
function toast(msg, cls, ms) {
  const t = $('#toast');
  t.textContent = msg; t.className = 'toast show ' + (cls || '');
  clearTimeout(t._h); t._h = setTimeout(() => t.className = 'toast', ms || 2600);
}
const pad = n => String(n).padStart(2, '0');
function fmtTime(ts, withDate) {
  if (!ts) return '–';
  const d = new Date(ts * 1000), now = new Date();
  const t = pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds());
  if (!withDate && d.toDateString() === now.toDateString()) return t;
  return pad(d.getDate()) + '.' + pad(d.getMonth() + 1) + '.' + (withDate === 'full' ? d.getFullYear() + ' ' : ' ') + t;
}
function ago(ts) {
  if (!ts) return '–';
  const s = Date.now() / 1000 - ts;
  if (s < 60) return 'vor ' + Math.max(1, Math.round(s)) + ' s';
  if (s < 3600) return 'vor ' + Math.round(s / 60) + ' min';
  if (s < 86400) return 'vor ' + Math.round(s / 3600) + ' h';
  return 'vor ' + Math.round(s / 86400) + ' Tagen';
}

/* ------------------------------------------------------------ Modal */
function openModal(content, narrow) {
  const b = $('#mbox'); b.className = 'box' + (narrow ? ' narrow' : ''); b.innerHTML = '';
  b.append(el('button', {class: 'btn-mini x', onclick: closeModal}, '✕ Schließen'), content);
  $('#modal').hidden = false; document.body.style.overflow = 'hidden';
}
function closeModal() { $('#modal').hidden = true; $('#mbox').innerHTML = ''; document.body.style.overflow = ''; S.modalObj = null; }
$('#modal').addEventListener('mousedown', e => { if (e.target.id === 'modal') closeModal(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#modal').hidden) closeModal(); });
const S = {tab: 'live', meta: null, state: null, cfg: null, live: {}, big: false, showMask: false, alarmSeq: null};

/* ------------------------------------------------------------ Tabs */
function showTab(t) {
  S.tab = t;
  $$('#tabs button').forEach(b => b.classList.toggle('on', b.dataset.tab === t));
  $$('main > section').forEach(s => s.hidden = s.id !== 'tab-' + t);
  try { localStorage.setItem('sentinel2_tab', t); } catch (e) {}
  if (t === 'live') renderLive(true);
  if (t === 'alarms') loadAlarms();
  if (t === 'events') { initEvents(); loadEvents(true); }
  if (t === 'settings') loadSettings();
}
$$('#tabs button').forEach(b => b.onclick = () => showTab(b.dataset.tab));

/* ------------------------------------------------------------ Status */
let beepCtx = null;
function beep() {
  try {
    beepCtx = beepCtx || new (window.AudioContext || window.webkitAudioContext)();
    const t0 = beepCtx.currentTime;
    [0, .22, .44].forEach((d, i) => {
      const o = beepCtx.createOscillator(), g = beepCtx.createGain();
      o.type = 'square'; o.frequency.value = i === 1 ? 660 : 880;
      g.gain.setValueAtTime(.0001, t0 + d); g.gain.exponentialRampToValueAtTime(.12, t0 + d + .02);
      g.gain.exponentialRampToValueAtTime(.0001, t0 + d + .18);
      o.connect(g); g.connect(beepCtx.destination); o.start(t0 + d); o.stop(t0 + d + .2);
    });
  } catch (e) {}
}
document.addEventListener('click', () => { try { if (beepCtx && beepCtx.state === 'suspended') beepCtx.resume(); } catch (e) {} });

async function pollState() {
  try {
    const st = await api('/api/state');
    S.state = st;
    $('#ver').textContent = 'v' + st.version;
    const on = st.streams.filter(s => s.online).length;
    const mov = st.streams.filter(s => s.motion).length;
    const h = $('#hstat'); h.innerHTML = '';
    h.append(el('span', null, el('span', {class: 'status-dot ' + (st.streams.length && on === st.streams.length ? 'online' : on ? 'warn' : 'idle')}),
      ' Streams ', el('b', null, on + '/' + st.streams.length)));
    h.append(el('span', null, el('span', {class: 'status-dot ' + (mov ? 'alarm' : 'online')}), ' Bewegung ', el('b', null, mov ? mov + '×' : 'ruhig')));
    if (st.sys && st.sys.cpu != null) h.append(el('span', null, 'CPU ', el('b', null, st.sys.cpu + ' %')));
    else if (st.load) h.append(el('span', null, 'Last ', el('b', null, st.load[0])));
    if (st.sys && st.sys.temp != null) h.append(el('span', null, el('b', {style: {color: st.sys.temp >= 80 ? 'var(--danger)' : ''}}, st.sys.temp + ' °C')));
    if (st.sys && st.sys.mem_total) h.append(el('span', null, 'RAM ', el('b', null, st.sys.mem_total >= 2048 ?
      (st.sys.mem_used / 1024).toFixed(1) + '/' + (st.sys.mem_total / 1024).toFixed(1) + ' GB' : st.sys.mem_used + '/' + st.sys.mem_total + ' MB')));
    h.append(el('span', {class: 'clock'}, el('b', null, st.time_text)));
    if (st.update && (st.update.available || st.update.busy)) h.prepend(el('button', {class: 'btn-mini on', onclick: () => { showTab('settings'); setTimeout(() => { const u = $('#updPanel'); if (u) u.scrollIntoView({behavior: 'smooth'}); }, 400); }},
      st.update.busy ? '⟳ Update läuft …' : '⬆ Update v' + st.update.remote));
    if (S.updating && st.version !== S.updating) { toast('Update auf v' + st.version + ' installiert'); setTimeout(() => location.reload(), 1200); S.updating = null; }
    const pill = $('#pill'); pill.hidden = !st.unack; pill.textContent = st.unack;
    if (S.alarmSeq !== null && st.alarm_seq > S.alarmSeq) newAlarm();
    S.alarmSeq = st.alarm_seq;
    if (S.tab === 'live') renderLive(false);
    if (S.tab === 'settings') updateSettingsStatus();
  } catch (e) {
    $('#hstat').innerHTML = '';
    $('#hstat').append(el('span', null, el('span', {class: 'status-dot' + (S.updating ? ' warn' : '')}), S.updating ? ' Neustart nach Update …' : ' Verbindung zum Gerät unterbrochen'));
  }
}
async function newAlarm() {
  try {
    const ev = await api('/api/alarm_events?limit=1');
    if (!ev.length) return;
    const t = $('#toast');
    t.textContent = '⚠ ALARM: ' + ev[0].text; t.className = 'toast show alarm';
    t.onclick = () => { t.className = 'toast'; showTab('alarms'); };
    clearTimeout(t._h); t._h = setTimeout(() => t.className = 'toast', 12000);
    const rules = await api('/api/alarms');
    const r = rules.find(x => x.id === ev[0].alarm_id);
    if (S.state.ui.sound && (!r || r.sound)) beep();
    if (S.tab === 'alarms') loadAlarms();
  } catch (e) {}
}

/* ------------------------------------------------------------ Masken (ausgeblendete Bereiche) */
const GW = 32, GH = 18;
function maskBits(hex) {
  const bits = new Array(GW * GH).fill(false);
  if (!hex) return bits;
  let s = '';
  for (const c of hex) s += parseInt(c, 16).toString(2).padStart(4, '0');
  s = s.padStart(GW * GH, '0').slice(-GW * GH);
  for (let i = 0; i < bits.length; i++) bits[i] = s[i] === '1';
  return bits;
}
function maskHex(bits) {
  if (!bits.some(Boolean)) return '';
  let h = '';
  for (let i = 0; i < bits.length; i += 4) h += (bits[i] * 8 + bits[i + 1] * 4 + bits[i + 2] * 2 + bits[i + 3]).toString(16);
  return h;
}
function maskOverlay(hex) {
  const bits = maskBits(hex), ov = el('div', {class: 'mask-ov'});
  bits.forEach((b, i) => { if (b) ov.append(el('i', {style: {left: (i % GW) / GW * 100 + '%', top: Math.floor(i / GW) / GH * 100 + '%',
    width: 100 / GW + '%', height: 100 / GH + '%'}})); });
  return ov;
}
function openMaskEditor(s, onDone) {
  const bits = maskBits(s.mask);
  const grid = el('div', {class: 'mask-grid'});
  const cells = bits.map((b, i) => el('i', {class: b ? 'on' : ''}));
  cells.forEach(c => grid.append(c));
  let paint = null;
  const set = (i, v) => { bits[i] = v; cells[i].className = v ? 'on' : ''; };
  const at = e => { const r = grid.getBoundingClientRect(), p = e.touches ? e.touches[0] : e;
    const x = Math.floor((p.clientX - r.left) / r.width * GW), y = Math.floor((p.clientY - r.top) / r.height * GH);
    return x >= 0 && x < GW && y >= 0 && y < GH ? y * GW + x : -1; };
  const down = e => { const i = at(e); if (i < 0) return; e.preventDefault(); paint = !bits[i]; set(i, paint); };
  const move = e => { if (paint === null) return; const i = at(e); if (i >= 0) { e.preventDefault(); set(i, paint); } };
  const up = () => { paint = null; };
  grid.addEventListener('mousedown', down); grid.addEventListener('mousemove', move); window.addEventListener('mouseup', up);
  grid.addEventListener('touchstart', down, {passive: false}); grid.addEventListener('touchmove', move, {passive: false}); grid.addEventListener('touchend', up);
  const img = el('img', {alt: ''});
  const wrap = el('div', {class: 'mask-wrap'}, img, grid);
  img.onload = () => { wrap.style.aspectRatio = img.naturalWidth + '/' + img.naturalHeight; };
  img.onerror = () => wrap.classList.add('noimg');
  img.src = s.id ? '/api/stream/' + s.id + '.jpg?' + Date.now() : '';
  openModal(el('div', null, el('h2', null, 'Bereiche ausblenden · ', el('span', {class: 'acc'}, s.name || '')),
    el('p', {class: 'muted small'}, 'Felder anklicken oder mit gedrückter Maustaste/Finger überstreichen. Ausgeblendete Bereiche (rot schraffiert) werden bei der Bewegungserkennung ignoriert – z. B. Bäume, Straße, Nachbargrundstück, Zeitstempel der Kamera.'),
    wrap,
    el('div', {class: 'actions'},
      el('button', {class: 'btn', onclick: () => { s.mask = maskHex(bits); closeModal(); onDone && onDone(); toast('Übernommen – „Streams speichern“ nicht vergessen'); }}, 'Übernehmen'),
      el('button', {class: 'btn btn-ghost', onclick: () => bits.forEach((_, i) => set(i, false))}, 'Alles frei'),
      el('button', {class: 'btn btn-ghost', onclick: () => bits.forEach((_, i) => set(i, !bits[i]))}, 'Umkehren'),
      el('button', {class: 'btn btn-ghost', onclick: closeModal}, 'Abbrechen'))));
}

/* ------------------------------------------------------------ Live */
function renderLive(full) {
  const st = S.state; if (!st) return;
  const grid = $('#liveGrid');
  grid.classList.toggle('big', S.big);
  if (!st.streams.length) {
    grid.innerHTML = '';
    grid.append(el('div', {class: 'empty', style: {gridColumn: '1/-1'}}, el('b', null, 'Noch keine Kamera eingerichtet'),
      'Unter ', el('a', {href: '#', onclick: e => { e.preventDefault(); showTab('settings'); }}, 'Einstellungen → Streams'),
      ' die RTSP-Adressen der Kameras eintragen.'));
    return;
  }
  const ids = st.streams.map(s => s.id).join(',') + '|' + S.showMask;
  if (full || grid.dataset.ids !== ids) {
    grid.innerHTML = ''; grid.dataset.ids = ids;
    const token = S.liveToken = (S.liveToken || 0) + 1;
    st.streams.forEach(s => {
      const view = el('div', {class: 'cam-view', id: 'v-' + s.id});
      const img = el('img', {alt: '', id: 'img-' + s.id});
      const sc = S.cfg && S.cfg.streams.find(x => x.id === s.id);
      view.append(img, S.showMask && sc && sc.mask ? maskOverlay(sc.mask) : '', el('div', {class: 'ov', id: 'ov-' + s.id}), el('div', {class: 'msg', id: 'msg-' + s.id}));
      view.ondblclick = () => { if (view.requestFullscreen) view.requestFullscreen(); };
      grid.append(el('div', {class: 'cam', id: 'cam-' + s.id},
        el('div', {class: 'cam-head'}, el('span', {class: 'status-dot', id: 'dot-' + s.id}), el('h3', null, s.name),
          el('span', {class: 'meta', id: 'meta-' + s.id}),
          el('button', {class: 'btn-mini', title: 'Vollbild', onclick: () => view.requestFullscreen && view.requestFullscreen()}, '⛶')),
        view, el('div', {class: 'cam-foot', id: 'foot-' + s.id})));
      liveLoop(s.id, img, token);
    });
  }
  st.streams.forEach(s => {
    const dot = $('#dot-' + s.id), meta = $('#meta-' + s.id), msg = $('#msg-' + s.id), view = $('#v-' + s.id);
    if (!dot) return;
    dot.className = 'status-dot ' + (s.online ? 'online' : s.status === 'verbinde' ? 'warn' : '');
    meta.textContent = s.online ? (s.size ? s.size[0] + '×' + s.size[1] + ' · ' : '') + s.fps + ' fps' + (s.codec ? ' · ' + s.codec : '') : s.status;
    msg.textContent = s.online ? '' : (s.status === 'verbinde' ? 'Verbinde …' : (s.error || s.status));
    msg.style.display = s.online ? 'none' : 'flex';
    if (s.size) view.style.aspectRatio = s.size[0] + '/' + s.size[1];
  });
}
/* Live-Bild: jeweils das naechste JPEG abholen (kurze Anfragen statt MJPEG, damit
   auch bei vielen Kameras genug Browser-Verbindungen fuer die Oberflaeche frei bleiben) */
async function liveLoop(sid, img, token) {
  let last = -1, url = null;
  while (S.liveToken === token) {
    if (S.tab !== 'live' || document.hidden) { await new Promise(r => setTimeout(r, 700)); continue; }
    try {
      const r = await fetch('/api/stream/' + sid + '.jpg?after=' + last, {cache: 'no-store'});
      if (!r.ok) throw new Error(r.status);
      last = +(r.headers.get('X-Frame') || last);
      const b = await r.blob();
      if (S.liveToken !== token) break;
      const u = URL.createObjectURL(b);
      img.src = u;
      if (url) URL.revokeObjectURL(url);
      url = u;
    } catch (e) { await new Promise(r => setTimeout(r, 2500)); }
  }
  if (url) URL.revokeObjectURL(url);
}
async function pollLive() {
  if (S.tab !== 'live' || !S.state) return;
  try {
    const live = await api('/api/live');
    S.live = live;
    for (const s of S.state.streams) {
      const ov = $('#ov-' + s.id), foot = $('#foot-' + s.id), cam = $('#cam-' + s.id);
      if (!ov) continue;
      const L = live[s.id];
      drawBoxes(ov, L);
      cam.classList.toggle('moving', !!(L && L.boxes.length));
      foot.innerHTML = '';
      const sc = (S.cfg && S.cfg.streams.find(x => x.id === s.id)) || {};
      if (s.analysis === 'off') foot.append(el('span', {class: 'muted mono small'}, 'Bewegungserkennung aus – nur Live-Bild'));
      else if (!L) foot.append(el('span', {class: 'muted mono small'}, 'warte auf Bilder …'));
      else {
        const thr = sc.motion_pct || 0.5, pct = Math.min(100, L.area / Math.max(thr * 4, 0.01) * 100);
        foot.append(el('span', {class: 'meter', title: 'bewegte Bildfläche · Strich = Schwelle ' + thr + ' %'},
          el('span', {class: 'meter-fill' + (L.area >= thr ? ' hot' : ''), style: {width: pct + '%'}}), el('span', {class: 'meter-thr', style: {left: '25%'}})));
        foot.append(el('span', {class: 'mono small ' + (L.area >= thr ? 'hot-txt' : 'muted')}, L.area >= thr ? 'Bewegung ' + L.area.toFixed(1) + ' %' : 'ruhig · ' + L.area.toFixed(2) + ' %'));
      }
      if (s.recording) foot.append(el('span', {class: 'chip rec-chip'}, '● REC'));
      if (sc.mask) foot.append(el('span', {class: 'chip', title: 'Für diesen Stream sind Bereiche ausgeblendet'}, '▨ Maske'));
    }
  } catch (e) {}
}
function drawBoxes(ov, L) {
  ov.innerHTML = '';
  if (!L) return;
  L.boxes.forEach(b => {
    const d = el('div', {class: 'bx' + (b.y1 < .06 ? ' low' : ''),
      style: {left: (b.x1 * 100) + '%', top: (b.y1 * 100) + '%', width: ((b.x2 - b.x1) * 100) + '%', height: ((b.y2 - b.y1) * 100) + '%',
        borderColor: b.color, color: b.color}});
    if (b.label) d.append(el('span', {style: {background: b.color}}, b.label));
    ov.append(d);
  });
}
$('#liveBig').onclick = () => { S.big = !S.big; $('#liveBig').classList.toggle('on', S.big); renderLive(false); };
$('#liveMask').onclick = () => { S.showMask = !S.showMask; $('#liveMask').classList.toggle('on', S.showMask); renderLive(true); };

/* ------------------------------------------------------------ Ereignisse (Bewegung, Videos) */
async function loadEvents(reset) {
  const box = $('#evg');
  if (reset) { box.innerHTML = ''; S.evBefore = null; }
  const q = new URLSearchParams({limit: 60});
  if ($('#eStream').value) q.set('stream', $('#eStream').value);
  if ($('#eArea').value) q.set('min_area', $('#eArea').value);
  if ($('#eClip').checked) q.set('clip', '1');
  if ($('#eDate').value) { const d0 = new Date($('#eDate').value + 'T00:00:00').getTime() / 1000; q.set('from', d0); q.set('to', d0 + 86400); }
  if (S.evBefore) q.set('before', S.evBefore);
  let rows;
  try { rows = await api('/api/events?' + q); } catch (e) { return toast(e.message); }
  if (reset && !rows.length) box.append(el('div', {class: 'empty'}, el('b', null, 'Keine Ereignisse'), 'Bewegungen erscheinen hier mit Bild – und Video, wenn beim Stream „Aufnahme bei Bewegung“ eingestellt ist.'));
  rows.forEach(r => box.append(eventCard(r)));
  if (rows.length) S.evBefore = rows[rows.length - 1].ts;
  $('#eMore').hidden = rows.length < 60;
  api('/api/stats').then(s => { $('#eCount').textContent = s.events + ' Ereignisse · ' + s.clips + ' Videos · ' + fmtBytes(s.disk_mb * 1048576); }).catch(() => {});
}
function eventCard(r) {
  const img = r.img ? el('img', {src: r.img, loading: 'lazy'}) : el('div', {class: 'noimg'}, 'kein Bild');
  const inner = el('div', {class: 'ev-in'}, img);
  const fr = el('div', {class: 'ev-img'}, inner);
  if (r.img) img.onload = () => {
    const ar = img.naturalWidth / img.naturalHeight, box = 16 / 9;
    if (ar >= box) { inner.style.width = '100%'; inner.style.height = (box / ar * 100) + '%'; }
    else { inner.style.height = '100%'; inner.style.width = (ar / box * 100) + '%'; }
  };
  if (r.box && r.box[0] != null) inner.append(el('div', {class: 'ev-box motion', style: {left: r.box[0] * 100 + '%', top: r.box[1] * 100 + '%',
    width: (r.box[2] - r.box[0]) * 100 + '%', height: (r.box[3] - r.box[1]) * 100 + '%'}}));
  if (r.clip || r.recording) fr.append(el('span', {class: 'ev-play' + (r.recording ? ' rec' : '')}, r.recording ? '● Aufnahme läuft' : '▶ ' + Math.round(r.clip_dur || 0) + ' s'));
  return el('div', {class: 'ev-card', onclick: () => openEvent(r)}, fr,
    el('div', {class: 'ev-meta'}, el('b', null, r.label || 'Bewegung'),
      el('span', {class: 'muted'}, r.stream_name), el('span', {class: 'muted mono small'}, fmtTime(r.ts, true) + (r.area ? ' · ' + r.area.toFixed(1) + ' %' : ''))));
}
function openEvent(r) {
  const media = r.clip ? el('video', {src: r.clip, controls: true, autoplay: true, playsinline: true, poster: r.img || '', class: 'ev-video'})
    : r.img ? el('img', {src: r.img, class: 'ev-video'}) : el('div', {class: 'muted'}, 'kein Bild');
  const dur = r.ts_end && r.ts_end > r.ts ? Math.round(r.ts_end - r.ts) + ' s' : '–';
  openModal(el('div', null, el('h2', null, (r.label || 'Bewegung') + ' · ' + r.stream_name), media,
    r.clip ? el('p', {class: 'muted small'}, 'Spielt das Video nicht ab (H.265-Kameras in manchen Browsern), „Video herunterladen“ nutzen.') : null,
    el('div', {class: 'kv'}, el('span', null, 'Zeit'), el('span', null, fmtTime(r.ts, 'full')),
      el('span', null, 'Dauer der Bewegung'), el('span', null, dur),
      el('span', null, 'bewegte Fläche'), el('span', null, 'bis ' + (r.area || 0).toFixed(1) + ' %'),
      el('span', null, 'Video'), el('span', null, r.clip ? Math.round(r.clip_dur || 0) + ' s · ' + fmtBytes(r.clip_size) : r.recording ? 'Aufnahme läuft noch …' : 'keins')),
    el('div', {class: 'actions'},
      r.clip ? el('a', {class: 'btn', href: r.clip + '?dl=1'}, 'Video herunterladen') : null,
      r.img ? el('a', {class: 'btn btn-ghost', href: r.img, target: '_blank'}, 'Bild öffnen') : null,
      el('button', {class: 'btn btn-danger', onclick: async () => {
        if (!confirm('Ereignis samt Bild und Video löschen?')) return;
        await api('/api/events/delete', {body: {ids: [r.id]}}); closeModal(); loadEvents(true);
      }}, 'Löschen'))));
}
function streamOptions(sel, allText) {
  const v = sel.value;
  sel.innerHTML = ''; sel.append(el('option', {value: ''}, allText));
  ((S.cfg && S.cfg.streams) || []).forEach(x => sel.append(el('option', {value: x.id}, x.name)));
  sel.value = v;
}
function initEvents() {
  streamOptions($('#eStream'), 'Alle Streams');
  ['#eStream', '#eArea', '#eClip', '#eDate'].forEach(k => $(k).onchange = () => loadEvents(true));
  $('#eMore').onclick = () => loadEvents(false);
  $('#eDel').onclick = async () => {
    if (!confirm('Alle Ereignisse samt Bildern und Videos löschen?')) return;
    const r = await api('/api/events/delete', {body: {ids: 'alle'}}); toast(r.deleted + ' Ereignisse gelöscht'); loadEvents(true);
  };
}

/* ------------------------------------------------------------ Alarme */
function streamName(id) { const s = S.cfg && S.cfg.streams.find(x => x.id === id); return s ? s.name : id; }
function ruleText(r) {
  let t = 'Wenn ' + (r.stream ? 'in „' + streamName(r.stream) + '“' : 'in einem beliebigen Stream') + ' ';
  t += r.min_count > 1 ? 'mindestens ' + r.min_count + '× in ' + r.window_min + ' min Bewegung erkannt wird' : 'Bewegung erkannt wird';
  if (r.min_area > 0) t += ' (ab ' + r.min_area + ' % der Bildfläche)';
  if (r.min_streams > 1) t += ', in mindestens ' + r.min_streams + ' verschiedenen Streams';
  if (r.time_from && r.time_to && r.time_from !== r.time_to) t += ', nur ' + r.time_from + '–' + r.time_to + ' Uhr';
  return t + '. Pause danach: ' + r.cooldown_min + ' min.';
}
async function loadAlarms() {
  const [evs, rules] = await Promise.all([api('/api/alarm_events?limit=200'), api('/api/alarms')]);
  const box = $('#evs'); box.innerHTML = '';
  const show = $('#evAll').checked ? evs : evs.filter(e => !e.ack);
  if (!show.length) box.append(el('div', {class: 'muted small', style: {padding: '6px 2px'}}, $('#evAll').checked ? 'Noch keine Alarme.' : 'Keine offenen Alarme.'));
  show.forEach(e => box.append(el('div', {class: 'ev' + (e.ack ? ' ack' : '')},
    el('div', {class: 'th', style: {backgroundImage: e.img ? 'url(' + e.img + ')' : 'none'}, onclick: () => e.img && window.open(e.img, '_blank')}),
    el('div', {class: 'tx'}, el('b', null, e.text), el('span', null, fmtTime(e.ts, 'full') + ' · Regel „' + e.alarm_name + '“')),
    e.ack ? null : el('button', {class: 'btn-mini', onclick: async () => { await api('/api/alarm_events/ack', {body: {ids: [e.id]}}); loadAlarms(); pollState(); }}, 'Quittieren'))));
  const rb = $('#rules'); rb.innerHTML = '';
  if (!rules.length) rb.append(el('div', {class: 'empty', style: {gridColumn: '1/-1'}}, el('b', null, 'Noch keine Alarmregel'),
    'Beispiele: „Bewegung in der Einfahrt zwischen 22:00 und 06:00“ oder „3× Bewegung in 10 Minuten in mindestens 2 Streams“.'));
  rules.forEach(r => {
    const tg = el('input', {type: 'checkbox', checked: !!r.enabled});
    tg.onchange = async () => { await api('/api/alarms', {body: Object.assign({}, r, {enabled: tg.checked})}); loadAlarms(); };
    rb.append(el('div', {class: 'rule' + (r.enabled ? '' : ' off')},
      el('h3', null, tg, r.name), el('p', null, ruleText(r)),
      el('p', null, 'Meldung: ' + ['Oberfläche', r.sound ? 'Ton' : null, r.mqtt ? 'MQTT' : null, r.webhook ? 'Webhook' : null].filter(Boolean).join(', ')),
      el('div', {class: 'row'},
        el('button', {class: 'btn-mini', onclick: () => editRule(r)}, 'Bearbeiten'),
        el('button', {class: 'btn-mini', onclick: async () => { await api('/api/alarms/' + r.id + '/test', {body: {}}); toast('Testalarm ausgelöst'); }}, 'Testen'),
        el('button', {class: 'btn-mini del', onclick: async () => { if (!confirm('Regel „' + r.name + '“ löschen?')) return; await api('/api/alarms/' + r.id, {method: 'DELETE'}); loadAlarms(); }}, 'Löschen'))));
  });
}
$('#evAll').onchange = loadAlarms;
$('#evAck').onclick = async () => { await api('/api/alarm_events/ack', {body: {all: true}}); loadAlarms(); pollState(); };
$('#evClear').onclick = async () => { if (!confirm('Gesamten Alarmverlauf löschen?')) return; await api('/api/alarm_events/clear', {body: {}}); loadAlarms(); pollState(); };
$('#ruleNew').onclick = () => editRule(null);
function editRule(r) {
  r = r || {name: 'Bewegung', enabled: 1, stream: '', min_area: 0, min_count: 1, window_min: 10, min_streams: 1, cooldown_min: 5,
    time_from: '', time_to: '', mqtt: 1, webhook: '', sound: 1};
  const f = {};
  f.name = el('input', {type: 'text', value: r.name});
  f.st = el('select'); streamOptions(f.st, 'alle Streams'); f.st.value = r.stream || '';
  f.ma = el('input', {type: 'number', min: 0, max: 100, step: 0.1, value: r.min_area, style: {width: '100px'}});
  f.mc = el('input', {type: 'number', min: 1, value: r.min_count, style: {width: '100px'}});
  f.wm = el('input', {type: 'number', min: 1, value: r.window_min, style: {width: '100px'}});
  f.ms = el('input', {type: 'number', min: 1, value: r.min_streams, style: {width: '100px'}});
  f.cd = el('input', {type: 'number', min: 0, value: r.cooldown_min, style: {width: '100px'}});
  f.tf = el('input', {type: 'time', value: r.time_from || ''}); f.tt = el('input', {type: 'time', value: r.time_to || ''});
  f.snd = el('input', {type: 'checkbox', checked: !!r.sound});
  f.mq = el('input', {type: 'checkbox', checked: !!r.mqtt});
  f.wh = el('input', {type: 'text', value: r.webhook || '', placeholder: 'http://… (optional, JSON per POST)'});
  openModal(el('div', null, el('h2', null, r.id ? 'Alarmregel bearbeiten' : 'Neue Alarmregel'),
    el('div', {class: 'form'},
      el('label', null, 'Name'), f.name,
      el('label', null, 'Stream'), f.st,
      el('label', null, 'Mindestfläche'), el('div', {class: 'row'}, f.ma, ' % der Bildfläche (0 = Schwelle des Streams)'),
      el('label', null, 'Mindestens'), el('div', {class: 'row'}, f.mc, ' Bewegungen'),
      el('label', null, 'innerhalb von'), el('div', {class: 'row'}, f.wm, ' Minuten'),
      el('label', null, 'in mindestens'), el('div', {class: 'row'}, f.ms, ' verschiedenen Streams'),
      el('div', {class: 'hint'}, 'Jede zusammenhängende Bewegung zählt als ein Ereignis (Ende nach einigen Sekunden Ruhe, siehe Stream-Einstellungen).'),
      el('label', null, 'nur zwischen'), el('div', {class: 'row'}, f.tf, ' und ', f.tt, ' Uhr'),
      el('div', {class: 'hint'}, 'Leer = immer. Über Mitternacht möglich, z. B. 22:00 bis 06:00.'),
      el('label', null, 'Pause nach Alarm'), el('div', {class: 'row'}, f.cd, ' Minuten'),
      el('label', null, 'Meldung'), el('div', {style: {display: 'flex', gap: '16px', flexWrap: 'wrap'}},
        el('label', {class: 'chk'}, f.snd, 'Ton im Browser'), el('label', {class: 'chk'}, f.mq, 'MQTT (Einstellungen → MQTT)')),
      el('label', null, 'Webhook'), f.wh),
    el('div', {class: 'actions'}, el('button', {class: 'btn', onclick: async () => {
      try {
        await api('/api/alarms', {body: {id: r.id, name: f.name.value, enabled: r.enabled === undefined ? 1 : r.enabled, stream: f.st.value,
          min_area: +f.ma.value, min_count: +f.mc.value, window_min: +f.wm.value, min_streams: +f.ms.value, cooldown_min: +f.cd.value,
          time_from: f.tf.value, time_to: f.tt.value, sound: f.snd.checked, mqtt: f.mq.checked, webhook: f.wh.value}});
        toast('Regel gespeichert'); closeModal(); loadAlarms();
      } catch (e) { toast(e.message); }
    }}, 'Speichern'), el('button', {class: 'btn btn-ghost', onclick: closeModal}, 'Abbrechen'))), true);
}

/* ------------------------------------------------------------ Einstellungen */
function numIn(v, attrs) { return el('input', Object.assign({type: 'number', value: v, class: 'num'}, attrs || {})); }
async function saveSection(section, values, msg) {
  try { await api('/api/config', {body: {section, values}}); S.cfg = await api('/api/config'); toast(msg || 'Gespeichert'); }
  catch (e) { toast(e.message); }
}
function streamEditor(list) {
  const wrap = el('div');
  const draw = () => {
    wrap.innerHTML = '';
    if (!list.length) wrap.append(el('div', {class: 'muted small', style: {marginBottom: '10px'}}, 'Noch kein Stream eingetragen.'));
    list.forEach((s, i) => {
      const nm = el('input', {type: 'text', value: s.name || '', placeholder: 'Name (z. B. Einfahrt)'}); nm.oninput = () => s.name = nm.value;
      const url = el('input', {type: 'text', value: s.url || '', placeholder: 'rtsp://192.168.200.50:554/stream2'}); url.oninput = () => s.url = url.value;
      const usr = el('input', {type: 'text', value: s.user || '', placeholder: 'Benutzer (falls nötig)', autocomplete: 'off', class: 'cred'}); usr.oninput = () => s.user = usr.value;
      const pwd = el('input', {type: 'password', value: s.password || '', placeholder: 'Kennwort', autocomplete: 'new-password', class: 'cred'});
      pwd.oninput = () => s.password = pwd.value;
      pwd.onfocus = () => { if (pwd.value === '********') { pwd.value = ''; s.password = ''; pwd.dataset.cleared = '1'; } };
      pwd.onblur = () => { if (pwd.dataset.cleared && !pwd.value) { pwd.value = '********'; s.password = '********'; } delete pwd.dataset.cleared; };
      const eye = el('button', {class: 'btn-mini', title: 'Kennwort anzeigen/verbergen (ein gespeichertes Kennwort wird nicht angezeigt)', type: 'button'}, '👁');
      eye.onclick = () => { pwd.type = pwd.type === 'password' ? 'text' : 'password'; };
      /* Zugangsdaten direkt in der URL (rtsp://benutzer:kennwort@…) in die Felder übernehmen */
      url.onchange = () => {
        const m = url.value.trim().match(/^([a-z][a-z0-9+.-]*:\/\/)(.*)@(\[?[a-z0-9.\-:\]]+(?:[\/?#].*)?)$/i);
        if (!m || /[\/?#]/.test(m[2].split(':')[0])) return;
        const i = m[2].indexOf(':'), dec = x => { try { return decodeURIComponent(x); } catch (e) { return x; } };
        const u = dec(i < 0 ? m[2] : m[2].slice(0, i)), p = i < 0 ? '' : dec(m[2].slice(i + 1));
        if (p === '***') return;
        s.user = usr.value = u; s.password = pwd.value = p; s.url = url.value = m[1] + m[3];
        toast('Benutzer und Kennwort aus der URL übernommen');
      };
      const en = el('input', {type: 'checkbox', checked: s.enabled !== false}); en.onchange = () => s.enabled = en.checked;
      const an = el('select', {title: 'Was in diesem Stream ausgewertet wird'}, el('option', {value: 'motion'}, 'Bewegungserkennung'),
        el('option', {value: 'off'}, 'nur Live-Bild (keine Auswertung)'));
      an.value = s.analysis || 'motion';
      const mp = numIn(s.motion_pct != null ? s.motion_pct : 0.5, {min: 0.05, max: 50, step: 0.05}); mp.oninput = () => s.motion_pct = +mp.value;
      const ml = numIn(s.motion_level != null ? s.motion_level : 18, {min: 4, max: 80, step: 1}); ml.oninput = () => s.motion_level = +ml.value;
      const mf = numIn(s.motion_frames || 2, {min: 1, max: 20, step: 1}); mf.oninput = () => s.motion_frames = +mf.value;
      const mq = numIn(s.motion_quiet_s != null ? s.motion_quiet_s : 8, {min: 1, max: 300, step: 1}); mq.oninput = () => s.motion_quiet_s = +mq.value;
      const mc = numIn(s.motion_cooldown_s != null ? s.motion_cooldown_s : 10, {min: 0, max: 3600, step: 1}); mc.oninput = () => s.motion_cooldown_s = +mc.value;
      const maskBtn = el('button', {class: 'btn-mini' + (s.mask ? ' on' : ''), title: 'Bereiche festlegen, in denen Bewegung ignoriert wird'},
        s.mask ? '▨ Bereiche ausgeblendet – bearbeiten' : '▨ Bereiche ausblenden');
      maskBtn.onclick = () => openMaskEditor(s, draw);
      const mrow = el('div', {class: 'r small'},
        el('span', {class: 'pair', title: 'Ab diesem Anteil bewegter Bildfläche gilt es als Bewegung (Rauschen, Regen und Blätter bleiben darunter)'},
          el('span', {class: 'muted'}, 'Bewegung ab'), mp, el('span', {class: 'muted'}, '%')),
        el('span', {class: 'pair', title: 'Helligkeitsunterschied (0–255), ab dem ein Bildpunkt als bewegt gilt – höher = unempfindlicher'},
          el('span', {class: 'muted'}, 'Empfindlichkeit'), ml),
        el('span', {class: 'pair', title: 'So viele Bilder hintereinander mit Bewegung, bis ein Ereignis entsteht'},
          el('span', {class: 'muted'}, 'nach'), mf, el('span', {class: 'muted'}, 'Bildern')),
        el('span', {class: 'pair', title: 'Ereignis endet nach so vielen Sekunden ohne Bewegung'},
          el('span', {class: 'muted'}, 'Ende nach'), mq, el('span', {class: 'muted'}, 's Ruhe')),
        el('span', {class: 'pair', title: 'Mindestabstand zwischen zwei Ereignissen'},
          el('span', {class: 'muted'}, 'Pause'), mc, el('span', {class: 'muted'}, 's')),
        maskBtn);
      const rec = el('select', {title: 'Videoschnipsel aufnehmen'}, el('option', {value: 'off'}, 'Aufnahme: aus'),
        el('option', {value: 'motion'}, 'Aufnahme bei Bewegung'));
      rec.value = s.record || 'off';
      const rs = numIn(s.record_s || 15, {min: 3, max: 600, step: 1}); rs.oninput = () => s.record_s = +rs.value;
      if (s.record_pre_s == null) s.record_pre_s = 5;
      const rp = numIn(s.record_pre_s, {min: 0, max: 60, step: 1}); rp.oninput = () => s.record_pre_s = +rp.value;
      const rx = el('input', {type: 'checkbox', checked: s.record_extend !== false}); rx.onchange = () => { s.record_extend = rx.checked; upd(); };
      const rm = numIn(s.record_max_s || 60, {min: 5, max: 1800, step: 5}); rm.oninput = () => s.record_max_s = +rm.value;
      const rrow = el('div', {class: 'r small rec-row'}, rec,
        el('span', {class: 'pair', title: 'So viele Sekunden VOR dem Ereignis werden mitgespeichert (0 = kein Vorlauf). Dafür läuft dauerhaft ein kleiner Puffer im Arbeitsspeicher.'},
          el('span', {class: 'muted'}, 'Vorlauf'), rp, el('span', {class: 'muted'}, 's')),
        el('span', {class: 'pair'}, el('span', {class: 'muted'}, 'Länge'), rs, el('span', {class: 'muted'}, 's')),
        el('label', {class: 'chk', title: 'Aufnahme läuft weiter, solange sich noch etwas bewegt'}, rx, 'verlängern, solange Bewegung'),
        el('span', {class: 'pair rmax'}, el('span', {class: 'muted'}, 'max.'), rm, el('span', {class: 'muted'}, 's')));
      const upd = () => {
        mrow.hidden = s.analysis === 'off';
        rrow.hidden = s.analysis === 'off';
        rrow.querySelectorAll('.pair, label').forEach(e => e.hidden = (s.record || 'off') === 'off');
        rrow.querySelector('.rmax').hidden = (s.record || 'off') === 'off' || !rx.checked;
      };
      an.onchange = () => { s.analysis = an.value; upd(); };
      rec.onchange = () => { s.record = rec.value; upd(); };
      upd();
      const kf = el('input', {type: 'checkbox', checked: !!s.keyframes_only}); kf.onchange = () => s.keyframes_only = kf.checked;
      const hw = el('input', {type: 'checkbox', checked: !!s.hwaccel}); hw.onchange = () => s.hwaccel = hw.checked;
      const fps = numIn(s.fps || 3, {min: .2, max: 15, step: .2}); fps.oninput = () => s.fps = +fps.value;
      const w = numIn(s.width || 640, {min: 160, max: 1920, step: 16}); w.oninput = () => s.width = +w.value;
      const tr = el('select', {title: 'RTSP-Transport'}, el('option', {value: 'auto'}, 'RTSP: automatisch'), el('option', {value: 'tcp'}, 'RTSP über TCP'), el('option', {value: 'udp'}, 'RTSP über UDP (wie VLC)'));
      tr.value = s.transport || 'auto'; tr.onchange = () => s.transport = tr.value;
      const res = el('div', {class: 'stest', hidden: true});
      const tb = el('button', {class: 'btn-mini', title: 'Verbindung, RTSP-Antworten und Empfang über TCP und UDP direkt vom Gerät aus prüfen'}, 'Testen');
      tb.onclick = async () => {
        tb.disabled = true; tb.textContent = 'Teste … (bis 1 Min.)'; res.hidden = false; res.innerHTML = '';
        res.append(el('div', {class: 'muted small'}, 'Prüfe ' + (s.url || '') + (s.user ? ' als „' + s.user + '“' : '') + ' …'));
        try {
          const r = await api('/api/streams/test', {body: {id: s.id, url: s.url, user: s.user, password: s.password}});
          res.innerHTML = '';
          r.steps.forEach(x => res.append(el('div', {class: 'st ' + (x.ok === true ? 'ok' : x.ok === false ? 'bad' : 'info')},
            el('span', {class: 'ic'}, x.ok === true ? '✓' : x.ok === false ? '✕' : 'i'), el('b', null, x.name), el('span', {class: 'd'}, x.detail))));
          if (r.recommend && r.recommend !== (s.transport || 'auto')) {
            res.append(el('div', {class: 'st info'}, el('span', {class: 'ic'}, '→'), el('b', null, 'Empfehlung'),
              el('span', {class: 'd'}, 'RTSP über ' + r.recommend.toUpperCase() + ' ',
                el('button', {class: 'btn-mini', onclick: () => { s.transport = r.recommend; tr.value = r.recommend; toast('Übernommen – „Streams speichern“ nicht vergessen'); }}, 'übernehmen'))));
          } else if (!r.recommend) {
            res.append(el('div', {class: 'st bad'}, el('span', {class: 'ic'}, '!'), el('b', null, 'Ergebnis'), el('span', {class: 'd'}, 'Kein Videoempfang möglich – siehe rot markierten Schritt.')));
          }
          if (r.sdp) res.append(el('details', null, el('summary', {class: 'muted small'}, 'SDP der Kamera'), el('pre', {class: 'mono small'}, r.sdp)));
        } catch (e) { res.innerHTML = ''; res.append(el('div', {class: 'st bad'}, e.message)); }
        tb.disabled = false; tb.textContent = 'Testen';
      };
      const st = (S.state.streams.find(x => x.id === s.id) || {});
      wrap.append(el('div', {class: 'stream-ed'},
        el('div', {class: 'r'}, el('span', {class: 'status-dot ' + (st.online ? 'online' : s.id ? '' : 'idle'), id: 'sdot-' + (s.id || 'n' + i)}), nm,
          el('button', {class: 'btn-mini del', onclick: () => { if (confirm('Stream „' + (s.name || '') + '“ entfernen?')) { list.splice(i, 1); draw(); } }}, 'Entfernen')),
        el('div', {class: 'r'}, url, tb),
        el('div', {class: 'r small'}, el('span', {class: 'muted'}, 'Anmeldung'), usr, pwd, eye,
          el('span', {class: 'muted', title: 'Sonderzeichen wie @ : / # % im Kennwort sind erlaubt – Sentinel kodiert sie beim Verbinden automatisch.'}, 'Sonderzeichen erlaubt')),
        el('div', {class: 'r small'}, el('label', {class: 'chk'}, en, 'aktiv'), an),
        mrow, rrow,
        el('div', {class: 'r small'},
          el('span', {class: 'pair'}, el('span', {class: 'muted'}, 'Bilder/s'), fps),
          el('span', {class: 'pair', title: 'Breite des Live-Bildes und der Ereignisbilder (die Bewegungserkennung rechnet immer mit 256×144)'}, el('span', {class: 'muted'}, 'Breite'), w), tr,
          el('label', {class: 'chk', title: 'Nur Schlüsselbilder dekodieren – spart viel Rechenleistung, Live-Bild ruckelt, Bewegung wird seltener geprüft'}, kf, 'nur Keyframes'),
          el('label', {class: 'chk', title: 'ffmpeg -hwaccel auto (z. B. VAAPI bei Intel). Liefert es keine Bilder, wird automatisch ohne dekodiert.'}, hw, 'Hardware-Dekoder versuchen')),
        (st.decoder || st.transport) ? el('div', {class: 'muted small'}, 'Aktiv: ' + [st.decoder, st.codec, st.transport ? 'RTSP ' + st.transport : '',
          st.prebuf ? (st.prebuf.ok ? 'Vorlauf-Puffer ' + st.prebuf.seconds + ' s / ' + st.prebuf.mb + ' MB' : 'Vorlauf-Puffer startet …') : ''].filter(Boolean).join(' · ') + (st.online ? ' · ' + st.fps + ' Bilder/s' : '')) : null,
        res,
        st.error && !st.online ? el('div', {class: 'mono small err-line'}, st.error) : null));
    });
  };
  draw();
  return {wrap, draw};
}
async function loadSettings() {
  S.cfg = await api('/api/config');
  const C = S.cfg, box = $('#settings'); box.innerHTML = '';
  /* Streams */
  const streams = JSON.parse(JSON.stringify(C.streams));
  const se = streamEditor(streams);
  box.append(el('div', {class: 'panel', style: {gridColumn: '1/-1'}}, el('h3', null, 'Streams (Kameras)'), se.wrap,
    el('div', {class: 'actions'},
      el('button', {class: 'btn btn-ghost', onclick: () => { streams.push({name: 'Kamera ' + (streams.length + 1), url: '', user: '', password: '', enabled: true, analysis: 'motion', motion_pct: 0.5, motion_level: 18, fps: 3, width: 640, transport: 'auto', record: 'off', record_pre_s: 5}); se.draw(); }}, '+ Stream hinzufügen'),
      el('button', {class: 'btn', onclick: async () => {
        try { await api('/api/streams', {body: {streams}}); toast('Streams gespeichert – verbinde …'); S.cfg = await api('/api/config'); setTimeout(loadSettings, 1500); }
        catch (e) { toast(e.message); }
      }}, 'Streams speichern')),
    el('p', {class: 'muted small', style: {marginBottom: 0}}, 'Alles läuft über ffmpeg auf der CPU – am besten den Substream der Kamera eintragen (z. B. 640×360, H.264). ',
      '2–5 Bilder/s reichen für die Bewegungserkennung. Aufnahmen werden ohne Umrechnen gespeichert (H.264/H.265) und kosten kaum Rechenleistung. ',
      'RTSP „automatisch“ verbindet über TCP und wechselt bei Problemen auf UDP (wie VLC). „Testen“ zeigt, woran eine Kamera scheitert.')));
  /* Bewegungserkennung (allgemein) */
  const M = C.motion;
  const iv = numIn(M.interval_s, {min: .1, max: 5, step: .1}), lr = numIn(M.learn_rate, {min: .005, max: .5, step: .005});
  const dn = el('input', {type: 'checkbox', checked: M.denoise !== false}), sc = el('input', {type: 'checkbox', checked: M.show_cells !== false});
  box.append(el('div', {class: 'panel'}, el('h3', null, 'Bewegungserkennung'),
    el('p', {class: 'muted small', style: {marginTop: 0}}, 'Jedes Bild wird verkleinert (256×144, Graustufen) mit einem selbst lernenden Hintergrundbild verglichen. ',
      'Helligkeitswechsel des ganzen Bildes (Wolken, IR-Umschaltung) werden herausgerechnet. Schwelle, Empfindlichkeit und ausgeblendete Bereiche gibt es je Stream.'),
    el('div', {class: 'form'},
      el('label', null, 'Analyse-Abstand'), el('div', {class: 'row'}, iv, ' s je Stream (mindestens)'),
      el('label', null, 'Hintergrund lernt'), el('div', {class: 'row'}, lr, ' je Bild (0,08 = Standard; höher = Lichtwechsel schneller vergessen)'),
      el('label', null, 'Rauschfilter'), el('label', {class: 'chk'}, dn, 'einzelne bewegte Bildpunkte ignorieren (Rauschen, Regen)'),
      el('label', null, 'Live-Rahmen'), el('label', {class: 'chk'}, sc, 'bewegte Bereiche einzeln umrahmen (sonst ein Rahmen um alles)'),
      el('label', null, 'Rechenzeit'), el('span', {class: 'mono', id: 'motMs'}, '…')),
    el('div', {class: 'actions'}, el('button', {class: 'btn', onclick: () => saveSection('motion', {interval_s: +iv.value, learn_rate: +lr.value, denoise: dn.checked, show_cells: sc.checked})}, 'Speichern'))));
  /* MQTT */
  const Q = C.mqtt;
  const me = el('input', {type: 'checkbox', checked: Q.enabled}), mhst = el('input', {type: 'text', value: Q.host}), mp = numIn(Q.port, {min: 1, max: 65535});
  const mu = el('input', {type: 'text', value: Q.user, autocomplete: 'off'}), mpw = el('input', {type: 'password', value: Q.password, autocomplete: 'new-password'});
  const mpre = el('input', {type: 'text', value: Q.prefix});
  const mst = el('input', {type: 'checkbox', checked: Q.publish_streams !== false}), msp = el('input', {type: 'checkbox', checked: Q.publish_storage !== false});
  const msi = numIn(Q.storage_interval_s || 5, {min: 1, max: 3600, step: 1});
  box.append(el('div', {class: 'panel'}, el('h3', null, 'MQTT'),
    el('div', {class: 'form'},
      el('label', null, 'MQTT'), el('label', {class: 'chk'}, me, 'an MQTT-Broker senden (Bewegung, Videos, Alarme, Zustand)'),
      el('label', null, 'Broker'), el('div', {class: 'row'}, mhst, mp),
      el('div', {class: 'hint'}, 'Läuft Mosquitto auf demselben Gerät: 127.0.0.1 : 1883'),
      el('label', null, 'Benutzer'), mu, el('label', null, 'Passwort'), mpw,
      el('label', null, 'Topic-Präfix'), mpre, el('div', {class: 'hint mono'}, '<präfix>/motion · clip · alarm'),
      el('label', null, 'Stream-Zustand'), el('label', {class: 'chk'}, mst, 'je Stream eigene Topics (Bewegung, Aufnahme, erreichbar …)'),
      el('div', {class: 'hint mono'}, '<präfix>/stream/<Name>/erreichbar · bewegung · bewegung_flaeche · aufnahme · … · json'),
      el('label', null, 'Speicherfüllstand'), el('div', {class: 'row'}, el('label', {class: 'chk'}, msp, 'senden alle'), msi, el('span', {class: 'muted'}, 's')),
      el('div', {class: 'hint mono'}, '<präfix>/speicher/<Ort>/frei_gb · belegt_prozent · … · json')),
    el('div', {class: 'actions'},
      el('button', {class: 'btn', onclick: () => saveSection('mqtt', {enabled: me.checked, host: mhst.value, port: +mp.value, user: mu.value, password: mpw.value,
        prefix: mpre.value, publish_streams: mst.checked, publish_storage: msp.checked, storage_interval_s: +msi.value})}, 'Speichern'),
      el('button', {class: 'btn btn-ghost', onclick: async () => { const r = await api('/api/mqtt/test', {body: {}}); toast(r.ok ? 'Testnachricht gesendet' : 'Fehler: ' + r.error); }}, 'Test senden'))));
  /* Speicher + Oberflaeche */
  const T = C.storage, U = C.ui;
  const md = numIn(T.max_days, {min: 0}), mm = numIn(T.max_mb, {min: 0, step: 100});
  const snd = el('input', {type: 'checkbox', checked: U.sound});
  const usage = el('span', {class: 'mono'}, '…');
  api('/api/stats').then(s => usage.textContent = fmtBytes(s.disk_mb * 1048576) + ' · ' + s.events + ' Ereignisse · ' + s.clips + ' Videos').catch(() => {});
  box.append(el('div', {class: 'panel'}, el('h3', null, 'Aufbewahrung & Oberfläche'),
    el('div', {class: 'form'},
      el('label', null, 'Belegt'), usage,
      el('label', null, 'Behalten'), el('div', {class: 'row'}, md, ' Tage Bilder und Videos (0 = unbegrenzt)'),
      el('label', null, 'Höchstens'), el('div', {class: 'row'}, mm, ' MB (älteste zuerst löschen)'),
      el('label', null, 'Alarmton'), el('label', {class: 'chk'}, snd, 'Ton in der Oberfläche abspielen')),
    el('div', {class: 'actions'},
      el('button', {class: 'btn', onclick: async () => { await saveSection('storage', {max_days: +md.value, max_mb: +mm.value}, ' '); await saveSection('ui', {sound: snd.checked}); }}, 'Speichern'),
      el('button', {class: 'btn btn-ghost', onclick: async () => { await api('/api/cleanup', {body: {}}); toast('Aufräumen gestartet'); }}, 'Jetzt aufräumen'),
      el('button', {class: 'btn btn-danger', onclick: openPurge}, 'Alles löschen …'))));
  box.append(storagePanel(C.storage || {}));
  box.append(sysmonPanel());
  /* System */
  const port = numIn(S.state.port, {min: 1, max: 65535});
  const lg = el('pre', {class: 'log', id: 'logv'}, '…');
  box.append(el('div', {class: 'panel'}, el('h3', null, 'System'),
    el('div', {class: 'form'},
      el('label', null, 'Version'), el('span', {class: 'mono'}, 'Sentinel MK2 v' + S.state.version),
      el('label', null, 'Gerät'), el('span', {class: 'mono'}, S.state.platform),
      el('label', null, 'Prozessor'), el('span', {class: 'mono'}, S.state.cpu),
      el('label', null, 'Video'), el('span', {class: 'mono'}, S.state.decoder),
      el('label', null, 'Rechnen'), el('span', {class: 'mono'}, 'numpy ' + S.state.numpy + (S.state.opencv ? ' · OpenCV' : '') + ' · keine KI, keine GPU nötig'),
      el('label', null, 'Web-Port'), S.state.port_locked ? el('span', {class: 'mono'}, S.state.port + ' (per Startparameter festgelegt)') :
        el('div', {class: 'row'}, port, el('button', {class: 'btn-mini', onclick: async () => {
          await saveSection('server', {port: +port.value}, 'Port gespeichert – Neustart …');
          await api('/api/restart', {body: {}});
          setTimeout(() => location.href = location.protocol + '//' + location.hostname + ':' + port.value + '/', 4000);
        }}, 'Übernehmen + Neustart'))),
    el('div', {class: 'actions'},
      el('button', {class: 'btn-mini', onclick: async () => { if (!confirm('Sentinel neu starten?')) return; await api('/api/restart', {body: {}}); toast('Neustart …'); }}, 'Sentinel neu starten')),
    el('h4', null, 'Gerät'),
    el('div', {class: 'actions power'},
      el('button', {class: 'btn btn-ghost', onclick: () => powerAction('reboot')}, '⟳ Gerät neu starten'),
      el('button', {class: 'btn btn-danger', onclick: () => powerAction('shutdown')}, '⏻ Herunterfahren')),
    el('div', {class: 'hint'}, 'Laufende Aufnahmen werden vorher sauber abgeschlossen. Braucht Root-Rechte (Dienst von install.sh läuft als root).'),
    el('h4', null, 'Protokoll'), lg));
  box.append(updatePanel());
  updateSettingsStatus();
}
function openPurge() {
  const al = el('input', {type: 'checkbox'}), conf = el('input', {type: 'text', placeholder: 'LÖSCHEN', autocomplete: 'off'});
  const go = el('button', {class: 'btn btn-danger', disabled: true}, 'Endgültig löschen');
  conf.oninput = () => go.disabled = conf.value.trim() !== 'LÖSCHEN';
  go.onclick = async () => {
    try { const r = await api('/api/purge', {body: {alarms: al.checked}}); toast(r.deleted + ' Ereignisse gelöscht'); closeModal(); }
    catch (e) { toast(e.message); }
  };
  openModal(el('div', null, el('h2', null, 'Alle Ereignisse, Bilder und Videos löschen'),
    el('p', {class: 'warn-box'}, '⚠ Alle gespeicherten Ereignisse samt Bildern und Videos werden gelöscht. Einstellungen und Alarmregeln bleiben erhalten.'),
    el('div', {class: 'form'}, el('label', null, ''), el('label', {class: 'chk'}, al, 'auch den Alarmverlauf löschen'),
      el('label', null, 'Bestätigen'), conf, el('div', {class: 'hint'}, 'Zum Bestätigen LÖSCHEN eintippen.')),
    el('div', {class: 'actions'}, go)), true);
}

/* ------------------------------------------------------------ System-Monitor (MQTT) */
function sysmonPanel() {
  const info = el('div', {class: 'kv'}, el('span', {class: 'muted'}, 'Zustand wird geprüft …'));
  const logBox = el('pre', {class: 'mono small sm-log', hidden: true});
  const openBtn = el('a', {class: 'btn', target: '_blank', rel: 'noopener', hidden: true}, 'Öffnen ↗');
  const instBtn = el('button', {class: 'btn btn-ghost'}, 'Von GitHub installieren');
  const rstBtn = el('button', {class: 'btn btn-ghost', hidden: true}, 'Neu starten');
  const mqBtn = el('button', {class: 'btn btn-ghost', hidden: true, title: 'Broker, Port, Benutzer und Passwort aus Einstellungen → MQTT übernehmen'}, 'MQTT von Sentinel übernehmen');
  let timer = null;
  const refresh = async () => {
    let st;
    try { st = await api('/api/sysmon'); } catch (e) { info.innerHTML = ''; info.append(el('span', {class: 'err-line'}, e.message)); return; }
    const url = location.protocol + '//' + location.hostname + ':' + st.port + '/';
    info.innerHTML = '';
    const row = (k, v) => info.append(el('span', null, k), el('span', null, v));
    const newer = st.remote && st.version && st.remote !== st.version;
    if (!st.installed) {
      row('Zustand', 'nicht installiert');
      row('Auf GitHub', st.remote ? 'v' + st.remote : 'wird abgefragt …');
    } else {
      row('Zustand', el('span', {class: st.web ? 'ok-txt' : 'err-line'}, st.web ? '● läuft' : st.running ? '● Dienst läuft, Webseite antwortet nicht' : '● gestoppt (' + st.service + ')'));
      row('Version', (st.version ? 'v' + st.version : '?') + (st.py36 ? ' · mit Python-3.6-Anpassung' : ''));
      row('Auf GitHub', newer ? el('span', {class: 'ok-txt'}, 'v' + st.remote + ' verfügbar') : st.remote ? 'v' + st.remote + ' (aktuell)' : 'wird abgefragt …');
      row('Webseite', el('a', {href: url, target: '_blank', rel: 'noopener', class: 'mono'}, url));
      row('MQTT', st.mqtt_host ? (st.mqtt_state || (st.mqtt_connected ? 'verbunden' : 'nicht verbunden')) + ' · ' + st.mqtt_host +
        (st.mqtt_error && !st.mqtt_connected ? ' · ' + st.mqtt_error : '') : 'noch kein Broker eingetragen');
      if (st.base_topic) row('Topic', el('span', {class: 'mono'}, st.base_topic + '/…'));
    }
    openBtn.href = url;
    openBtn.hidden = !st.installed;
    openBtn.classList.toggle('disabled', !st.web);
    instBtn.textContent = st.installed ? 'Von GitHub aktualisieren' : 'Von GitHub installieren';
    rstBtn.hidden = mqBtn.hidden = !st.installed;
    const j = st.job;
    if (j) {
      logBox.hidden = false;
      logBox.textContent = j.log || '…';
      logBox.scrollTop = logBox.scrollHeight;
    }
    const busy = j && !j.finished;
    instBtn.disabled = !!busy;
    if (busy) instBtn.textContent = 'Installiert …';
    clearTimeout(timer);
    if ((busy || (st.remote == null)) && document.body.contains(info)) timer = setTimeout(refresh, busy ? 1500 : 4000);
  };
  instBtn.onclick = async () => {
    if (!confirm('System-Monitor direkt von GitHub (Scorch1262/System-Monitor-MQTT-MK1) laden und installieren bzw. aktualisieren?\n\nDie Einstellungen des System-Monitors bleiben erhalten.')) return;
    try { await api('/api/sysmon/install', {body: {}}); refresh(); } catch (e) { toast(e.message); }
  };
  rstBtn.onclick = async () => { try { await api('/api/sysmon/restart', {body: {}}); toast('System-Monitor neu gestartet'); setTimeout(refresh, 2500); } catch (e) { toast(e.message); } };
  mqBtn.onclick = async () => {
    if (!confirm('MQTT-Broker und Zugangsdaten von Sentinel in den System-Monitor übernehmen? Der System-Monitor startet dafür neu.')) return;
    try { await api('/api/sysmon/mqtt', {body: {}}); toast('Übernommen'); setTimeout(refresh, 3000); } catch (e) { toast(e.message); }
  };
  refresh();
  return el('div', {class: 'panel'}, el('h3', null, 'System-Monitor (MQTT)'),
    el('p', {class: 'muted small', style: {marginTop: 0}}, 'Eigenes Programm, das CPU, RAM, Temperaturen und weitere Systemwerte dieses Geräts per MQTT sendet – mit eigener Webseite. Wird direkt von GitHub geladen. ',
      el('a', {href: 'https://github.com/Scorch1262/System-Monitor-MQTT-MK1', target: '_blank', rel: 'noopener'}, 'GitHub')),
    info, logBox,
    el('div', {class: 'actions'}, openBtn, instBtn, rstBtn, mqBtn));
}

async function powerAction(act) {
  const sd = act === 'shutdown';
  if (!confirm(sd ? 'Gerät wirklich herunterfahren?\n\nDanach ist Sentinel erst wieder erreichbar, wenn das Gerät neu eingeschaltet wird.'
                  : 'Gerät neu starten?\n\nSentinel ist danach ca. 1–2 Minuten nicht erreichbar.')) return;
  try { await api('/api/system/power', {body: {action: act}}); } catch (e) { return toast(e.message); }
  openModal(el('div', {class: 'power-msg'}, el('h2', null, sd ? 'Gerät fährt herunter …' : 'Gerät startet neu …'),
    el('p', null, sd ? 'Sentinel wird beendet. Warte ca. 30 s, bevor du den Strom trennst.'
                     : 'Diese Seite lädt automatisch neu, sobald Sentinel wieder läuft.'),
    el('div', {class: 'prog'}, el('div', {class: 'prog-fill indet'}))), true);
  if (!sd) {
    let down = false;
    const t = setInterval(async () => {
      try { await fetch('/api/state', {cache: 'no-store'}).then(r => { if (!r.ok) throw 0; }); if (down) { clearInterval(t); location.reload(); } }
      catch (e) { down = true; }
    }, 3000);
  }
}
/* ------------------------------------------------------------ Speicherort */
function fmtBytes(n) {
  if (n == null) return '?';
  const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return (i < 2 ? Math.round(n) : n.toFixed(1)) + ' ' + u[i];
}
function storagePanel(st) {
  const t = Object.assign({type: 'local'}, st.target || {});
  const typ = el('select', null, el('option', {value: 'local'}, 'Datenordner (interner Speicher)'),
    el('option', {value: 'disk'}, 'USB-Festplatte / USB-Stick'), el('option', {value: 'nas'}, 'Netzwerkspeicher (NAS / Freigabe)'),
    el('option', {value: 'path'}, 'Eigener Ordner (bereits eingebunden)'));
  typ.value = t.type;
  const info = el('div', {class: 'stor-info'}, '…');
  const disk = el('select', null, el('option', {value: ''}, 'Laufwerke werden gesucht …'));
  const rescan = el('button', {class: 'btn-mini'}, 'Neu suchen');
  const path = el('input', {type: 'text', value: t.path || '', placeholder: '/media/usb/aufnahmen'});
  const proto = el('select', null, el('option', {value: 'smb'}, 'SMB (Windows, Fritzbox, Synology …)'), el('option', {value: 'nfs'}, 'NFS'));
  proto.value = t.proto || 'smb';
  const srv = el('input', {type: 'text', value: t.server || '', placeholder: '192.168.178.10 oder nas.local'});
  const share = el('input', {type: 'text', value: t.share || '', placeholder: 'z. B. kameras (NFS: /volume1/kameras)'});
  const sub = el('input', {type: 'text', value: t.subdir || '', placeholder: 'Sentinel-MK2'});
  const usr = el('input', {type: 'text', value: t.user || '', placeholder: 'leer = Gast', autocomplete: 'off'});
  const pw = el('input', {type: 'password', value: t.password || '', autocomplete: 'new-password'});
  const ver = el('select', null, el('option', {value: ''}, 'automatisch'), el('option', {value: '3.0'}, '3.0'), el('option', {value: '2.1'}, '2.1'),
    el('option', {value: '2.0'}, '2.0'), el('option', {value: '1.0'}, '1.0 (alte Fritzbox/NAS)'));
  ver.value = t.smb_version || '';
  const mig = el('input', {type: 'checkbox'});
  const lp = el('input', {type: 'checkbox', checked: !!st.loop});
  const lr = numIn(st.loop_reserve_gb != null ? st.loop_reserve_gb : 2, {min: 0.5, max: 500, step: 0.5, class: 'num'});
  const out = el('div', {class: 'stest', hidden: true});
  const rows = {
    disk: [el('label', null, 'Laufwerk'), el('div', {class: 'row'}, disk, rescan),
      el('div', {class: 'hint'}, 'Sentinel bindet das Laufwerk selbst ein (auch nach einem Neustart). ext4 ist am zuverlässigsten; exFAT/NTFS gehen ebenfalls.')],
    path: [el('label', null, 'Ordner'), path,
      el('div', {class: 'hint'}, 'Ordner muss existieren und dauerhaft eingebunden sein. Sentinel legt darin „Sentinel-MK2“ an.')],
    nas: [el('label', null, 'Protokoll'), proto, el('label', null, 'Server'), srv, el('label', null, 'Freigabe'), share,
      el('label', {class: 'smb'}, 'Benutzer'), usr, el('label', {class: 'smb'}, 'Passwort'), pw, el('label', {class: 'smb'}, 'SMB-Version'), ver,
      el('label', null, 'Unterordner'), sub,
      el('div', {class: 'hint'}, 'Fritzbox: Server = fritz.box, Freigabe = Name des USB-Speichers (z. B. FRITZ.NAS bzw. der Laufwerksname), Benutzer mit NAS-Recht.')]
  };
  const form = el('div', {class: 'form'}, el('label', null, 'Speicherort'), typ);
  Object.values(rows).forEach(r => r.forEach(e => form.append(e)));
  const migLbl = el('label', null, '');
  form.append(migLbl, el('label', {class: 'chk'}, mig, 'vorhandene Bilder und Videos dorthin verschieben'));
  const lrow = el('div', {class: 'row'}, el('span', {class: 'muted'}, 'freihalten:'), lr, el('span', {class: 'muted'}, 'GB'));
  form.append(el('label', null, 'Loop-Betrieb'), el('label', {class: 'chk'}, lp, 'Speicher füllen, dann älteste Bilder und Videos überschreiben'),
    el('label', null, ''), lrow,
    el('div', {class: 'hint'}, 'Wie ein Ringspeicher: Sentinel nutzt den Speicherort bis auf die Reserve (mind. 5 % bzw. der Wert oben) und löscht dann laufend das Älteste. ',
      'Die Grenze „Höchstens … MB“ gilt dann nicht; „Behalten … Tage“ weiterhin.'));
  lp.onchange = () => lrow.hidden = !lp.checked; lrow.hidden = !lp.checked;
  const show = () => {
    Object.entries(rows).forEach(([k, r]) => r.forEach(e => e.hidden = k !== typ.value));
    const smb = typ.value === 'nas' && proto.value === 'smb';
    rows.nas.forEach((e, i) => { if (i >= 6 && i <= 11) e.hidden = typ.value !== 'nas' || !smb; });
    mig.parentElement.hidden = migLbl.hidden = typ.value === (st.target || {type: 'local'}).type && typ.value === 'local';
  };
  typ.onchange = () => { show(); if (typ.value === 'disk') scan(); };
  proto.onchange = show;
  const scan = async () => {
    disk.innerHTML = ''; disk.append(el('option', {value: ''}, 'suche …'));
    try {
      const ds = await api('/api/storage/disks');
      disk.innerHTML = '';
      if (!ds.length) disk.append(el('option', {value: ''}, 'kein externes Laufwerk gefunden – anstecken und „Neu suchen“'));
      ds.forEach(d => disk.append(el('option', {value: d.uuid, 'data-fs': d.fstype},
        [d.label || d.model || d.dev, fmtBytes(d.size), d.fstype, d.tran ? d.tran.toUpperCase() : '', d.mount ? 'eingebunden: ' + d.mount : ''].filter(Boolean).join(' · '))));
      if (t.uuid) disk.value = t.uuid;
    } catch (e) { disk.innerHTML = ''; disk.append(el('option', {value: ''}, e.message)); }
  };
  rescan.onclick = scan;
  const target = () => {
    const v = {type: typ.value};
    if (typ.value === 'disk') { v.uuid = disk.value; const o = disk.selectedOptions[0]; v.fstype = o ? o.dataset.fs || '' : ''; }
    if (typ.value === 'path') v.path = path.value.trim();
    if (typ.value === 'nas') Object.assign(v, {proto: proto.value, server: srv.value.trim(), share: share.value.trim(), subdir: sub.value.trim(),
      user: usr.value.trim(), password: pw.value, smb_version: ver.value});
    return v;
  };
  const showRes = (ok, msg) => { out.hidden = false; out.innerHTML = '';
    out.append(el('div', {class: 'st ' + (ok ? 'ok' : 'bad')}, el('span', {class: 'ic'}, ok ? '✓' : '✕'), el('b', null, ok ? 'OK' : 'Fehler'), el('span', {class: 'd'}, msg))); };
  const refresh = async () => {
    try {
      const i = await api('/api/storage');
      info.innerHTML = '';
      info.append(...[el('span', {class: 'mono'}, i.root), ' ',
        el('span', {class: 'badge ' + (i.state === 'ersatz' ? 'warn' : 'ok')}, i.state === 'ok' ? 'aktiv' : i.state === 'ersatz' ? 'Ziel nicht erreichbar – speichert im Datenordner' : 'Datenordner'),
        el('span', {class: 'muted'}, ' · ' + fmtBytes(i.free) + ' frei von ' + fmtBytes(i.total)),
        i.loop ? el('span', {class: 'badge ok'}, 'Loop') : null,
        i.error ? el('div', {class: 'mono small err-line'}, i.error) : null].filter(Boolean));
      renderJobs(i);
    } catch (e) { info.textContent = e.message; }
  };
  const jobs = el('div', {class: 'jobs'});
  const renderJobs = i => {
    jobs.innerHTML = '';
    const m = i.migrating, lm = i.last_migration, f = i.formatting;
    if (m) {
      const pct = m.bytes_total ? 100 * m.bytes_done / m.bytes_total : (m.files_total ? 100 * m.files_done / m.files_total : 0);
      const el_s = (Date.now() / 1000 - m.started);
      const rate = el_s > 2 ? m.bytes_done / el_s : 0;
      const eta = rate > 0 ? (m.bytes_total - m.bytes_done) / rate : null;
      jobs.append(el('div', {class: 'job'},
        el('div', {class: 'job-head'}, el('b', null, m.phase === 'zählt' ? 'Umzug: Dateien werden gezählt …' : 'Umzug läuft'),
          el('span', {class: 'grow'}), el('button', {class: 'btn-mini del', onclick: async () => { await api('/api/storage/migrate/cancel', {body: {}}); toast('Umzug wird abgebrochen …'); }}, 'Abbrechen')),
        el('div', {class: 'prog'}, el('div', {class: 'prog-fill' + (m.phase === 'zählt' ? ' indet' : ''), style: {width: (m.phase === 'zählt' ? 100 : pct) + '%'}}),
          el('span', {class: 'prog-txt mono'}, m.phase === 'zählt' ? '' : pct.toFixed(1) + ' %')),
        el('div', {class: 'muted small mono'}, m.files_done + ' / ' + m.files_total + ' Dateien · ' + fmtBytes(m.bytes_done) + ' / ' + fmtBytes(m.bytes_total) +
          (rate ? ' · ' + fmtBytes(rate) + '/s' : '') + (eta != null ? ' · noch ca. ' + fmtDur(eta) : '') + (m.errors ? ' · ' + m.errors + ' Fehler' : '')),
        m.current ? el('div', {class: 'muted small mono ell'}, m.current) : null));
    } else if (lm && Date.now() / 1000 - (lm.finished || 0) < 600) {
      jobs.append(el('div', {class: 'job ' + (lm.phase === 'fertig' && !lm.errors ? 'done' : 'warn')},
        el('b', null, 'Umzug ' + lm.phase), el('span', {class: 'muted small mono'}, ' ' + lm.files_done + ' von ' + lm.files_total + ' Dateien · ' + fmtBytes(lm.bytes_done) + (lm.errors ? ' · ' + lm.errors + ' Fehler' : ''))));
    }
    if (f && (!f.finished || Date.now() / 1000 - f.finished < 900)) {
      jobs.append(el('div', {class: 'job' + (f.error ? ' warn' : f.finished ? ' done' : '')},
        el('div', {class: 'job-head'}, el('b', null, 'Formatieren ' + f.dev + (f.model ? ' (' + f.model + ')' : '') + ' → ' + f.fs)),
        el('div', {class: 'prog'}, el('div', {class: 'prog-fill', style: {width: f.pct + '%'}}), el('span', {class: 'prog-txt mono'}, f.pct + ' %')),
        el('div', {class: 'small ' + (f.error ? 'err-line' : 'muted')}, f.error ? 'Fehler: ' + f.error : f.step)));
    }
    S.storBusy = !!(m || (f && !f.finished));
  };
  const pendBtn = el('button', {class: 'btn btn-ghost', hidden: true, onclick: async () => {
    const r = await api('/api/storage/migrate', {body: {}}); if (!r.ok) toast(r.msg); refresh(); }}, '');
  api('/api/storage/pending').then(p => { if (p.files) { pendBtn.hidden = false;
    pendBtn.textContent = 'Ältere Dateien hierher holen (' + p.files + (p.files === 1 ? ' Datei, ' : ' Dateien, ') + fmtBytes(p.bytes) + ')'; } }).catch(() => {});
  const fmtBtn = el('button', {class: 'btn btn-danger', onclick: () => openFormat(refresh)}, 'Laufwerk formatieren …');
  const timer = setInterval(() => { if (!document.body.contains(jobs)) return clearInterval(timer); if (S.storBusy) refresh(); }, 1000);
  show(); refresh(); if (t.type === 'disk') scan();
  return el('div', {class: 'panel'}, el('h3', null, 'Speicherort für Bilder und Videos'),
    el('div', {class: 'space-bars', id: 'spaceBars'}, el('div', {class: 'muted small'}, 'Speicherplatz wird gemessen …')),
    el('div', {class: 'form', style: {marginBottom: '10px'}}, el('label', null, 'Aktuell'), info), jobs, form, out,
    el('div', {class: 'actions'},
      el('button', {class: 'btn btn-ghost', onclick: async e => {
        const b = e.target; b.disabled = true; b.textContent = 'Teste …';
        try { const r = await api('/api/storage/test', {body: {target: target()}}); showRes(r.ok, r.msg); } catch (x) { showRes(false, x.message); }
        b.disabled = false; b.textContent = 'Testen';
      }}, 'Testen'),
      el('button', {class: 'btn', onclick: async e => {
        const b = e.target; b.disabled = true;
        try {
          const r = await api('/api/config', {body: {section: 'storage', values: {target: target(), loop: lp.checked, loop_reserve_gb: +lr.value}, migrate: mig.checked}});
          showRes(r.ok, r.ok ? 'Übernommen: ' + r.msg + (mig.checked ? ' – Dateien werden verschoben (Fortschritt oben)' : '') : r.msg);
          refresh();
        } catch (x) { showRes(false, x.message); }
        b.disabled = false;
      }}, 'Übernehmen'), pendBtn, el('span', {class: 'grow'}),
      el('button', {class: 'btn btn-ghost', title: 'Wie Abziehen und wieder Anstecken: alle USB-Geräte werden neu erkannt (kurz unterbrochen)', onclick: async e => {
        const b = e.target; b.disabled = true; b.textContent = 'USB wird neu erkannt …';
        try { const r = await api('/api/storage/usb_rescan', {body: {}}); toast(r.storage.state === 'ok' ? 'Laufwerk eingebunden' : 'USB neu erkannt – ' + (r.storage.error || 'Laufwerk nicht gefunden')); refresh(); }
        catch (x) { toast(x.message); }
        b.disabled = false; b.textContent = 'USB neu erkennen'; }}, 'USB neu erkennen'),
      el('button', {class: 'btn btn-ghost', title: 'Bilder und Videos, die auf den Speicherorten liegen, aber nicht unter Ereignisse stehen, wieder aufnehmen', onclick: async e => {
        const b = e.target; b.disabled = true; b.textContent = 'Lese ein …';
        try { const r = await api('/api/storage/rescan', {body: {}}); toast(r.added ? r.added + ' Einträge wiederhergestellt' : 'Alles vollständig – nichts fehlte'); }
        catch (x) { toast(x.message); }
        b.disabled = false; b.textContent = 'Bestand neu einlesen'; }}, 'Bestand neu einlesen'),
      fmtBtn));
}
function fmtDur(s) {
  s = Math.max(0, Math.round(s));
  if (s < 60) return s + ' s';
  if (s < 3600) return Math.floor(s / 60) + ' min ' + (s % 60) + ' s';
  return Math.floor(s / 3600) + ' h ' + Math.floor((s % 3600) / 60) + ' min';
}
async function openFormat(onStart) {
  const list = el('div', {class: 'fmt-list'}, el('div', {class: 'muted'}, 'Laufwerke werden gesucht …'));
  const fs = el('select', null, el('option', {value: 'ext4'}, 'ext4 (empfohlen)'),
    el('option', {value: 'exfat'}, 'exFAT (auch Windows/Mac)'));
  const use = el('input', {type: 'checkbox', checked: true});
  const conf = el('input', {type: 'text', placeholder: 'FORMATIEREN', autocomplete: 'off'});
  let sel = null;
  const go = el('button', {class: 'btn btn-danger', disabled: true}, 'Jetzt formatieren');
  const upd = () => { go.disabled = !(sel && conf.value.trim() === 'FORMATIEREN'); };
  conf.oninput = upd;
  openModal(el('div', null, el('h2', null, 'Laufwerk formatieren'),
    el('p', {class: 'warn-box'}, '⚠ ALLE Daten auf dem gewählten Laufwerk werden unwiderruflich gelöscht. Systemspeicher (SD-Karte/eMMC) wird nicht angeboten.'),
    el('h4', null, 'Laufwerk'), list,
    el('div', {class: 'form'}, el('label', null, 'Format'), fs,
      el('div', {class: 'hint'}, 'ext4 übersteht Stromausfälle am besten; exFAT kann man zusätzlich direkt am PC lesen.'),
      el('label', null, ''), el('label', {class: 'chk'}, use, 'danach als Speicherort für Bilder und Videos verwenden'),
      el('label', null, 'Bestätigen'), conf, el('div', {class: 'hint'}, 'Zum Bestätigen FORMATIEREN eintippen.')),
    el('div', {class: 'actions'}, go)));
  let devs = [];
  try { devs = await api('/api/storage/devices'); } catch (e) { list.innerHTML = ''; list.append(el('div', {class: 'err-line'}, e.message)); return; }
  list.innerHTML = '';
  if (!devs.length) list.append(el('div', {class: 'muted'}, 'Kein externes Laufwerk gefunden – USB-Festplatte anschließen und Fenster neu öffnen.'));
  devs.forEach(d => {
    const r = el('input', {type: 'radio', name: 'fmtdev'});
    r.onchange = () => { sel = d.dev; upd(); };
    list.append(el('label', {class: 'fmt-dev'}, r, el('div', null,
      el('b', null, (d.model || 'Laufwerk') + ' · ' + fmtBytes(d.size)), el('span', {class: 'muted small mono'}, ' ' + d.dev + (d.tran ? ' · ' + d.tran.toUpperCase() : '')),
      el('div', {class: 'muted small'}, d.parts.length ? 'Enthält: ' + d.parts.map(p => (p.label || p.dev.replace('/dev/', '')) + ' (' + (p.fstype || '?') + ', ' + fmtBytes(p.size) + (p.mount ? ', eingebunden' : '') + ')').join(', ') : 'keine Partitionen'))));
  });
  go.onclick = async () => {
    const d = devs.find(x => x.dev === sel);
    if (!confirm('Letzte Warnung: ' + (d.model || d.dev) + ' (' + fmtBytes(d.size) + ') wird komplett gelöscht und als ' + fs.value + ' formatiert. Fortfahren?')) return;
    try {
      await api('/api/storage/format', {body: {dev: sel, fs: fs.value, use: use.checked, confirm: 'FORMATIEREN'}});
      closeModal(); toast('Formatierung gestartet – Fortschritt im Speicherort-Bereich'); S.storBusy = true; onStart && onStart();
    } catch (e) { toast(e.message); }
  };
}
/* Updates von GitHub */
function updatePanel() {
  const U = S.cfg.update || {};
  const auto = el('input', {type: 'checkbox', checked: U.auto_check !== false});
  auto.onchange = () => saveSection('update', {auto_check: auto.checked});
  const repo = el('input', {type: 'text', value: U.repo || 'Scorch1262/Sentinel-MK2'});
  const br = el('input', {type: 'text', value: U.branch || 'main', style: {width: '120px'}});
  const p = el('div', {class: 'panel', id: 'updPanel'}, el('h3', null, 'Updates (GitHub)'),
    el('div', {class: 'form'},
      el('label', null, 'Installiert'), el('span', {class: 'mono', id: 'updCur'}),
      el('label', null, 'Auf GitHub'), el('span', {class: 'mono', id: 'updRem'}),
      el('label', null, 'Stand'), el('span', {class: 'mono small', id: 'updInfo'}),
      el('label', null, 'Automatisch'), el('label', {class: 'chk'}, auto, 'alle 6 Stunden nach Updates suchen'),
      el('label', null, 'Repo / Zweig'), el('div', {class: 'row'}, repo, br,
        el('button', {class: 'btn-mini', onclick: () => saveSection('update', {repo: repo.value.trim(), branch: br.value.trim() || 'main'})}, 'Speichern'))),
    el('pre', {class: 'log', id: 'updChanges', hidden: true, style: {marginTop: '14px', maxHeight: '220px'}}),
    el('div', {class: 'actions'},
      el('button', {class: 'btn btn-ghost', id: 'updCheck', onclick: async () => {
        $('#updCheck').disabled = true; $('#updInfo').textContent = 'prüfe …';
        try { const r = await api('/api/update/check', {body: {}}); S.state.update = r; renderUpdate(); toast(r.error ? r.error : r.available ? 'Update v' + r.remote + ' verfügbar' : 'Sentinel ist aktuell'); }
        catch (e) { toast(e.message); }
        $('#updCheck').disabled = false;
      }}, 'Nach Updates suchen'),
      el('button', {class: 'btn', id: 'updGo', onclick: async () => {
        const u = S.state.update || {};
        const force = !u.available;
        if (!confirm(force ? 'Keine neuere Version gefunden. Version v' + (u.remote || '?') + ' trotzdem neu von GitHub installieren?' :
          'Update von v' + u.version + ' auf v' + u.remote + ' installieren?\n\nEinstellungen, Datenbank und Bilder bleiben erhalten. Sentinel startet danach neu.')) return;
        try { await api('/api/update/install', {body: {force}}); S.updating = u.version; toast('Update wird installiert …', '', 8000); }
        catch (e) { toast(e.message); }
      }}, 'Update installieren')),
    el('p', {class: 'muted small', style: {marginBottom: 0}}, 'Holt die neueste Version aus dem GitHub-Repo, sichert die laufende Version (data/backup/) und startet neu. ',
      'Startet die neue Version nicht, wird die Sicherung automatisch wiederhergestellt.'));
  return p;
}
function renderUpdate() {
  const u = S.state && S.state.update; if (!u || !$('#updCur')) return;
  $('#updCur').textContent = 'v' + u.version;
  $('#updRem').textContent = u.remote ? 'v' + u.remote + (u.available ? '  – neuer!' : '  – aktuell') : '–';
  $('#updRem').style.color = u.available ? 'var(--accent)' : '';
  $('#updInfo').textContent = u.busy ? '⟳ ' + u.step : u.error ? u.error : (u.checked ? 'geprüft ' + fmtTime(u.checked, true) : 'noch nicht geprüft') +
    (u.last_result ? ' · ' + u.last_result : '');
  $('#updInfo').style.color = u.error ? 'var(--danger)' : '';
  const ch = $('#updChanges'); ch.hidden = !(u.available && u.changes); ch.textContent = u.changes || '';
  const b = $('#updGo'); b.disabled = !!u.busy; b.textContent = u.busy ? 'Update läuft …' : u.available ? 'Update auf v' + u.remote + ' installieren' : 'Neu installieren';
  b.className = u.available ? 'btn' : 'btn btn-ghost';
}
async function renderSpaceBars() {
  const box = $('#spaceBars'); if (!box) return;
  let r; try { r = await api('/api/storage/locations'); } catch (e) { return; }
  box.innerHTML = '';
  if (!r.locations.length) { box.append(el('div', {class: 'muted small'}, 'Keine Speicherorte gefunden')); return; }
  const kindName = {data: 'intern', disk: 'Festplatte', usb: 'USB', nas: 'Netzwerk', path: 'Ordner'};
  r.locations.forEach(l => {
    const pct = l.pct != null ? l.pct : 0;
    const cls = !l.reachable ? 'off' : pct >= 90 ? 'crit' : pct >= 75 ? 'warn' : 'ok';
    box.append(el('div', {class: 'sbar ' + cls + (l.active ? ' active' : ''), title: l.path},
      el('div', {class: 'sbar-head'},
        el('b', null, l.name), el('span', {class: 'muted small'}, kindName[l.kind] || l.kind),
        l.active ? el('span', {class: 'badge ok'}, 'Bilder & Videos') : null,
        el('span', {class: 'grow'}),
        el('span', {class: 'mono small'}, l.reachable ? fmtBytes(l.free) + ' frei von ' + fmtBytes(l.total) : 'nicht erreichbar')),
      el('div', {class: 'sbar-track'}, el('div', {class: 'sbar-fill', style: {width: Math.min(100, pct) + '%'}}),
        el('span', {class: 'sbar-pct mono'}, l.reachable ? pct.toFixed(1) + ' % belegt' : ''))));
  });
}

async function updateSettingsStatus() {
  renderUpdate();
  renderSpaceBars();
  const st = S.state; if (!st) return;
  const mm = $('#motMs');
  if (mm) mm.textContent = st.motion_ms != null ? st.motion_ms + ' ms je Bild · ' + st.streams.filter(s => s.analysis !== 'off').length + ' Streams mit Bewegungserkennung' : 'noch keine Bilder ausgewertet';
  st.streams.forEach(s => { const d = $('#sdot-' + s.id); if (d) d.className = 'status-dot ' + (s.online ? 'online' : ''); });
  const lg = $('#logv');
  if (lg) { try { const l = await api('/api/log'); const atBottom = lg.scrollTop + lg.clientHeight >= lg.scrollHeight - 20;
    lg.textContent = l.join('\n') || '–'; if (atBottom) lg.scrollTop = lg.scrollHeight; } catch (e) {} }
}

/* ------------------------------------------------------------ Start */
(async function init() {
  try {
    S.meta = await api('/api/meta');
    S.cfg = await api('/api/config');
    await pollState();
  } catch (e) { toast('Keine Verbindung: ' + e.message, '', 6000); }
  let t = 'live';
  try { t = localStorage.getItem('sentinel2_tab') || 'live'; } catch (e) {}
  if (location.hash.length > 1) t = location.hash.slice(1);
  showTab(['live', 'events', 'alarms', 'settings'].includes(t) ? t : 'live');
  setInterval(pollState, 2000);
  setInterval(pollLive, 700);
})();
