/* Panel de calidad de la flota.
 * Lee robot_state_events.csv y bot_events.csv (formato del simulador / QA_fleet_metrics)
 * y calcula las mismas métricas que fleet_metrics/csv_source.py.
 */
'use strict';
{
/* ================= catálogos ================= */
const STATES = ['Autonomy_Navigating', 'Teleop', 'Crossing_Wait', 'Loading', 'Waiting_Customer', 'Charging', 'Idle', 'Fault'];
const STATE_ES = { Autonomy_Navigating:'Navegación autónoma', Teleop:'Teleoperación', Crossing_Wait:'Esperando para cruzar', Loading:'Recibiendo pedido', Waiting_Customer:'Esperando al cliente', Charging:'Cargando batería', Idle:'En espera', Fault:'Falla' };
const FAMS = ['CRS', 'INT', 'DLV', 'FAIL', 'CHG', 'OTRO'];
const FAM_ES = { CRS:'Cruces', INT:'Intervenciones', DLV:'Entregas', FAIL:'Fallas', CHG:'Inicios de carga', OTRO:'Otros' };
const EVENT_ES = { INT01:'Cruce asistido por teleoperación', INT02:'Obstáculo en la acera', INT03:'Pérdida de localización', INT04:'Control manual (QA)', CRS01:'Cruce de calle', FAIL01:'CPU saturada', FAIL02:'Memoria agotada', FAIL03:'Nodo caído', FAIL04:'Pérdida de red', DLV01:'Entrega completada', CHG01:'Inicio de carga' };
const AUTO = 'Autonomy_Navigating';

const METRICS = {
  auto_rate:     { es:'Tasa de autonomía', unit:'%', dims:['robot', 'hour'], better:'up', dec:1 },
  dpi:           { es:'Metros por intervención', unit:'m', dims:['robot', 'hour'], better:'up', dec:0 },
  dpc:           { es:'Metros por cruce', unit:'m', dims:['robot', 'hour'], better:'up', dec:0 },
  mtbf:          { es:'MTBF', unit:'h', dims:['robot'], better:'up', dec:2 },
  mtbf_auto:     { es:'MTBF en autonomía', unit:'h', dims:['robot'], better:'up', dec:2 },
  deliveries:    { es:'Entregas', unit:'', dims:['robot', 'hour'], better:'up', dec:0, sum:true },
  dist_km:       { es:'Distancia', unit:'km', dims:['robot', 'hour', 'state'], better:'up', dec:2, sum:true },
  time_h:        { es:'Horas registradas', unit:'h', dims:['robot', 'hour', 'state'], dec:1, sum:true },
  interventions: { es:'Intervenciones', unit:'', dims:['robot', 'hour'], better:'down', dec:0, sum:true },
  crossings:     { es:'Cruces', unit:'', dims:['robot', 'hour'], dec:0, sum:true },
  failures:      { es:'Fallas', unit:'', dims:['robot', 'hour'], better:'down', dec:0, sum:true },
  cpu_moving:    { es:'CPU en movimiento', unit:'%', dims:['robot', 'hour', 'state'], better:'down', dec:1 },
  events:        { es:'Número de eventos', unit:'', dims:['fam', 'robot', 'hour'], dec:0, sum:true },
};
const DIMS = { robot:'Robot', hour:'Hora', state:'Estado', fam:'Tipo de evento' };
const KPI_LIST = ['auto_rate', 'dpi', 'dpc', 'mtbf', 'deliveries', 'dist_km', 'cpu_moving'];

/* ================= utilidades ================= */
const $ = s => document.querySelector(s);
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' }[c]));
const nf = (v, d = 1) => v == null || !isFinite(v) ? '–' : v.toLocaleString('es-CO', { minimumFractionDigits: d, maximumFractionDigits: d });
const fmtM = (k, v) => { const m = METRICS[k]; return v == null || !isFinite(v) ? '–' : nf(v, m.dec) + (m.unit ? (m.unit === '%' ? ' %' : ' ' + m.unit) : ''); };
const pad = n => String(n).padStart(2, '0');
const hm = t => { const d = new Date(t); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
const stamp = t => { const d = new Date(t); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`; };
function parseTs(s) {
  const m = String(s).trim().match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?/);
  return m ? new Date(+m[1], m[2] - 1, +m[3], +m[4], +m[5], +(m[6] || 0)).getTime() : NaN;
}
function family(id) {
  if (/^INT|^NAVI/.test(id)) return 'INT';
  if (/^CRS|^NAV2(3[6-8]|59)$/.test(id)) return 'CRS';
  if (/^FAIL|^RSRC0[1267]$/.test(id)) return 'FAIL';
  if (/^DLV/.test(id)) return 'DLV';
  if (/^CHG/.test(id)) return 'CHG';
  return 'OTRO';
}
const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const series = () => [1, 2, 3, 4, 5, 6, 7, 8].map(i => css('--s' + i));
const theme = () => ({ ink: css('--ink'), ink2: css('--ink-2'), grid: css('--grid'), axis: css('--axis'), surface: css('--surface'), line: css('--line') });
let toastT;
function toast(msg) { const t = $('#toast'); t.textContent = msg; t.hidden = false; clearTimeout(toastT); toastT = setTimeout(() => t.hidden = true, 2600); }

/* ================= datos ================= */
const D = { states: [], events: [], robots: [], t0: 0, t1: 0, sample: true, name: '' };
function load(statesText, eventsText, sample, name) {
  const P = t => Papa.parse(t, { header: true, skipEmptyLines: true }).data;
  const st = P(statesText).map(r => ({ r: String(r.robot_id || '').trim().toUpperCase(), t: parseTs(r.event_timestamp), s: String(r.state || '').trim(), dur: +r.duration_s || 0, dist: +r.distance_m || 0, cpu: +r.cpu_pct || 0 })).filter(x => x.r && isFinite(x.t));
  const ev = P(eventsText).map(r => {
    const id = String(r.event_id || '').trim().toUpperCase(); let data = {};
    try { data = JSON.parse(r.data || '{}') || {}; } catch {}
    const node = typeof data === 'object' ? (data.node || data.node_name || data.name || data.dead_node || '') : '';
    return { r: String(r.robot_id || '').trim().toUpperCase(), t: parseTs(r.event_timestamp), id, fam: family(id), node: String(node), data };
  }).filter(x => x.r && isFinite(x.t));
  if (!st.length) throw new Error('El archivo de estados no tiene filas válidas.');
  st.sort((a, b) => a.t - b.t); ev.sort((a, b) => a.t - b.t);
  Object.assign(D, { states: st, events: ev, sample, name });
  D.robots = [...new Set([...st.map(x => x.r), ...ev.map(x => x.r)])].sort();
  D.t0 = Math.min(st[0].t, ev[0]?.t ?? Infinity);
  D.t1 = Math.max(...st.slice(-200).map(x => x.t + x.dur * 1000), ev.at(-1)?.t ?? 0);
  resetFilters(false);
}

/* ================= filtros ================= */
const F = { robots: new Set(), states: new Set(), fams: new Set(), nodes: new Set(), win: null, compare: false, A: [0, 0], B: [0, 0] };
function resetFilters(render = true) {
  F.robots.clear(); F.states.clear(); F.fams.clear(); F.nodes.clear(); F.win = null;
  const mid = D.t0 + Math.round((D.t1 - D.t0) / 2 / 900000) * 900000;
  F.A = [D.t0, mid]; F.B = [mid, D.t1];
  if (render) renderAll();
}
const mainPeriod = () => F.compare ? F.A : (F.win || [D.t0, D.t1]);
function toggle(set, v) { set.has(v) ? set.delete(v) : set.add(v); renderAll(); }

/* filas que pasan los filtros. skip: dimensión que la gráfica dibuja (resalta en vez de filtrar) */
function rows({ skip = '', per = mainPeriod(), only = '' } = {}) {
  const [a, b] = per;
  const okR = x => skip === 'robot' || !F.robots.size || F.robots.has(x.r);
  const st = only === 'events' ? [] : D.states.filter(x => x.t >= a && x.t < b && okR(x) && (skip === 'state' || skip === 'kpi' || !F.states.size || F.states.has(x.s)));
  const ev = only === 'states' ? [] : D.events.filter(x => x.t >= a && x.t < b && okR(x) && (skip === 'fam' || skip === 'kpi' || !F.fams.size || F.fams.has(x.fam)) && (skip === 'node' || skip === 'kpi' || !F.nodes.size || F.nodes.has(x.node)));
  return { st, ev };
}

/* mismas fórmulas que fleet_metrics/csv_source.py */
function agg(st, ev) {
  let dist = 0, auto = 0, dur = 0, autoDur = 0, cpuW = 0, int = 0, crs = 0, fail = 0, dlv = 0;
  for (const x of st) { dist += x.dist; dur += x.dur; if (x.s === AUTO) { auto += x.dist; autoDur += x.dur; cpuW += x.cpu * x.dur; } }
  for (const e of ev) { if (e.fam === 'INT') int++; else if (e.fam === 'CRS') crs++; else if (e.fam === 'FAIL') fail++; else if (e.fam === 'DLV') dlv++; }
  const allCpu = st.reduce((s, x) => s + x.cpu * x.dur, 0);
  return {
    dist_km: dist / 1000, time_h: dur / 3600, auto_rate: dist > 0 ? auto / dist * 100 : null,
    interventions: int, crossings: crs, failures: fail, deliveries: dlv, events: ev.length,
    dpi: int ? auto / int : null, dpc: crs ? auto / crs : null,
    mtbf: fail ? dur / 3600 / fail : null, mtbf_auto: fail ? autoDur / 3600 / fail : null,
    cpu_moving: autoDur > 0 ? cpuW / autoDur : (dur > 0 && st.every(x => x.s !== AUTO) ? allCpu / dur : null),
  };
}
const bucketMs = per => (per[1] - per[0]) <= 3 * 3600000 ? 900000 : 3600000;
const bucketOf = (t, per) => { const b = bucketMs(per); return per[0] + Math.floor((t - per[0]) / b) * b; };
function bucketKeys(per) { const b = bucketMs(per), out = []; for (let t = per[0]; t + b / 2 <= per[1]; t += b) out.push(t); if (!out.length) out.push(per[0]); return out; }
function group(dim, st, ev, per) {
  const g = new Map(), get = k => { if (!g.has(k)) g.set(k, { st: [], ev: [] }); return g.get(k); };
  if (dim === 'robot') { for (const r of D.robots) get(r); st.forEach(x => get(x.r).st.push(x)); ev.forEach(x => get(x.r).ev.push(x)); }
  else if (dim === 'hour') { const keys = bucketKeys(per), last = keys.at(-1), k = t => Math.min(bucketOf(t, per), last); keys.forEach(x => get(x)); st.forEach(x => get(k(x.t)).st.push(x)); ev.forEach(x => get(k(x.t)).ev.push(x)); }
  else if (dim === 'state') { STATES.forEach(s => get(s)); st.forEach(x => get(x.s).st.push(x)); }
  else if (dim === 'fam') { FAMS.forEach(f => get(f)); ev.forEach(x => get(x.fam).ev.push(x)); for (const [k, v] of g) if (k === 'OTRO' && !v.ev.length) g.delete(k); }
  return g;
}
const dimLabel = (dim, k) => dim === 'hour' ? hm(k) : dim === 'state' ? STATE_ES[k] || k : dim === 'fam' ? FAM_ES[k] : k;
const dimSelected = (dim, k) => dim === 'robot' ? F.robots.has(k) : dim === 'state' ? F.states.has(k) : dim === 'fam' ? F.fams.has(k) : false;
const dimSet = dim => ({ robot: F.robots, state: F.states, fam: F.fams })[dim];

/* ================= gráficas (ECharts) ================= */
const charts = {};
function chartFor(el) {
  let c = echarts.getInstanceByDom(el);
  if (!c) { c = echarts.init(el, null, { renderer: 'canvas' }); new ResizeObserver(() => c.resize()).observe(el); }
  return c;
}
function base() {
  const t = theme();
  return {
    textStyle: { fontFamily: getComputedStyle(document.body).fontFamily, color: t.ink2 },
    grid: { left: 8, right: 16, top: 34, bottom: 8, containLabel: true },
    tooltip: { backgroundColor: t.surface, borderColor: t.line, textStyle: { color: t.ink, fontSize: 12 }, extraCssText: 'box-shadow:0 8px 24px -12px rgba(0,0,0,.4);border-radius:10px;' },
    legend: { top: 0, left: 0, itemWidth: 12, itemHeight: 12, itemGap: 14, icon: 'roundRect', textStyle: { color: t.ink2, fontSize: 12 } },
    animationDuration: 300, animationDurationUpdate: 300,
  };
}
const axisCat = (data, extra = {}) => { const t = theme(); return { type: 'category', data, axisLine: { lineStyle: { color: t.axis } }, axisTick: { show: false }, axisLabel: { color: t.ink2, fontSize: 11, hideOverlap: true }, ...extra }; };
const axisVal = (name, extra = {}) => { const t = theme(); return { type: 'value', name, nameTextStyle: { color: t.ink2, fontSize: 11, align: 'left' }, splitLine: { lineStyle: { color: t.grid } }, axisLabel: { color: t.ink2, fontSize: 11 }, ...extra }; };
const tipRow = (color, label, value) => `<div style="display:flex;gap:8px;align-items:center;justify-content:space-between;min-width:170px"><span><i style="display:inline-block;width:9px;height:9px;border-radius:2px;background:${color};margin-right:6px"></i>${esc(label)}</span><b>${esc(value)}</b></div>`;
const tableOf = {};   // datos de cada gráfica para la vista de tabla y CSV

/* --- 1. línea de tiempo: horas-robot por estado, con selector de periodo --- */
let zoomTimer = null, settingZoom = false;
function renderTimeline() {
  const el = $('[data-chart="timeline"] .chart'), c = chartFor(el), S = series(), t = theme();
  const per = [D.t0, D.t1];
  const { st } = rows({ per, skip: 'state' });
  const b = 900000, fine = []; for (let k = D.t0; k + b / 2 <= D.t1; k += b) fine.push(k);
  const idx = new Map(fine.map((k, i) => [k, i])), slot = t => idx.get(Math.min(D.t0 + Math.floor((t - D.t0) / b) * b, fine.at(-1)));
  const present = STATES.filter(s => st.some(x => x.s === s));
  const data = Object.fromEntries(present.map(s => [s, fine.map(() => 0)]));
  for (const x of st) { const i = slot(x.t); if (i != null && data[x.s]) data[x.s][i] += x.dur / 3600; }
  const cat = t => String(fine[Math.max(0, Math.min(fine.length - 1, Math.round((t - D.t0) / b)))]);
  const sel = F.states;
  const opt = {
    ...base(),
    color: present.map(s => S[STATES.indexOf(s)]),
    grid: { left: 8, right: 16, top: 40, bottom: F.compare ? 8 : 56, containLabel: true },
    tooltip: { ...base().tooltip, trigger: 'axis', axisPointer: { type: 'line', lineStyle: { color: t.axis } },
      formatter: ps => `<div style="font-weight:600;margin-bottom:4px">${esc(hm(+ps[0].axisValue))}–${esc(hm(+ps[0].axisValue + b))}</div>` + ps.filter(p => p.value > 0).map(p => tipRow(p.color, p.seriesName, nf(p.value, 2) + ' h')).join('') },
    legend: { ...base().legend, data: present.map(s => STATE_ES[s]) },
    xAxis: axisCat(fine.map(String), { boundaryGap: false, axisLabel: { color: t.ink2, fontSize: 11, formatter: v => hm(+v), interval: i => i % 4 === 0 } }),
    yAxis: axisVal(''),
    series: present.map(s => ({ name: STATE_ES[s], type: 'line', stack: 'all', smooth: false, showSymbol: false, data: data[s].map(v => +v.toFixed(3)),
      lineStyle: { width: 1, color: t.surface }, areaStyle: { opacity: !sel.size || sel.has(s) ? .9 : .18 }, emphasis: { focus: 'series' },
      markArea: s === present[0] && F.compare ? { silent: true, label: { color: t.ink, fontWeight: 600 }, data: [
        [{ name: 'A', xAxis: cat(F.A[0]), itemStyle: { color: S[0], opacity: .12 } }, { xAxis: cat(F.A[1]) }],
        [{ name: 'B', xAxis: cat(F.B[0]), itemStyle: { color: S[1], opacity: .12 } }, { xAxis: cat(F.B[1]) }],
      ] } : undefined })),
    dataZoom: F.compare ? [] : [
      { type: 'slider', xAxisIndex: 0, bottom: 8, height: 26, brushSelect: false, borderColor: t.line, fillerColor: 'rgba(37,125,224,.12)', handleStyle: { color: t.surface, borderColor: t.ink2 }, moveHandleSize: 0, showDetail: true, labelFormatter: (i, v) => hm(+v), textStyle: { color: t.ink2 },
        startValue: F.win ? cat(F.win[0]) : undefined, endValue: F.win ? cat(F.win[1] - b) : undefined, start: F.win ? undefined : 0, end: F.win ? undefined : 100 },
    ],
  };
  settingZoom = true; c.setOption(opt, true); settingZoom = false;
  c.off('datazoom'); c.on('datazoom', () => {
    if (settingZoom || F.compare) return;
    const dz = c.getOption().dataZoom[0], n = fine.length;
    const i0 = dz.startValue ?? Math.round(dz.start / 100 * (n - 1)), i1 = dz.endValue ?? Math.round(dz.end / 100 * (n - 1));
    const a = fine[Math.max(0, i0)], z = fine[Math.min(n - 1, i1)] + b;
    F.win = (i0 <= 0 && i1 >= n - 1) ? null : [a, Math.min(z, D.t1 + 1)];
    clearTimeout(zoomTimer); zoomTimer = setTimeout(() => renderAll('timeline'), 160);
  });
  c.off('click'); c.on('click', p => { const s = STATES.find(k => STATE_ES[k] === p.seriesName); if (s) toggle(F.states, s); });
  tableOf.timeline = { cols: ['Inicio', ...present.map(s => STATE_ES[s] + ' (h)')], rows: fine.map((k, i) => [hm(k), ...present.map(s => nf(data[s][i], 3))]) };
}

/* --- 2. por robot --- */
function renderRobots() {
  const k = $('#robot-metric').value, m = METRICS[k], c = chartFor($('[data-chart="robots"] .chart')), S = series(), t = theme();
  const per = mainPeriod(), { st, ev } = rows({ skip: 'robot' });
  const g = group('robot', st, ev, per);
  let items = [...g].map(([r, v]) => ({ r, v: agg(v.st, v.ev)[k] }));
  items.sort((a, b) => (b.v ?? -Infinity) - (a.v ?? -Infinity));
  const sel = F.robots;
  c.setOption({ ...base(), legend: { show: false },
    grid: { left: 8, right: 54, top: 10, bottom: 8, containLabel: true },
    tooltip: { ...base().tooltip, trigger: 'item', formatter: p => `<b>${esc(p.name)}</b>` + tipRow(S[0], m.es, fmtM(k, items[p.dataIndex].v)) },
    yAxis: axisCat(items.map(x => x.r), { inverse: true }), xAxis: axisVal('', { splitNumber: 4 }),
    series: [{ type: 'bar', barMaxWidth: 18, data: items.map(x => ({ value: x.v == null ? null : +x.v.toFixed(3), itemStyle: { color: S[0], opacity: !sel.size || sel.has(x.r) ? 1 : .25, borderRadius: [0, 4, 4, 0] } })),
      label: { show: true, position: 'right', color: t.ink2, fontSize: 11, formatter: p => fmtM(k, items[p.dataIndex].v) } }],
  }, true);
  c.off('click'); c.on('click', p => toggle(F.robots, items[p.dataIndex].r));
  tableOf.robots = { cols: ['Robot', m.es], rows: items.map(x => [x.r, fmtM(k, x.v)]) };
}

/* --- 3. horas por estado (dona) --- */
function renderStates() {
  const c = chartFor($('[data-chart="states"] .chart')), S = series(), t = theme();
  const { st } = rows({ skip: 'state' });
  const g = group('state', st, [], mainPeriod());
  const items = [...g].map(([s, v]) => ({ s, h: v.st.reduce((a, x) => a + x.dur, 0) / 3600 })).filter(x => x.h > 0);
  const total = items.reduce((a, x) => a + x.h, 0), sel = F.states;
  c.setOption({ ...base(),
    legend: { ...base().legend, orient: 'vertical', left: 0, top: 'middle', formatter: n => n },
    tooltip: { ...base().tooltip, trigger: 'item', formatter: p => tipRow(p.color, p.name, `${nf(p.value, 1)} h · ${nf(p.percent, 1)} %`) },
    series: [{ type: 'pie', radius: ['52%', '78%'], center: ['68%', '52%'], avoidLabelOverlap: true, padAngle: 0,
      itemStyle: { borderColor: t.surface, borderWidth: 2, borderRadius: 4 },
      label: { show: true, position: 'center', formatter: () => `${nf(total, 0)} h`, fontSize: 18, fontWeight: 600, color: t.ink }, labelLine: { show: false },
      emphasis: { label: { show: true } },
      data: items.map(x => ({ name: STATE_ES[x.s], value: +x.h.toFixed(3), itemStyle: { color: S[STATES.indexOf(x.s)], opacity: !sel.size || sel.has(x.s) ? 1 : .25 } })) }],
  }, true);
  c.off('click'); c.on('click', p => toggle(F.states, items[p.dataIndex].s));
  tableOf.states = { cols: ['Estado', 'Horas', '% del tiempo'], rows: items.map(x => [STATE_ES[x.s], nf(x.h, 2), nf(x.h / total * 100, 1)]) };
}

/* --- 4. eventos en el tiempo (barras apiladas) --- */
function renderEvents() {
  const c = chartFor($('[data-chart="events"] .chart')), S = series(), t = theme();
  const per = mainPeriod(), { ev } = rows({ skip: 'fam', only: 'events' }), b = bucketMs(per);
  const keys = bucketKeys(per), idx = new Map(keys.map((k, i) => [k, i]));
  const present = FAMS.filter(f => ev.some(e => e.fam === f));
  const data = Object.fromEntries(present.map(f => [f, keys.map(() => 0)]));
  for (const e of ev) { const i = idx.get(Math.min(bucketOf(e.t, per), keys.at(-1))); if (i != null) data[e.fam][i]++; }
  const sel = F.fams;
  c.setOption({ ...base(), color: present.map(f => S[FAMS.indexOf(f)]),
    legend: { ...base().legend, data: present.map(f => FAM_ES[f]), selectedMode: false },
    tooltip: { ...base().tooltip, trigger: 'axis', axisPointer: { type: 'shadow' }, formatter: ps => `<div style="font-weight:600;margin-bottom:4px">${esc(hm(+ps[0].axisValue))}</div>` + ps.map(p => tipRow(p.color, p.seriesName, nf(p.value, 0))).join('') },
    xAxis: axisCat(keys.map(String), { axisLabel: { color: t.ink2, fontSize: 11, formatter: v => hm(+v), hideOverlap: true } }), yAxis: axisVal(''),
    series: present.map((f, i) => ({ name: FAM_ES[f], type: 'bar', stack: 'e', barMaxWidth: 34, emphasis: { focus: 'series' },
      itemStyle: { opacity: !sel.size || sel.has(f) ? 1 : .2, borderColor: t.surface, borderWidth: 1, borderRadius: i === present.length - 1 ? [4, 4, 0, 0] : 0 }, data: data[f] })),
  }, true);
  c.off('click'); c.on('click', p => { const f = FAMS.find(k => FAM_ES[k] === p.seriesName); if (f) toggle(F.fams, f); });
  tableOf.events = { cols: ['Inicio', ...present.map(f => FAM_ES[f])], rows: keys.map((k, i) => [hm(k), ...present.map(f => data[f][i])]) };
}

/* --- 5. nodos que más fallan --- */
function renderNodes() {
  const el = $('[data-chart="nodes"] .chart'), c = chartFor(el), S = series(), t = theme();
  const { ev } = rows({ skip: 'node', only: 'events' });
  const counts = {}; for (const e of ev) if (e.fam === 'FAIL' && e.node) counts[e.node] = (counts[e.node] || 0) + 1;
  const items = Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 8), sel = F.nodes;
  if (!items.length) { c.clear(); c.setOption({ title: { text: 'No hay fallas de nodos con estos filtros.', left: 'center', top: 'middle', textStyle: { color: t.ink2, fontSize: 13, fontWeight: 400 } } }, true); tableOf.nodes = { cols: ['Nodo', 'Fallas'], rows: [] }; return; }
  c.setOption({ ...base(), legend: { show: false }, grid: { left: 8, right: 36, top: 10, bottom: 8, containLabel: true },
    tooltip: { ...base().tooltip, trigger: 'item', formatter: p => tipRow(S[0], items[p.dataIndex][0], nf(p.value, 0) + ' fallas') },
    yAxis: axisCat(items.map(x => x[0]), { inverse: true, axisLabel: { color: t.ink2, fontSize: 11, width: 170, overflow: 'truncate' } }), xAxis: axisVal('', { minInterval: 1 }),
    series: [{ type: 'bar', barMaxWidth: 18, data: items.map(([n, v]) => ({ value: v, itemStyle: { color: S[0], opacity: !sel.size || sel.has(n) ? 1 : .25, borderRadius: [0, 4, 4, 0] } })),
      label: { show: true, position: 'right', color: t.ink2, fontSize: 11 } }],
  }, true);
  c.off('click'); c.on('click', p => toggle(F.nodes, items[p.dataIndex][0]));
  tableOf.nodes = { cols: ['Nodo', 'Fallas'], rows: items };
}

/* --- 6. comparación A vs B --- */
function renderCompare() {
  const card = $('[data-chart="compare"]'); card.hidden = !F.compare; if (!F.compare) return;
  const k = $('#compare-metric').value, m = METRICS[k], c = chartFor(card.querySelector('.chart')), S = series(), t = theme();
  const ga = group('robot', ...Object.values(rows({ skip: 'robot', per: F.A })), F.A), gb = group('robot', ...Object.values(rows({ skip: 'robot', per: F.B })), F.B);
  const robots = D.robots.filter(r => !F.robots.size || F.robots.has(r));
  const va = robots.map(r => agg(ga.get(r).st, ga.get(r).ev)[k]), vb = robots.map(r => agg(gb.get(r).st, gb.get(r).ev)[k]);
  const la = `A · ${hm(F.A[0])}–${hm(F.A[1])}`, lb = `B · ${hm(F.B[0])}–${hm(F.B[1])}`;
  c.setOption({ ...base(), color: [S[0], S[1]], legend: { ...base().legend, data: [la, lb] },
    tooltip: { ...base().tooltip, trigger: 'axis', axisPointer: { type: 'shadow' }, formatter: ps => `<b>${esc(ps[0].axisValue)}</b>` + ps.map(p => tipRow(p.color, p.seriesName, fmtM(k, p.value))).join('') },
    xAxis: axisCat(robots), yAxis: axisVal(m.es + (m.unit ? ` (${m.unit})` : '')),
    series: [[la, va], [lb, vb]].map(([n, v]) => ({ name: n, type: 'bar', barMaxWidth: 22, barGap: '12%', itemStyle: { borderRadius: [4, 4, 0, 0] }, data: v.map(x => x == null ? null : +x.toFixed(3)) })),
  }, true);
  tableOf.compare = { cols: ['Robot', `${m.es} A`, `${m.es} B`], rows: robots.map((r, i) => [r, fmtM(k, va[i]), fmtM(k, vb[i])]) };
}

/* --- 7. gráficas propias --- */
const SPEC_KEY = 'qa-fleet-dashboard-charts';
let custom = [];
try { custom = JSON.parse(localStorage.getItem(SPEC_KEY) || 'null') || null; } catch { custom = null; }
if (!Array.isArray(custom)) custom = [{ id: 'c1', metric: 'deliveries', dim: 'hour', type: 'line', sort: 'natural' }, { id: 'c2', metric: 'events', dim: 'fam', type: 'pie', sort: 'desc' }];
const saveSpecs = () => { try { localStorage.setItem(SPEC_KEY, JSON.stringify(custom)); } catch {} };
const TYPES = { bar: 'Barras', hbar: 'Barras horizontales', line: 'Línea', area: 'Área', pie: 'Dona' };
const SORTS = { desc: 'Mayor a menor', asc: 'Menor a mayor', natural: 'Orden natural' };

function customCard(spec) {
  const card = document.createElement('article'); card.className = 'card'; card.dataset.custom = spec.id;
  card.innerHTML = `<header><div><h2></h2><p class="hint"></p></div><div class="tools"></div></header>
    <div class="controls">
      <label>Métrica<select data-k="metric">${Object.entries(METRICS).map(([k, m]) => `<option value="${k}">${esc(m.es)}</option>`).join('')}</select></label>
      <label>Agrupar por<select data-k="dim">${Object.entries(DIMS).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label>
      <label>Gráfica<select data-k="type">${Object.entries(TYPES).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label>
      <label>Orden<select data-k="sort">${Object.entries(SORTS).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label>
    </div><div class="chart"></div>`;
  addTools(card, 'custom:' + spec.id, true);
  card.addEventListener('change', e => { const k = e.target.dataset.k; if (!k) return; spec[k] = e.target.value; fixSpec(spec); saveSpecs(); renderCustom(spec); });
  return card;
}
function fixSpec(spec) {
  if (!METRICS[spec.metric].dims.includes(spec.dim)) spec.dim = METRICS[spec.metric].dims[0];
  if (spec.type === 'pie' && (!METRICS[spec.metric].sum || spec.dim === 'hour')) spec.type = 'bar';
  if (spec.dim === 'hour' && spec.sort !== 'natural') spec.sort = 'natural';
}
function renderCustom(spec) {
  const card = document.querySelector(`[data-custom="${spec.id}"]`); if (!card) return;
  fixSpec(spec);
  for (const sel of card.querySelectorAll('select[data-k]')) {
    sel.value = spec[sel.dataset.k];
    if (sel.dataset.k === 'dim') for (const o of sel.options) o.disabled = !METRICS[spec.metric].dims.includes(o.value);
    if (sel.dataset.k === 'type') for (const o of sel.options) o.disabled = o.value === 'pie' && (!METRICS[spec.metric].sum || spec.dim === 'hour');
    if (sel.dataset.k === 'sort') for (const o of sel.options) o.disabled = spec.dim === 'hour' && o.value !== 'natural';
  }
  const m = METRICS[spec.metric];
  card.querySelector('h2').textContent = `${m.es} por ${DIMS[spec.dim].toLowerCase()}`;
  card.querySelector('.hint').textContent = ['robot', 'state', 'fam'].includes(spec.dim) ? 'Toca un elemento para filtrar todo el panel.' : 'Responde a los filtros del panel.';
  const c = chartFor(card.querySelector('.chart')), S = series(), t = theme(), per = mainPeriod();
  const { st, ev } = rows({ skip: spec.dim === 'robot' ? 'robot' : spec.dim === 'state' ? 'state' : spec.dim === 'fam' ? 'fam' : '' });
  let items = [...group(spec.dim, st, ev, per)].map(([k, v]) => ({ k, v: agg(v.st, v.ev)[spec.metric] }));
  if (spec.dim === 'state' || spec.dim === 'fam') items = items.filter(x => x.v);
  if (spec.sort !== 'natural') items.sort((a, b) => spec.sort === 'desc' ? (b.v ?? -Infinity) - (a.v ?? -Infinity) : (a.v ?? Infinity) - (b.v ?? Infinity));
  const labels = items.map(x => dimLabel(spec.dim, x.k)), set = dimSet(spec.dim);
  const colorOf = (x, i) => spec.dim === 'state' ? S[STATES.indexOf(x.k)] : spec.dim === 'fam' ? S[FAMS.indexOf(x.k)] : S[0];
  const op = x => !set || !set.size || set.has(x.k) ? 1 : .25;
  const val = x => x.v == null ? null : +x.v.toFixed(4);
  let opt;
  if (spec.type === 'pie') {
    opt = { ...base(), legend: { ...base().legend, type: 'scroll', orient: 'vertical', left: 0, top: 'middle' },
      tooltip: { ...base().tooltip, trigger: 'item', formatter: p => tipRow(p.color, p.name, `${fmtM(spec.metric, items[p.dataIndex].v)} · ${nf(p.percent, 1)} %`) },
      series: [{ type: 'pie', radius: ['50%', '76%'], center: ['66%', '52%'], itemStyle: { borderColor: t.surface, borderWidth: 2, borderRadius: 4 }, label: { show: false },
        data: items.map((x, i) => ({ name: labels[i], value: val(x), itemStyle: { color: spec.dim === 'robot' ? S[i % 3] : colorOf(x, i), opacity: op(x) } })) }] };
    if (spec.dim === 'robot' && items.length > 3) { opt.series[0].data = items.map((x, i) => ({ name: labels[i], value: val(x), itemStyle: { color: S[0], opacity: op(x) * (1 - i / items.length * .7) } })); }
  } else {
    const horiz = spec.type === 'hbar', line = spec.type === 'line' || spec.type === 'area';
    opt = { ...base(), legend: { show: false }, grid: { left: 8, right: horiz ? 60 : 16, top: 24, bottom: 8, containLabel: true },
      tooltip: { ...base().tooltip, trigger: line ? 'axis' : 'item', axisPointer: { type: 'line', lineStyle: { color: t.axis } },
        formatter: p => { const q = Array.isArray(p) ? p[0] : p; return `<b>${esc(q.name)}</b>` + tipRow(S[0], m.es, fmtM(spec.metric, items[q.dataIndex].v)); } },
      [horiz ? 'yAxis' : 'xAxis']: axisCat(labels, horiz ? { inverse: true } : { boundaryGap: !line, axisLabel: { color: t.ink2, fontSize: 11, interval: spec.dim === 'hour' ? 'auto' : 0, rotate: spec.dim !== 'hour' && labels.length > 4 ? 30 : 0, hideOverlap: spec.dim === 'hour' } }),
      [horiz ? 'xAxis' : 'yAxis']: axisVal(horiz ? '' : m.es + (m.unit ? ` (${m.unit})` : '')),
      series: [line
        ? { type: 'line', smooth: .25, showSymbol: items.length < 16, symbolSize: 8, lineStyle: { width: 2, color: S[0] }, itemStyle: { color: S[0] }, areaStyle: spec.type === 'area' ? { opacity: .18, color: S[0] } : undefined, data: items.map(val), connectNulls: false }
        : { type: 'bar', barMaxWidth: horiz ? 18 : 30, data: items.map((x, i) => ({ value: val(x), itemStyle: { color: colorOf(x, i), opacity: op(x), borderRadius: horiz ? [0, 4, 4, 0] : [4, 4, 0, 0] } })),
            label: { show: items.length <= 12, position: horiz ? 'right' : 'top', color: t.ink2, fontSize: 11, formatter: p => nf(items[p.dataIndex].v, m.dec) } }] };
  }
  c.setOption(opt, true);
  c.off('click'); c.on('click', p => { const x = items[p.dataIndex]; if (x && set) toggle(set, x.k); });
  tableOf['custom:' + spec.id] = { cols: [DIMS[spec.dim], m.es], rows: items.map((x, i) => [labels[i], fmtM(spec.metric, x.v)]) };
}
function buildCustom() {
  const box = $('#custom'); box.innerHTML = '';
  if (!custom.length) { box.innerHTML = '<p class="custom-empty">Aún no tienes gráficas propias. Usa «+ Nueva gráfica».</p>'; return; }
  for (const s of custom) box.append(customCard(s));
  custom.forEach(renderCustom);
}

/* --- herramientas de cada tarjeta: tabla, PNG, quitar --- */
function addTools(card, key, removable) {
  const tools = card.querySelector('.tools');
  tools.insertAdjacentHTML('beforeend', `<button class="mini" data-t="table">Tabla</button><button class="mini" data-t="png">PNG</button>${removable ? '<button class="mini" data-t="del" aria-label="Quitar gráfica">Quitar</button>' : ''}`);
  tools.addEventListener('click', async e => {
    const b = e.target.closest('[data-t]'); if (!b) return;
    if (b.dataset.t === 'table') {
      let box = card.querySelector('.ctable');
      if (box) { box.remove(); b.textContent = 'Tabla'; return; }
      const td = tableOf[key] || { cols: [], rows: [] };
      box = document.createElement('div'); box.className = 'ctable';
      box.innerHTML = `<table><thead><tr>${td.cols.map((c, i) => `<th class="${i ? 'n' : ''}">${esc(c)}</th>`).join('')}</tr></thead><tbody>${td.rows.map(r => `<tr>${r.map((v, i) => `<td class="${i ? 'n' : ''}">${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
      card.append(box); b.textContent = 'Ocultar tabla';
    } else if (b.dataset.t === 'png') {
      const c = echarts.getInstanceByDom(card.querySelector('.chart'));
      const url = c.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: css('--surface') });
      const blob = await (await fetch(url)).blob();
      saveFile(`${(card.querySelector('h2').textContent || 'grafica').toLowerCase().replace(/[^a-z0-9áéíóúñ]+/gi, '_')}.png`, blob);
    } else if (b.dataset.t === 'del') {
      custom = custom.filter(s => 'custom:' + s.id !== key); saveSpecs(); buildCustom();
    }
  });
}
for (const card of document.querySelectorAll('[data-chart]')) addTools(card, card.dataset.chart, false);

/* --- descargas: capacidad del artefacto si existe; si no, enlace normal --- */
const dlCap = (async () => { try { return window.claude?.use ? await window.claude.use('downloads') : null; } catch { return null; } })();
async function saveFile(filename, data) {
  const dl = await dlCap;
  if (dl) {
    try { await dl.save({ filename, data }); toast(`Descargado: ${filename}`); }
    catch (e) { toast(e?.code === 'declined' ? 'Descarga cancelada.' : e?.code === 'rate_limited' ? 'Espera un momento e intenta de nuevo.' : 'No se pudo descargar el archivo.'); }
    return;
  }
  const blob = data instanceof Blob ? data : new Blob([data], { type: 'text/csv;charset=utf-8' });
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = filename; document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

/* ================= indicadores ================= */
function renderKpis() {
  const cur = agg(...Object.values(rows({ skip: 'kpi' })));
  const prev = F.compare ? agg(...Object.values(rows({ skip: 'kpi', per: F.B }))) : null;
  $('#kpis').innerHTML = KPI_LIST.map(k => {
    const m = METRICS[k], main = F.compare ? prev[k] : cur[k];
    let delta = '';
    if (F.compare) {
      const a = cur[k], b = prev[k];
      if (a != null && b != null) {
        const d = b - a, pct = a ? d / Math.abs(a) * 100 : null, good = m.better ? (m.better === 'up' ? d > 0 : d < 0) : null;
        const tiny = k === 'auto_rate' ? Math.abs(d) < .05 : k === 'cpu_moving' ? Math.abs(d) < .5 : Math.abs(pct ?? 0) < .5;
        const cls = tiny || good == null ? 'flat' : good ? 'good' : 'bad';
        const txt = k === 'auto_rate' || k === 'cpu_moving' ? `${d >= 0 ? '+' : '−'}${nf(Math.abs(d), 1)} pts` : `${d >= 0 ? '+' : '−'}${nf(Math.abs(pct ?? 0), 0)} %`;
        delta = tiny ? `<span class="d flat">= sin cambio</span>` : `<span class="d ${cls}">${d > 0 ? '▲' : '▼'} ${esc(txt)} ${cls === 'good' ? 'mejor' : cls === 'bad' ? 'peor' : ''}</span>`;
      }
      delta = `<span class="ab">A ${esc(fmtM(k, cur[k]))} → B</span>` + delta;
    }
    const [num, unit] = (() => { const s = fmtM(k, main); const i = s.lastIndexOf(' '); return m.unit && i > 0 ? [s.slice(0, i), s.slice(i + 1)] : [s, '']; })();
    return `<div class="kpi"><span class="l">${esc(m.es)}</span>${F.compare ? delta : ''}<span class="v">${esc(num)}${unit ? `<small>${esc(unit)}</small>` : ''}</span></div>`;
  }).join('');
}

/* ================= filtros: controles ================= */
function buildDropdowns() {
  const S = series();
  const mk = (id, set, values, label, color) => {
    const dd = $(id), list = dd.querySelector('.dd-list');
    list.innerHTML = `<label class="all"><input type="checkbox" data-all ${!set.size ? 'checked' : ''}>Todos</label>` +
      values.map(v => `<label><input type="checkbox" value="${esc(v)}" ${set.has(v) ? 'checked' : ''}>${color ? `<span class="sw" style="background:${color(v)}"></span>` : ''}${esc(label(v))}</label>`).join('');
    dd.querySelector('summary b').textContent = !set.size ? 'Todos' : set.size === 1 ? label([...set][0]) : `${set.size} elegidos`;
    list.onchange = e => { const i = e.target; if (i.dataset.all !== undefined) set.clear(); else if (i.checked) set.add(i.value); else set.delete(i.value); renderAll(); };
  };
  mk('#dd-robots', F.robots, D.robots, v => v);
  mk('#dd-states', F.states, STATES.filter(s => D.states.some(x => x.s === s)), v => STATE_ES[v], v => S[STATES.indexOf(v)]);
  mk('#dd-fams', F.fams, FAMS.filter(f => D.events.some(e => e.fam === f)), v => FAM_ES[v], v => S[FAMS.indexOf(v)]);
}
function renderChips() {
  const chips = [];
  for (const r of F.robots) chips.push(['robots', r, `Robot: ${r}`]);
  for (const s of F.states) chips.push(['states', s, `Estado: ${STATE_ES[s]}`]);
  for (const f of F.fams) chips.push(['fams', f, `Eventos: ${FAM_ES[f]}`]);
  for (const n of F.nodes) chips.push(['nodes', n, `Nodo: ${n}`]);
  if (F.win && !F.compare) chips.push(['win', '', `Periodo: ${hm(F.win[0])}–${hm(F.win[1])}`]);
  $('#chips').innerHTML = chips.map(([k, v, l]) => `<button class="chip" data-k="${k}" data-v="${esc(v)}" aria-label="Quitar filtro ${esc(l)}">${esc(l)}<span aria-hidden="true">×</span></button>`).join('');
  const [a, b] = mainPeriod();
  $('#window-label').textContent = F.compare ? '' : `${hm(a)}–${hm(b)} · ${nf((b - a) / 3600000, 1)} h`;
}
$('#chips').addEventListener('click', e => {
  const c = e.target.closest('.chip'); if (!c) return;
  if (c.dataset.k === 'win') F.win = null; else F[c.dataset.k].delete(c.dataset.v);
  renderAll();
});
document.addEventListener('click', e => { for (const dd of document.querySelectorAll('.dd[open]')) if (!dd.contains(e.target)) dd.open = false; });

/* periodos A/B */
const RANGES = ['pa-start', 'pa-end', 'pb-start', 'pb-end'];
function setupRanges() {
  for (const id of RANGES) { const i = $('#' + id); i.min = D.t0; i.max = D.t1; i.step = 900000; }
  syncRanges();
}
function syncRanges() {
  $('#pa-start').value = F.A[0]; $('#pa-end').value = F.A[1]; $('#pb-start').value = F.B[0]; $('#pb-end').value = F.B[1];
  $('#pa-label').textContent = `${hm(F.A[0])}–${hm(F.A[1])}`; $('#pb-label').textContent = `${hm(F.B[0])}–${hm(F.B[1])}`;
}
let rangeT;
for (const id of RANGES) $('#' + id).addEventListener('input', () => {
  const v = id => +$('#' + id).value;
  F.A = [Math.min(v('pa-start'), v('pa-end') - 900000), Math.max(v('pa-end'), v('pa-start') + 900000)];
  F.B = [Math.min(v('pb-start'), v('pb-end') - 900000), Math.max(v('pb-end'), v('pb-start') + 900000)];
  $('#pa-label').textContent = `${hm(F.A[0])}–${hm(F.A[1])}`; $('#pb-label').textContent = `${hm(F.B[0])}–${hm(F.B[1])}`;
  clearTimeout(rangeT); rangeT = setTimeout(() => renderAll(), 120);
});

/* ================= tabla ================= */
let tab = 'events';
function tableData() {
  const { st, ev } = rows();
  if (tab === 'events') return { cols: ['robot_id', 'event_timestamp', 'event_id', 'descripcion', 'detalle'], rows: ev.map(e => [e.r, stamp(e.t), e.id, EVENT_ES[e.id] || FAM_ES[e.fam], e.node || e.data.crosswalk || e.data.reason || e.data.order || '']) };
  return { cols: ['robot_id', 'event_timestamp', 'state', 'duration_s', 'distance_m', 'cpu_pct'], rows: st.map(x => [x.r, stamp(x.t), x.s, x.dur.toFixed(1), x.dist.toFixed(2), x.cpu.toFixed(1)]) };
}
function renderTable() {
  const td = tableData(), shown = td.rows.slice(-300).reverse(), num = new Set(['duration_s', 'distance_m', 'cpu_pct']);
  $('#table-count').textContent = `${td.rows.length.toLocaleString('es-CO')} filas con los filtros actuales${td.rows.length > 300 ? ' · se muestran las 300 más recientes' : ''}.`;
  $('#table').innerHTML = `<thead><tr>${td.cols.map(c => `<th class="${num.has(c) ? 'n' : ''}">${esc(c)}</th>`).join('')}</tr></thead><tbody>${shown.map(r => `<tr>${r.map((v, i) => `<td class="${num.has(td.cols[i]) ? 'n' : ''}">${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody>`;
}
document.querySelector('.seg').addEventListener('click', e => { const b = e.target.closest('[data-tab]'); if (!b) return; tab = b.dataset.tab; for (const x of document.querySelectorAll('.seg button')) x.classList.toggle('on', x === b); renderTable(); });
$('#export-csv').addEventListener('click', () => {
  const td = tableData(), cell = v => /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v);
  saveFile(tab === 'events' ? 'eventos_filtrados.csv' : 'estados_filtrados.csv', [td.cols, ...td.rows].map(r => r.map(cell).join(',')).join('\n'));
});

/* ================= render ================= */
function renderAll(except = '') {
  if (!D.states.length) return;
  buildDropdowns(); renderChips(); renderKpis();
  if (except !== 'timeline') renderTimeline();
  renderRobots(); renderStates(); renderEvents(); renderNodes(); renderCompare();
  custom.forEach(renderCustom);
  for (const card of document.querySelectorAll('.card')) { const box = card.querySelector('.ctable'); if (box) { box.remove(); const b = card.querySelector('[data-t="table"]'); if (b) b.textContent = 'Tabla'; } }
  renderTable();
}

/* selects de métricas */
$('#robot-metric').innerHTML = Object.entries(METRICS).filter(([, m]) => m.dims.includes('robot') && m !== METRICS.events).map(([k, m]) => `<option value="${k}">${esc(m.es)}</option>`).join('');
$('#robot-metric').value = 'auto_rate';
$('#compare-metric').innerHTML = $('#robot-metric').innerHTML; $('#compare-metric').value = 'dpi';
$('#robot-metric').addEventListener('change', renderRobots);
$('#compare-metric').addEventListener('change', renderCompare);
$('#compare-toggle').addEventListener('click', () => {
  F.compare = !F.compare; $('#compare-toggle').setAttribute('aria-pressed', F.compare); $('#periods').hidden = !F.compare;
  $('#timeline-hint').textContent = F.compare ? 'Horas-robot cada 15 minutos. Las franjas A y B marcan los periodos que comparas.' : 'Horas-robot cada 15 minutos. Arrastra los extremos del control inferior para elegir el periodo.';
  syncRanges(); renderAll();
});
$('#reset').addEventListener('click', () => { resetFilters(false); syncRanges(); renderAll(); });
$('#add-chart').addEventListener('click', () => {
  const spec = { id: 'c' + Date.now().toString(36), metric: 'auto_rate', dim: 'robot', type: 'bar', sort: 'desc' };
  custom.push(spec); saveSpecs(); buildCustom();
  document.querySelector(`[data-custom="${spec.id}"]`)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
});

/* carga de archivos propios */
$('#upload').addEventListener('change', async e => {
  const files = [...e.target.files]; e.target.value = '';
  if (!files.length) return;
  let stText = null, evText = null;
  for (const f of files) { const text = await f.text(); const head = text.slice(0, 300).toLowerCase(); if (head.includes('event_id')) evText = text; else if (head.includes('duration_s')) stText = text; }
  if (!stText || !evText) { toast('Elige los dos archivos a la vez: robot_state_events.csv y bot_events.csv.'); return; }
  try { load(stText, evText, false, files.map(f => f.name).join(' + ')); afterLoad(); toast('Datos cargados.'); }
  catch (err) { toast(err.message || 'No se pudieron leer los archivos.'); }
});

function afterLoad() {
  const hours = (D.t1 - D.t0) / 3600000;
  $('#source').textContent = `${D.sample ? 'Datos de ejemplo del simulador' : 'Tus datos'} · ${D.robots.length} robots · ${nf(hours, 1)} h · ${stamp(D.t0).slice(0, 10)} ${hm(D.t0)}–${hm(D.t1)}`;
  $('#sample-note').hidden = !D.sample;
  setupRanges(); buildCustom(); renderAll();
}

/* tema claro/oscuro: volver a pintar con los colores del tema */
const rerender = () => { for (const el of document.querySelectorAll('.chart')) echarts.getInstanceByDom(el)?.dispose(); renderAll(); };
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', rerender);
new MutationObserver(rerender).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

/* arranque */
if (!window.echarts || !window.Papa) { $('#source').textContent = 'No se pudieron cargar las librerías de gráficas. Revisa tu conexión y recarga.'; }
else {
  Promise.all(['data/robot_state_events.csv', 'data/bot_events.csv'].map(u => fetch(u).then(r => { if (!r.ok) throw new Error(u); return r.text(); })))
    .then(([s, e]) => { load(s, e, true, 'ejemplo'); afterLoad(); })
    .catch(() => { $('#source').textContent = 'No encontré los datos de ejemplo. Usa «Cargar CSV» con robot_state_events.csv y bot_events.csv.'; });
}
}
