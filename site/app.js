/* Osservatorio — interfaccia. Legge i JSON prodotti dal motore in data/. */
{
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const store = {
  get(k, d) { try { const v = localStorage.getItem('oss.' + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem('oss.' + k, JSON.stringify(v)); } catch {} }
};
const NF = {};
const nf = d => NF[d] ??= new Intl.NumberFormat('it-IT', {minimumFractionDigits: d, maximumFractionDigits: d});
const fmt = (v, d = 2) => v == null || isNaN(v) ? '—' : nf(d).format(v);
const sgn = (v, d = 2) => { if (v == null || isNaN(v)) return '—'; const r = +v.toFixed(d); return (r > 0 ? '+' : r < 0 ? '−' : '') + nf(d).format(Math.abs(r)); };
const ROME = 'Europe/Rome';
const romeDay = d => new Intl.DateTimeFormat('en-CA', {timeZone: ROME}).format(d);
const TODAY = () => romeDay(new Date());
const hm = d => new Intl.DateTimeFormat('it-IT', {timeZone: ROME, hour: '2-digit', minute: '2-digit'}).format(d);
const dShort = iso => new Date(iso + 'T12:00:00Z').toLocaleDateString('it-IT', {day: 'numeric', month: 'short'});
const dLong = iso => new Date(iso + 'T12:00:00Z').toLocaleDateString('it-IT', {weekday: 'long', day: 'numeric', month: 'long'});

let Q = [], QB = {}, NEWS = null, CAL = null, BRIEF = null, STATUS = null, loadedAt = 0;
const HIST = {};
const GROUPS = ['Azionario', 'Tassi e credito', 'Valute', 'Cripto', 'Materie prime', 'ETF obbligazionari', 'Futures e stile', 'Volatilità'];
const TICK = ['ftsemib', 'sx5e', 'dax', 'spx', 'ndx', 'spread', 'btp10', 'bund10', 'ust10', 'eurusd', 'brent', 'gold', 'btc', 'vix'];
const DEF_FAV = ['ftsemib', 'sx5e', 'spx', 'spread', 'btp10', 'eurusd', 'brent', 'vix'];

/* ---------- dati ---------- */
async function getJSON(p) {
  const r = await fetch('data/' + p + '?t=' + Math.floor(Date.now() / 60000), {cache: 'no-store'});
  if (!r.ok) throw new Error(p + ' ' + r.status);
  return r.json();
}
async function hist(id) {
  if (HIST[id] && Date.now() - HIST[id].t < 5 * 60000) return HIST[id].d;
  try { const h = await getJSON('hist/' + id + '.json'); HIST[id] = {t: Date.now(), d: h.d || []}; }
  catch { HIST[id] = {t: Date.now(), d: []}; }
  return HIST[id].d;
}
async function loadAll() {
  const [q, n, c, b, s] = await Promise.allSettled(['quotes.json', 'news.json', 'calendar.json', 'briefing.json', 'status.json'].map(getJSON));
  if (q.status === 'fulfilled') { Q = q.value.instruments || []; QB = Object.fromEntries(Q.map(x => [x.id, x])); Q.generatedAt = q.value.generatedAt; }
  if (n.status === 'fulfilled') NEWS = n.value;
  if (c.status === 'fulfilled') CAL = c.value;
  if (b.status === 'fulfilled') BRIEF = window.__brief = b.value;
  if (s.status === 'fulfilled') STATUS = s.value;
  loadedAt = Date.now();
  stamp(); ticker(); route();
}

/* ---------- formattazione strumenti ---------- */
const val = (q, v = q.last) => q.unit === 'pct' ? fmt(v, q.dec) + '%' : q.unit === 'bp' ? fmt(v, q.dec) + ' pb' : fmt(v, q.dec);
const chgTxt = q => q.unit === 'pct' ? sgn(q.chg, 1) + ' pb' : q.unit === 'bp' ? sgn(q.chg, 1) + ' pb' : sgn(q.chgPct, 2) + '%';
const chgNum = q => q.unit === 'pt' ? q.chgPct : q.chg;
const cls = v => v == null ? 'flat' : v > 0.0001 ? 'up' : v < -0.0001 ? 'down' : 'flat';
function when(q) {
  if (!q.asOf) return '';
  if (q.policy) return 'in vigore dal ' + dShort(q.asOf);
  if (q.intraday && q.time) return 'oggi ' + hm(new Date(q.time));
  const t = TODAY();
  if (q.asOf === t) return q.time ? 'oggi ' + hm(new Date(q.time)) : 'oggi';
  return 'chiusura ' + dShort(q.asOf);
}
const ok = q => q && q.last != null;

/* ---------- testata ---------- */
function stamp() {
  const el = $('#stamp');
  const dl = new Date().toLocaleDateString('it-IT', {timeZone: ROME, weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'});
  $('#dateline').textContent = dl.charAt(0).toUpperCase() + dl.slice(1);
  if (!Q.generatedAt) { el.textContent = 'Dati non ancora disponibili'; return; }
  const g = new Date(Q.generatedAt), age = (Date.now() - g) / 60000;
  const okN = Q.filter(x => x.status === 'ok').length;
  el.innerHTML = `Dati delle <b>${esc(hm(g))}</b>${g.toDateString() !== new Date().toDateString() ? ' del ' + esc(g.toLocaleDateString('it-IT')) : ''} · ${okN}/${Q.length} strumenti aggiornati` +
    (age > 120 ? ' · <b class="late">motore in ritardo</b>' : '');
}
function ticker() {
  $('#ticker').innerHTML = TICK.map(id => QB[id]).filter(ok).map(q =>
    `<a class="tk" href="#mercati:${esc(q.id)}">${esc(short(q.name))}<b class="num">${esc(val(q))}</b> <span class="${cls(chgNum(q))} num">${esc(chgTxt(q))}</span></a>`).join('');
}
const short = n => n.replace(/ · (future|ETF proxy.*|USD)$/, '').replace(/ 10 anni/, ' 10A');

/* ---------- routing ---------- */
const VIEWS = ['oggi', 'mercati', 'volatilita', 'notizie', 'calendario', 'screener', 'fonti'];
function route() {
  const [v0, arg] = decodeURIComponent(location.hash.slice(1)).split(':');
  const v = VIEWS.includes(v0) ? v0 : 'oggi';
  VIEWS.forEach(x => { $('#v-' + x).hidden = x !== v; });
  $$('.tabs a').forEach(a => a.toggleAttribute('aria-current', a.dataset.v === v));
  ({oggi: vOggi, mercati: () => vMercati(arg), volatilita: () => vVol(arg), notizie: vNews, calendario: vCal, screener: vScr, fonti: vFonti})[v]();
}
addEventListener('hashchange', () => { route(); scrollTo({top: 0}); });

/* ---------- OGGI ---------- */
const KIND = {fatto: 'Fatto', lettura: 'Lettura', titolo: 'Titolo', agenda: 'Agenda'};
let ED = null, EDLIST = null;
async function editions() {
  if (EDLIST) return;
  try { EDLIST = await getJSON('archivio.json'); } catch { EDLIST = []; }
  const sel = $('#brief-ed');
  if (!EDLIST.length) return;
  sel.innerHTML = '<option value="">Edizione corrente</option>' + EDLIST.map(f => `<option value="${esc(f)}">${esc(dLong(f.replace(/^guida-|\.json$/g, '')))}</option>`).join('');
  sel.hidden = false;
  sel.onchange = async () => { ED = sel.value ? await getJSON('archivio/' + sel.value).catch(() => null) : null; vOggi(); };
}
function vOggi() {
  editions();
  const BRIEF = ED || window.__brief;
  if (BRIEF) {
    const g = new Date(BRIEF.generatedAt);
    const dd = dLong(BRIEF.date);
    $('#brief-ed-l').textContent = (ED ? 'Edizione archiviata di ' : BRIEF.date === TODAY() ? 'Edizione di oggi, ' : 'Edizione di ') + dd;
    $('#brief-meta').textContent = `${ED ? 'Generata' : 'Aggiornata'} alle ${hm(g)}. Fatti con data e fonte, ricavati a regole dai dati; le letture sono indicate come tali.`;
    $('#brief-lines').innerHTML = BRIEF.lines.map((l, i) => `<li${i === 0 ? ' class="lead"' : ''}><span class="kind ${esc(l.kind)}">${esc(KIND[l.kind] || l.kind)}</span><div>${esc(l.text)}${
      (l.ids.length || l.links.length) ? `<div class="refs">${l.ids.map(id => QB[id] ? `<a href="#mercati:${esc(id)}">${esc(short(QB[id].name))}</a>` : '').join('')}${l.links.map(u => `<a href="${esc(u)}" target="_blank" rel="noopener">Fonte</a>`).join('')}</div>` : ''}</div></li>`).join('');
    const c = BRIEF.coverage;
    $('#brief-cov').textContent = c ? `Copertura: ${c.available}/${c.total} strumenti.` + (c.missing.length ? ' Non disponibili: ' + c.missing.join(', ') + '.' : '') : '';
  } else $('#brief-lines').innerHTML = '<li class="empty">La guida non è ancora stata generata.</li>';
  strips();
  // agenda
  const t = TODAY();
  const ev = (CAL?.events || []).filter(e => e.date && romeDay(new Date(e.date)) === t && (e.importance ?? -1) >= 0);
  $('#today-agenda').innerHTML = ev.length ? ev.map(e => {
    const d = new Date(e.date);
    return `<div class="ev"><span class="num">${esc(hm(d))}</span><span class="ctry">${esc(e.country)}</span><span>${impDots(e.importance)} ${esc(e.title)}</span><span class="x fine num">${e.actual != null ? 'Eff. ' + esc(cv(e, e.actual)) : e.forecast != null ? 'Cons. ' + esc(cv(e, e.forecast)) : ''}</span></div>`;
  }).join('') : '<p class="empty">Nessun evento di media o alta importanza oggi.</p>';
  // notizie
  const items = (NEWS?.items || []).slice(0, 40);
  const pick = [...items.filter(n => n.official).slice(0, 2), ...items.filter(n => !n.official && n.tags.length)].slice(0, 7);
  $('#today-news').innerHTML = pick.sort((a, b) => nKey(b).localeCompare(nKey(a))).map(newsLi).join('') || '<li class="empty">Nessuna notizia disponibile.</li>';
}
async function strips() {
  const fav = store.get('fav', DEF_FAV).filter(id => QB[id]);
  const box = $('#strips');
  box.innerHTML = fav.map(id => {
    const q = QB[id];
    return `<a class="strip" href="#mercati:${esc(id)}"><span class="nm">${esc(q.name)}<span class="dt">${esc(when(q))}${q.status === 'vecchio' ? ' · non aggiornato' : ''}</span></span><svg class="spark" id="sp-${esc(id)}" viewBox="0 0 88 32" preserveAspectRatio="none" aria-hidden="true"></svg><span class="val num">${ok(q) ? esc(val(q)) : '—'}<small class="${cls(chgNum(q))}">${ok(q) ? esc(chgTxt(q)) : 'n.d.'}</small></span></a>`;
  }).join('');
  for (const id of fav) {
    const d = (await hist(id)).slice(-45);
    const el = document.getElementById('sp-' + id);
    if (!el || d.length < 2) continue;
    const v = d.map(p => p[1]), mn = Math.min(...v), mx = Math.max(...v), r = mx - mn || 1;
    const pts = v.map((y, i) => `${(i / (v.length - 1) * 88).toFixed(1)},${(30 - (y - mn) / r * 28).toFixed(1)}`).join(' ');
    el.innerHTML = `<polyline points="${pts}" fill="none" stroke="${v.at(-1) >= v[0] ? 'var(--up)' : 'var(--down)'}" stroke-width="1.6"/>`;
  }
}
$('#fav-edit').addEventListener('click', () => {
  const p = $('#fav-picker'), fav = new Set(store.get('fav', DEF_FAV));
  if (!p.hidden) { p.hidden = true; $('#fav-edit').textContent = 'Modifica'; return; }
  p.innerHTML = GROUPS.map(g => `<div class="g">${esc(g)}</div>` + Q.filter(q => q.group === g).map(q =>
    `<label><input type="checkbox" value="${esc(q.id)}" ${fav.has(q.id) ? 'checked' : ''}> ${esc(q.name)}</label>`).join('')).join('');
  p.hidden = false; $('#fav-edit').textContent = 'Fatto';
  p.onchange = () => { store.set('fav', $$('#fav-picker input:checked').map(i => i.value)); strips(); };
});

/* ---------- GRAFICO ---------- */
const PER = {'1M': 31, '3M': 92, '6M': 183, '1A': 366, '3A': 1096, '5A': 1827, '10A': 3653, 'MAX': 1e6};
function chartBox(boxSel, pool, defId, key) {
  const box = $(boxSel);
  const st = store.get('chart.' + key, {id: defId, per: '1A', cmp: ''});
  return async function render(id) {
    if (id && QB[id]) st.id = id;
    if (!QB[st.id]) st.id = defId;
    store.set('chart.' + key, st);
    const q = QB[st.id];
    if (!q) { box.innerHTML = '<p class="empty">Dati non disponibili.</p>'; return; }
    const opts = (list, sel, blank) => (blank ? `<option value="">${blank}</option>` : '') + GROUPS.filter(g => list.some(x => x.group === g)).map(g =>
      `<optgroup label="${esc(g)}">${list.filter(x => x.group === g).map(x => `<option value="${esc(x.id)}" ${x.id === sel ? 'selected' : ''}>${esc(x.name)}</option>`).join('')}</optgroup>`).join('');
    box.innerHTML = `
      <div class="ch-top"><select aria-label="Strumento" data-r="sel">${opts(pool(), st.id)}</select>
        <div class="periods" role="group" aria-label="Periodo">${Object.keys(PER).map(p => `<button type="button" class="chip" data-p="${p}" aria-pressed="${p === st.per}">${p}</button>`).join('')}</div></div>
      <div class="readout"><div class="big num">${ok(q) ? esc(val(q)) : '—'}${q.ccy ? `<small>${esc(q.ccy)}</small>` : ''}</div>
        <div class="delta num ${cls(chgNum(q))}">${ok(q) ? esc(chgTxt(q)) : ''}<small>${q.policy ? 'ultima variazione decisa' : q.unit === 'pt' ? 'variazione giornaliera' : 'variazione giornaliera in punti base'}</small></div></div>
      <div class="meta">${q.status === 'vecchio' ? '<span class="badge warn">Non aggiornato</span>' : q.status === 'assente' ? '<span class="badge warn">Non disponibile</span>' : q.intraday ? '<span class="badge">In giornata</span>' : '<span class="badge">Ultima chiusura</span>'}
        ${esc(q.source || '')}${q.asOf ? (q.policy ? ' · in vigore dal ' : ' · dato del ') + esc(dShort(q.asOf)) : ''}${q.time ? ' ' + esc(hm(new Date(q.time))) : ''}</div>
      <div class="plot" data-r="plot"><svg role="img" aria-label="Grafico storico di ${esc(q.name)}"></svg></div>
      <div class="ch-foot" data-r="foot"></div>
      <div class="cmp"><label for="cmp-${key}">Confronta con</label><select id="cmp-${key}" data-r="cmp">${opts(Q.filter(x => x.id !== st.id), st.cmp, 'Nessun confronto')}</select><div class="legend" data-r="leg"></div></div>
      ${q.next ? `<div class="note"><b>Già deciso:</b> ${esc(val(q, q.next.value))} dal ${esc(dShort(q.next.from))}.</div>` : ''}${q.note ? `<div class="note">${esc(q.note)}</div>` : ''}${q.status === 'assente' && q.errors?.length ? `<div class="note">Fonti provate senza successo: ${esc(q.errors.join(' · '))}</div>` : ''}`;
    box.querySelector('[data-r=sel]').onchange = e => { location.hash = (key === 'v' ? 'volatilita:' : 'mercati:') + e.target.value; };
    box.querySelectorAll('[data-p]').forEach(b => b.onclick = () => { st.per = b.dataset.p; render(); });
    box.querySelector('[data-r=cmp]').onchange = e => { st.cmp = e.target.value; render(); };
    const [a, b] = await Promise.all([hist(st.id), st.cmp ? hist(st.cmp) : []]);
    draw(box, q, a, st.cmp ? QB[st.cmp] : null, b, st.per);
  };
}
function draw(box, q, A, q2, B, per) {
  const plot = box.querySelector('[data-r=plot]'), svg = plot.querySelector('svg');
  const from = new Date(Date.now() - PER[per] * 864e5).toISOString().slice(0, 10);
  let a = A.filter(p => p[0] >= from), b = q2 ? B.filter(p => p[0] >= from) : [];
  const foot = box.querySelector('[data-r=foot]'), leg = box.querySelector('[data-r=leg]');
  if (a.length < 2) { svg.innerHTML = ''; foot.textContent = 'Storico non disponibile per questo periodo.'; return; }
  let rebased = false;
  if (q2 && b.length > 1) {
    const same = q.unit === q2.unit && q.unit !== 'pt';
    if (!same) {
      const m = new Map(b);
      const start = a.find(p => m.has(p[0]));
      if (start) {
        const a0 = start[1], b0 = m.get(start[0]);
        a = a.filter(p => p[0] >= start[0]).map(p => [p[0], p[1] / a0 * 100]);
        b = b.filter(p => p[0] >= start[0]).map(p => [p[0], p[1] / b0 * 100]);
        rebased = true;
      }
    }
  }
  const ser = [a, b].filter(s => s.length > 1);
  const all = ser.flat().map(p => p[1]);
  let mn = Math.min(...all), mx = Math.max(...all);
  const pad = (mx - mn) * 0.08 || Math.abs(mx) * 0.01 || 1; mn -= pad; mx += pad;
  const dates = [...new Set(ser.flat().map(p => p[0]))].sort();
  const di = new Map(dates.map((d, i) => [d, i]));
  const vf = v => rebased ? fmt(v, 1) : val(q, v);
  const paint = () => {
    const W = plot.clientWidth || 600, H = plot.clientHeight || 300, L = 8, R = 72, T = 10, Bt = 24;
    const x = i => L + i / Math.max(1, dates.length - 1) * (W - L - R);
    const y = v => T + (1 - (v - mn) / (mx - mn)) * (H - T - Bt);
    const path = s => s.map((p, i) => (i ? 'L' : 'M') + x(di.get(p[0])).toFixed(1) + ',' + y(p[1]).toFixed(1)).join('');
    const ticks = [0, 1, 2, 3].map(k => mn + (mx - mn) * (k + .5) / 4);
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    const lastY = y(a.at(-1)[1]);
    svg.innerHTML = ticks.map(t => `<line x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}" stroke="var(--line)"/><text class="ax" x="${W - R + 6}" y="${y(t) + 4}"${Math.abs(y(t) - lastY) < 16 ? ' opacity="0"' : ''}>${esc(rebased ? fmt(t, 0) : fmt(t, q.unit === 'pt' && t > 100 ? 0 : q.dec))}</text>`).join('') +
      [0, Math.floor((dates.length - 1) / 2), dates.length - 1].map((i, k) => `<text class="ax" x="${x(i)}" y="${H - 6}" text-anchor="${['start', 'middle', 'end'][k]}">${esc(new Date(dates[i] + 'T12:00:00Z').toLocaleDateString('it-IT', {day: '2-digit', month: '2-digit', year: '2-digit'}))}</text>`).join('') +
      (b.length > 1 ? `<path d="${path(b)}" fill="none" stroke="var(--brass)" stroke-width="1.6" stroke-dasharray="5 4"/>` : '') +
      `<path d="${path(a)}L${x(di.get(a.at(-1)[0])).toFixed(1)},${H - Bt}L${x(di.get(a[0][0])).toFixed(1)},${H - Bt}Z" fill="var(--series)" fill-opacity=".07"/>` +
      `<path d="${path(a)}" fill="none" stroke="var(--series)" stroke-width="2" stroke-linejoin="round"/>` +
      (() => { const lx = x(di.get(a.at(-1)[0])), ly = y(a.at(-1)[1]), tx = rebased ? fmt(a.at(-1)[1], 1) : fmt(a.at(-1)[1], q.dec);
        return `<circle cx="${lx}" cy="${ly}" r="3.5" fill="var(--series)"/><rect x="${W - R + 2}" y="${ly - 9}" width="${R - 2}" height="18" rx="2" fill="var(--series)"/><text class="lastv" x="${W - R + 7}" y="${ly + 4}">${esc(tx)}</text>`; })() +
      `<g data-h></g>`;
    const hg = svg.querySelector('[data-h]');
    const tip = plot.querySelector('.tip') || plot.appendChild(Object.assign(document.createElement('div'), {className: 'tip', hidden: true}));
    const ma = new Map(a), mb = new Map(b);
    plot.onpointermove = e => {
      const r = svg.getBoundingClientRect(), px = (e.clientX - r.left) * W / r.width;
      const i = Math.max(0, Math.min(dates.length - 1, Math.round((px - L) / (W - L - R) * (dates.length - 1))));
      const d = dates[i], va = ma.get(d), vb = mb.get(d);
      hg.innerHTML = `<line x1="${x(i)}" x2="${x(i)}" y1="${T}" y2="${H - Bt}" stroke="var(--mute)"/>` + (va != null ? `<circle cx="${x(i)}" cy="${y(va)}" r="4.5" fill="var(--sheet)" stroke="var(--series)" stroke-width="2"/>` : '');
      tip.hidden = false; tip.style.left = Math.max(70, Math.min(r.width - 70, x(i) * r.width / W)) + 'px';
      tip.textContent = `${new Date(d + 'T12:00:00Z').toLocaleDateString('it-IT')} · ${va != null ? vf(va) : '—'}${q2 && vb != null ? ' · ' + short(q2.name) + ' ' + (rebased ? fmt(vb, 1) : val(q2, vb)) : ''}`;
    };
    plot.onpointerleave = () => { hg.innerHTML = ''; tip.hidden = true; };
  };
  paint();
  (plot._ro ||= new ResizeObserver(() => paint())).observe(plot);
  const raw = A.filter(p => p[0] >= from), v0 = raw[0][1], v1 = raw.at(-1)[1], vals = raw.map(p => p[1]);
  const ch = q.unit === 'pt' ? sgn((v1 / v0 - 1) * 100, 2) + '%' : sgn((v1 - v0) * (q.unit === 'pct' ? 100 : 1), 0) + ' pb';
  foot.innerHTML = `<span>Variazione nel periodo: <b class="${cls(v1 - v0)}">${esc(ch)}</b> · min ${esc(val(q, Math.min(...vals)))} · max ${esc(val(q, Math.max(...vals)))} · ${raw.length} osservazioni</span>${q.sourceUrl ? `<a href="${esc(q.sourceUrl)}" target="_blank" rel="noopener">Verifica sulla fonte ↗</a>` : ''}`;
  leg.innerHTML = q2 ? `<span><i style="background:var(--series)"></i>${esc(short(q.name))}</span><span><i style="background:var(--brass)"></i>${esc(short(q2.name))}</span>${rebased ? '<span>base 100 a inizio periodo</span>' : ''}` : '';
}

/* ---------- MERCATI ---------- */
let renderM, renderV;
function vMercati(arg) {
  renderM ||= chartBox('#chart-m', () => Q.filter(q => q.group !== 'Volatilità'), 'ftsemib', 'm');
  renderM(arg);
  let g = store.get('group', 'Azionario');
  if (arg && QB[arg]) g = QB[arg].group;
  $('#groups').innerHTML = GROUPS.map(x => `<button type="button" class="chip" data-g="${esc(x)}" aria-pressed="${x === g}">${esc(x)}</button>`).join('');
  $$('#groups .chip').forEach(b => b.onclick = () => { store.set('group', b.dataset.g); vTable(b.dataset.g, arg); $$('#groups .chip').forEach(c => c.setAttribute('aria-pressed', c === b)); });
  vTable(g, arg);
}
function vTable(g, sel) {
  const rows = Q.filter(q => q.group === g);
  $('#mtable').innerHTML = `<div class="scroll"><table class="tbl mk"><thead><tr><th>Strumento</th><th class="r">Ultimo</th><th class="r">Var.</th><th>Dato</th><th>Fonte</th></tr></thead><tbody>${rows.map(q => `
    <tr class="click ${q.id === sel ? 'sel' : ''}" data-id="${esc(q.id)}" tabindex="0"><td class="nm">${esc(q.name)}</td>
    <td class="r num">${ok(q) ? esc(val(q)) : '—'}</td><td class="r num ${cls(chgNum(q))}">${ok(q) ? esc(chgTxt(q)) : '—'}</td>
    <td class="num">${q.status === 'assente' ? '<span class="dot bad"></span>non disponibile' : `<span class="dot ${q.status === 'vecchio' ? 'old' : ''}"></span>${esc(when(q))}`}</td>
    <td class="src">${esc(q.source || '—')}${q.next ? `<br>${esc(val(q, q.next.value))} dal ${esc(dShort(q.next.from))}` : ''}</td></tr>`).join('')}</tbody></table></div>`;
  $$('#mtable tr.click').forEach(tr => {
    const go = () => { location.hash = (g === 'Volatilità' ? 'volatilita:' : 'mercati:') + tr.dataset.id; };
    tr.onclick = go; tr.onkeydown = e => { if (e.key === 'Enter') go(); };
  });
}

/* ---------- VOLATILITÀ ---------- */
const VREAD = {
  vix: 'Volatilità implicita dell’S&P 500 a 30 giorni. Misura l’incertezza attesa, non annuncia ribassi.',
  vstoxx: 'Il corrispettivo europeo del VIX, sull’Euro Stoxx 50. Termometro del rischio azionario dell’area euro.',
  skew: 'Quanto costa la protezione dagli eventi estremi sull’S&P 500. Valori alti: più domanda di copertura, non probabilità certa di crollo.',
  vvix: 'Volatilità del VIX stesso: quanto è incerta l’incertezza.',
  move: 'Volatilità implicita dei Treasury USA: incertezza sui tassi.'
};
function vVol(arg) {
  renderV ||= chartBox('#chart-v', () => Q.filter(q => q.group === 'Volatilità'), 'vix', 'v');
  renderV(arg);
  $('#vgrid').innerHTML = Q.filter(q => q.group === 'Volatilità').map(q => `<a class="vcard" href="#volatilita:${esc(q.id)}" style="text-decoration:none">
    <strong>${esc(q.name)}</strong><div class="v num">${ok(q) ? esc(val(q)) : '—'} <small class="${cls(chgNum(q))}" style="font-size:15px">${ok(q) ? esc(chgTxt(q)) : ''}</small></div>
    <span class="fine">${q.status === 'assente' ? 'Fonte non disponibile' : esc(when(q)) + ' · ' + esc(q.source || '')}</span><p>${esc(VREAD[q.id] || q.note || '')}</p></a>`).join('');
}

/* ---------- NOTIZIE ---------- */
const nst = {src: '', tag: '', q: '', off: false};
const nKey = n => n.date || n.dateOnly || '';
const nDay = n => n.date ? romeDay(new Date(n.date)) : n.dateOnly || '';
function newsLi(n) {
  const d = n.date ? new Date(n.date) : null;
  return `<li><a class="h" href="${esc(n.url)}" target="_blank" rel="noopener">${esc(n.title)}<span class="ext" aria-hidden="true">↗</span></a><div class="m"><span class="src">${esc(n.source)}</span>${n.official ? '<span class="off">Ufficiale</span>' : ''}${d ? `<span class="num">${esc(d.toLocaleDateString('it-IT', {day: 'numeric', month: 'short', timeZone: ROME}))} ${esc(hm(d))}</span>` : n.dateOnly ? `<span class="num">${esc(dShort(n.dateOnly))}</span>` : ''}${n.tags.map(t => `<span class="tag">${esc(t)}</span>`).join('')}</div></li>`;
}
function vNews() {
  const items = NEWS?.items || [];
  const srcs = [...new Set(items.map(n => n.source))];
  const tags = ['Banche centrali', 'Macro', 'Geopolitica', 'Italia', 'Energia'];
  const cnt = f => items.filter(f).length;
  $('#news-src').innerHTML = [['', 'Tutte le fonti']].concat(srcs.map(s => [s, s])).map(([v, l]) => `<button type="button" class="chip" data-s="${esc(v)}" aria-pressed="${nst.src === v}">${esc(l)}<span class="n">${v ? cnt(n => n.source === v) : items.length}</span></button>`).join('');
  $('#news-tag').innerHTML = [['', 'Tutti i temi']].concat(tags.map(t => [t, t])).map(([v, l]) => `<button type="button" class="chip" data-t="${esc(v)}" aria-pressed="${nst.tag === v}">${esc(l)}</button>`).join('');
  $$('#news-src .chip').forEach(b => b.onclick = () => { nst.src = b.dataset.s; vNews(); });
  $$('#news-tag .chip').forEach(b => b.onclick = () => { nst.tag = b.dataset.t; vNews(); });
  const ss = NEWS?.sources || {};
  const down = Object.entries(ss).filter(([, v]) => !v.ok).map(([k]) => k);
  $('#news-meta').textContent = NEWS ? `Controllo delle ${hm(new Date(NEWS.checkedAt))} · ${Object.keys(ss).length - down.length}/${Object.keys(ss).length} fonti raggiungibili${down.length ? ' (non raggiungibili: ' + down.join(', ') + ')' : ''}` : '';
  const qq = nst.q.toLowerCase();
  const list = items.filter(n => (!nst.src || n.source === nst.src) && (!nst.tag || n.tags.includes(nst.tag)) && (!nst.off || n.official) && (!qq || (n.title + ' ' + n.summary).toLowerCase().includes(qq))).slice(0, 150);
  let last = '', html = '';
  for (const n of list) {
    const day = nDay(n);
    if (day !== last) { last = day; html += `<li class="day">${esc(day === TODAY() ? 'Oggi' : day ? dLong(day) : 'Senza data')}</li>`; }
    html += newsLi(n);
  }
  $('#news-list').innerHTML = html || '<li class="empty">Nessuna notizia per questi filtri.</li>';
}
$('#news-q').addEventListener('input', e => { nst.q = e.target.value.trim(); vNews(); });
$('#news-off').addEventListener('change', e => { nst.off = e.target.checked; vNews(); });

/* ---------- CALENDARIO ---------- */
const cst = {day: null, imp: store.get('cal.imp', -1), ctry: new Set(store.get('cal.ctry', []))};
const CN = {US: 'Stati Uniti', EU: 'Area euro', DE: 'Germania', IT: 'Italia', FR: 'Francia', GB: 'Regno Unito', JP: 'Giappone', CN: 'Cina', CH: 'Svizzera'};
const impDots = i => [0, 1, 2].map(k => `<span class="imp ${k <= (i ?? -1) + 1 ? 'on' : ''}"></span>`).join('');
function cv(e, v) {
  if (v == null || v === '') return '—';
  if (typeof v !== 'number') return String(v);
  return fmt(v, Math.abs(v) >= 100 || Number.isInteger(v) ? (Number.isInteger(v) ? 0 : 1) : 2) + (e.scale ? ' ' + e.scale : '') + (e.unit === '%' ? '%' : e.unit ? ' ' + e.unit : '');
}
function vCal() {
  cst.day ||= TODAY();
  const ev = CAL?.events || [];
  $('#cal-meta').textContent = CAL ? `Fonte ${CAL.source}${CAL.stale ? ' (non aggiornato)' : ''} · controllo delle ${hm(new Date(CAL.checkedAt))}` : '';
  $('#cal-day').textContent = cst.day === TODAY() ? 'Oggi, ' + new Date(cst.day + 'T12:00:00Z').toLocaleDateString('it-IT', {day: 'numeric', month: 'long'}) : dLong(cst.day);
  $('#cal-imp').value = String(cst.imp);
  const ctrs = Object.keys(CN);
  $('#cal-ctry').innerHTML = `<button type="button" class="chip" data-c="" aria-pressed="${cst.ctry.size === 0}">Tutti i paesi</button>` + ctrs.map(c => `<button type="button" class="chip" data-c="${c}" aria-pressed="${cst.ctry.has(c)}">${esc(CN[c])}</button>`).join('');
  $$('#cal-ctry .chip').forEach(b => b.onclick = () => { const c = b.dataset.c; if (!c) cst.ctry.clear(); else cst.ctry.has(c) ? cst.ctry.delete(c) : cst.ctry.add(c); store.set('cal.ctry', [...cst.ctry]); vCal(); });
  const list = ev.filter(e => e.date && romeDay(new Date(e.date)) === cst.day && (e.importance ?? -1) >= cst.imp && (!cst.ctry.size || cst.ctry.has(e.country)));
  $('#cal-list').innerHTML = list.map(e => {
    const d = new Date(e.date);
    const surprise = typeof e.actual === 'number' && typeof e.forecast === 'number' ? (e.actual > e.forecast ? 'sopra il consenso' : e.actual < e.forecast ? 'sotto il consenso' : 'in linea') : '';
    return `<div class="ev"><div><div class="t num">${esc(hm(d))}</div><span class="ctry">${esc(e.country)}</span></div>
      <div><div class="ti">${esc(e.title)}</div><div class="p">${impDots(e.importance)} ${esc(['Bassa', 'Media', 'Alta'][(e.importance ?? -1) + 1] || '')} importanza${e.period ? ' · periodo ' + esc(e.period) : ''}${e.source ? ' · ' + esc(e.source) : ''}${surprise ? ' · <b>' + esc(surprise) + '</b>' : ''}</div></div>
      <div class="vals num"><span>Effettivo<b>${e.actual != null ? esc(cv(e, e.actual)) : (d > new Date() ? 'in attesa' : '—')}</b></span><span>Consenso<b>${esc(cv(e, e.forecast))}</b></span><span>Precedente<b>${esc(cv(e, e.previous))}</b></span></div></div>`;
  }).join('') || '<p class="empty">Nessun evento per questi filtri.</p>';
}
const shiftDay = n => { const d = new Date(cst.day + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() + n); cst.day = d.toISOString().slice(0, 10); vCal(); };
$('#cal-prev').onclick = () => shiftDay(-1);
$('#cal-next').onclick = () => shiftDay(1);
$('#cal-today').onclick = () => { cst.day = TODAY(); vCal(); };
$('#cal-imp').onchange = e => { cst.imp = +e.target.value; store.set('cal.imp', cst.imp); vCal(); };
$('#spec-links').innerHTML = [
  ['Federal Reserve', 'Riunioni, verbali e proiezioni FOMC', 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm'],
  ['Banca centrale europea', 'Calendario del Consiglio direttivo', 'https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html'],
  ['Aste titoli di Stato', 'Calendario e comunicati MEF / Banca d’Italia', 'https://www.dt.mef.gov.it/it/debito_pubblico/titoli_di_stato/calendario_emissioni/'],
  ['Aste Treasury USA', 'Annunci e risultati', 'https://www.treasurydirect.gov/auctions/upcoming/'],
  ['Trimestrali USA', 'Calendario degli utili', 'https://www.nasdaq.com/market-activity/earnings'],
  ['Aspettative sui tassi Fed', 'CME FedWatch', 'https://www.cmegroup.com/markets/interest-rates/cme-fedwatch-tool.html'],
  ['Rating dell’Italia', 'Calendario delle agenzie (MEF)', 'https://www.dt.mef.gov.it/it/debito_pubblico/rating/'],
  ['Istat', 'Calendario dei comunicati', 'https://www.istat.it/calendario-diffusione/']
].map(([t, s, u]) => `<a href="${u}" target="_blank" rel="noopener">${esc(t)} ↗<span>${esc(s)}</span></a>`).join('');

/* ---------- SCREENER (Finviz) ---------- */
const SCR = [
  ['exch', 'Borsa', [['', 'Tutte'], ['exch_nasd', 'NASDAQ'], ['exch_nyse', 'NYSE'], ['exch_amex', 'AMEX']]],
  ['idx', 'Indice', [['', 'Tutti'], ['idx_sp500', 'S&P 500'], ['idx_ndx', 'Nasdaq 100'], ['idx_dji', 'Dow Jones']]],
  ['sec', 'Settore', [['', 'Tutti'], ['sec_technology', 'Tecnologia'], ['sec_financial', 'Finanziari'], ['sec_healthcare', 'Salute'], ['sec_consumercyclical', 'Consumi ciclici'], ['sec_consumerdefensive', 'Consumi difensivi'], ['sec_industrials', 'Industriali'], ['sec_energy', 'Energia'], ['sec_utilities', 'Utility'], ['sec_realestate', 'Immobiliare'], ['sec_basicmaterials', 'Materiali'], ['sec_communicationservices', 'Comunicazioni']]],
  ['geo', 'Paese', [['', 'Tutti'], ['geo_usa', 'Stati Uniti'], ['geo_notusa', 'Esteri quotati in USA'], ['geo_europe', 'Europa']]],
  ['cap', 'Capitalizzazione', [['', 'Tutte'], ['cap_mega', 'Mega (oltre 200 mld $)'], ['cap_large', 'Large (10–200 mld $)'], ['cap_mid', 'Mid (2–10 mld $)'], ['cap_small', 'Small (300 mln–2 mld $)'], ['cap_largeover', 'Large e oltre']]],
  ['pe', 'P/E', [['', 'Qualsiasi'], ['fa_pe_profitable', 'Solo in utile'], ['fa_pe_u10', 'Sotto 10'], ['fa_pe_u15', 'Sotto 15'], ['fa_pe_u20', 'Sotto 20'], ['fa_pe_u25', 'Sotto 25'], ['fa_pe_o30', 'Sopra 30']]],
  ['div', 'Rendimento dividendo', [['', 'Qualsiasi'], ['fa_div_pos', 'Positivo'], ['fa_div_o2', 'Oltre 2%'], ['fa_div_o3', 'Oltre 3%'], ['fa_div_o4', 'Oltre 4%'], ['fa_div_o5', 'Oltre 5%']]],
  ['price', 'Prezzo', [['', 'Qualsiasi'], ['sh_price_u10', 'Sotto 10 $'], ['sh_price_o10', 'Oltre 10 $'], ['sh_price_o50', 'Oltre 50 $'], ['sh_price_o100', 'Oltre 100 $']]],
  ['vol', 'Volume medio', [['', 'Qualsiasi'], ['sh_avgvol_o500', 'Oltre 500 mila'], ['sh_avgvol_o1000', 'Oltre 1 milione'], ['sh_avgvol_o2000', 'Oltre 2 milioni']]],
  ['sma', 'Media mobile 200 giorni', [['', 'Qualsiasi'], ['ta_sma200_pa', 'Prezzo sopra'], ['ta_sma200_pb', 'Prezzo sotto'], ['ta_sma200_pa10', 'Oltre il 10% sopra'], ['ta_sma200_pb10', 'Oltre il 10% sotto']]],
  ['rsi', 'RSI (14)', [['', 'Qualsiasi'], ['ta_rsi_os30', 'Ipervenduto (<30)'], ['ta_rsi_ob70', 'Ipercomprato (>70)'], ['ta_rsi_nos50', 'Sopra 50'], ['ta_rsi_nob50', 'Sotto 50']]],
  ['perf', 'Performance', [['', 'Qualsiasi'], ['ta_perf_ytdup', 'Da inizio anno positiva'], ['ta_perf_ytddown', 'Da inizio anno negativa'], ['ta_perf_52w10o', 'Un anno oltre +10%'], ['ta_perf_52w10u', 'Un anno oltre −10%']]],
  ['ord', 'Ordina per', [['-marketcap', 'Capitalizzazione'], ['-dividendyield', 'Dividendo'], ['pe', 'P/E crescente'], ['-perfytd', 'Performance da inizio anno'], ['-volume', 'Volume']]]
];
function vScr() {
  const f = $('#scr-form');
  if (!f.innerHTML) {
    const cur = store.get('scr.cur', {});
    f.innerHTML = SCR.map(([k, l, o]) => `<label>${esc(l)}<select id="scr-${k}" name="${k}">${o.map(([v, t]) => `<option value="${esc(v)}" ${cur[k] === v ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select></label>`).join('');
    f.onchange = scrUrl;
  }
  scrUrl(); scrSaved();
}
function scrState() { return Object.fromEntries(SCR.map(([k]) => [k, $('#scr-' + k).value])); }
function scrLink(s) {
  const fl = SCR.filter(([k]) => k !== 'ord').map(([k]) => s[k]).filter(Boolean);
  return 'https://finviz.com/screener.ashx?v=111' + (fl.length ? '&f=' + fl.join(',') : '') + '&o=' + encodeURIComponent(s.ord || '-marketcap');
}
function scrUrl() { const s = scrState(); store.set('scr.cur', s); const a = $('#scr-go'); a.href = scrLink(s); a.target = '_blank'; }
function scrSaved() {
  const sv = store.get('scr.saved', []);
  $('#scr-saved').innerHTML = sv.map((s, i) => `<span><a href="${esc(scrLink(s.s))}" target="_blank" rel="noopener">${esc(s.n)} ↗</a><button type="button" data-i="${i}" aria-label="Elimina ${esc(s.n)}">×</button></span>`).join('');
  $$('#scr-saved button').forEach(b => b.onclick = () => { sv.splice(+b.dataset.i, 1); store.set('scr.saved', sv); scrSaved(); });
}
$('#scr-save').onclick = () => {
  const s = scrState();
  const n = SCR.filter(([k]) => k !== 'ord' && s[k]).map(([k, , o]) => o.find(x => x[0] === s[k])[1]).join(' · ') || 'Tutti i titoli';
  const sv = store.get('scr.saved', []); sv.unshift({n, s}); store.set('scr.saved', sv.slice(0, 12)); scrSaved();
};
$('#scr-reset').onclick = () => { SCR.forEach(([k, , o]) => { $('#scr-' + k).value = o[0][0]; }); scrUrl(); };
$('#tick-form').onsubmit = e => {
  e.preventDefault();
  const t = $('#tick').value.trim().toUpperCase().replace(/[^A-Z0-9.\-]/g, '');
  if (t) { const a = Object.assign(document.createElement('a'), {href: 'https://finviz.com/quote.ashx?t=' + encodeURIComponent(t), target: '_blank', rel: 'noopener'}); a.click(); }
};

/* ---------- FONTI ---------- */
function vFonti() {
  if (!STATUS) { $('#st-sum').innerHTML = '<p class="empty">Stato non disponibile.</p>'; return; }
  const s = STATUS.instruments;
  $('#st-meta').textContent = `Ultimo giro del motore: ${new Date(STATUS.generatedAt).toLocaleString('it-IT', {timeZone: ROME})} · ${STATUS.seconds} s`;
  $('#st-sum').innerHTML = `<div><b class="num">${s.ok}</b>strumenti aggiornati</div><div><b class="num">${s.stale}</b>con ultimo dato salvato</div><div><b class="num">${s.missing}</b>non disponibili</div><div><b class="num">${(NEWS?.items || []).length}</b>notizie in archivio</div>`;
  const src = Object.entries(STATUS.sources).sort((a, b) => a[0].localeCompare(b[0]));
  $('#st-src').innerHTML = `<thead><tr><th>Fonte</th><th class="r">Risposte</th><th class="r">Errori</th><th>Ultimo errore</th></tr></thead><tbody>${src.map(([k, v]) =>
    `<tr><td><span class="dot ${v.ok ? (v.fail ? 'old' : '') : 'bad'}"></span>${esc(k)}</td><td class="r num">${v.ok}</td><td class="r num">${v.fail}</td><td class="src">${esc(v.lastError || '—')}</td></tr>`).join('')}</tbody>`;
  $('#st-inst').innerHTML = `<thead><tr><th>Strumento</th><th>Stato</th><th>Dato</th><th>Fonte usata</th><th>Catena delle fonti</th></tr></thead><tbody>${Q.map(q =>
    `<tr><td class="nm">${esc(q.name)}</td><td data-l="Stato"><span class="dot ${q.status === 'ok' ? '' : q.status === 'vecchio' ? 'old' : 'bad'}"></span>${esc({ok: 'aggiornato', vecchio: 'ultimo dato salvato', assente: 'non disponibile'}[q.status])}</td><td class="num" data-l="Dato">${esc(q.asOf ? dShort(q.asOf) : '—')}</td><td class="src" data-l="Fonte usata">${q.sourceUrl ? `<a href="${esc(q.sourceUrl)}" target="_blank" rel="noopener">${esc(q.source)} ↗</a>` : esc(q.source || '—')}</td><td class="src" data-l="Catena">${esc((q.chain || []).join(' → '))}</td></tr>`).join('')}</tbody>`;
}

/* ---------- avvio e aggiornamento ---------- */
loadAll().catch(() => { $('#stamp').textContent = 'Impossibile leggere i dati'; route(); });
setInterval(() => { if (!document.hidden) loadAll(); }, 5 * 60000);
document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() - loadedAt > 2 * 60000) loadAll(); });
if ('serviceWorker' in navigator && location.protocol === 'https:') navigator.serviceWorker.register('sw.js').catch(() => {});
}
