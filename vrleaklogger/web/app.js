(function () {
"use strict";

// ---------- state ------------------------------------------------------------------------------
var EMBED = window.__EMBED__;
var D = { t: [], sys: {}, procs: {}, events: [], meta: {} };
var A = { findings: [], headline: { level: "none", text: "Collecting data…" }, span: 0 };
var LIVE = false;
var tab = "overview";
var range = { mode: "all" };            // {mode:'all'} | {mode:'last', sec} | {mode:'fixed', min, max}
var showEvents = true;
var focusEntity = null;
var charts = [];                         // live chart objects in the current tab
var globalSlot = {};                     // entity -> preferred colour slot, so colours follow the entity
var nextSlot = 0;
var procSort = { key: "private", dir: -1 };
var OTHER = "Everything else";
var MB = 1048576, GB = 1073741824;

var $ = function (id) { return document.getElementById(id); };
function el(tag, cls, text) {
  var e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
function css(name) { return getComputedStyle($("app")).getPropertyValue(name).trim(); }

// ---------- formatting -------------------------------------------------------------------------
function fmtBytes(v) {
  if (v == null) return "–";
  var a = Math.abs(v);
  if (a >= GB) return (v / GB).toFixed(a >= 10 * GB ? 1 : 2) + " GB";
  if (a >= MB) return (v / MB).toFixed(a >= 100 * MB ? 0 : 1) + " MB";
  if (a >= 1024) return (v / 1024).toFixed(0) + " KB";
  return v.toFixed(0) + " B";
}
function fmtCount(v) { return v == null ? "–" : Math.round(v).toLocaleString("en-US"); }
var FMT = {
  bytes: fmtBytes,
  rate: function (v) { return v == null ? "–" : fmtBytes(v) + "/s"; },
  pct: function (v) { return v == null ? "–" : v.toFixed(v < 10 ? 1 : 0) + "%"; },
  count: fmtCount
};
function fmtSpan(sec) {
  var m = Math.round(sec / 60);
  return m >= 60 ? Math.floor(m / 60) + " h " + ("0" + (m % 60)).slice(-2) + " min" : m + " min";
}
function fmtClock(t) {
  return new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}
function signed(v, f) { return (v >= 0 ? "+" : "−") + f(Math.abs(v)); }

// ---------- chart catalogue --------------------------------------------------------------------
function P(title, sub, metric, unit) { return { title: title, sub: sub, kind: "proc", metric: metric, unit: unit }; }
function S(title, sub, unit, series, ref) { return { title: title, sub: sub, kind: "sys", unit: unit, series: series, ref: ref }; }

var C = {
  private: P("Private memory by process", "Memory only that process can use (commit). The main leak signal.", "private", "bytes"),
  wset: P("Working set by process", "Physical RAM currently held. Rises and falls with Windows' trimming.", "wset", "bytes"),
  sysmem: S("System memory", "Commit charge hitting the commit limit is when apps start crashing.", "bytes",
    [["ram_used", "RAM in use"], ["commit", "Commit charge"]], ["commit_limit", "Commit limit"]),
  pools: S("Kernel pools", "Growth here usually means a driver leak rather than an app.", "bytes",
    [["pool_paged", "Paged pool"], ["pool_nonpaged", "Non-paged pool"]]),
  ppool: P("Paged pool by process", "Kernel memory charged to each process.", "paged_pool", "bytes"),
  gpuded: P("Dedicated GPU memory by process", "VRAM. Windows can over-report this per process; compare with Task Manager.", "gpu_ded", "bytes"),
  gpushared: P("Shared GPU memory by process", "System RAM used as GPU memory; grows when VRAM is full.", "gpu_shared", "bytes"),
  gpusys: S("GPU memory, whole adapter", "Total across all processes.", "bytes",
    [["gpu_ded", "Dedicated in use"], ["gpu_shared", "Shared in use"]], ["__vram", "Dedicated capacity"]),
  gpuutil: P("GPU utilisation by process", "Busiest engine per process, like Task Manager.", "gpu_util", "pct"),
  gpuutilsys: S("GPU utilisation, total", "", "pct", [["gpu_util", "GPU"]]),
  cpu: P("CPU by process", "Share of the whole machine.", "cpu", "pct"),
  cpusys: S("CPU, total", "", "pct", [["cpu", "CPU"]]),
  ioread: P("Read activity by process", "All I/O reads (disk, pipes, network), bytes per second.", "io_read", "rate"),
  iowrite: P("Write activity by process", "All I/O writes, bytes per second.", "io_write", "rate"),
  disksys: S("Disk throughput, all drives", "", "rate", [["disk_read", "Read"], ["disk_write", "Write"]]),
  diskfree: S("Free space on the system drive", "A growing page file eats this.", "bytes", [["disk_free", "Free space"]]),
  pagefile: S("Page file in use", "", "pct", [["pagefile_pct", "Page file"]]),
  handles: P("Handles by process", "Open files, registry keys, events. A steady climb is a handle leak.", "handles", "count"),
  threads: P("Threads by process", "", "threads", "count"),
  gdi: P("GDI objects by process", "Windows fails at 10,000 per process.", "gdi", "count"),
  user: P("USER objects by process", "", "user", "count"),
  syshandles: S("Handles, whole system", "", "count", [["handles", "Handles"]]),
  net: S("Network throughput", "", "rate", [["net_recv", "Received"], ["net_sent", "Sent"]]),
  players: S("Players in your VRChat instance", "From VRChat's log. More players means more avatars in memory.", "count", [["vrc_players", "Players"]])
};
var TABS = [
  { id: "overview", label: "Overview" },
  { id: "memory", label: "Memory", charts: ["private", "wset", "sysmem", "pools", "ppool"] },
  { id: "gpu", label: "GPU", charts: ["gpuded", "gpusys", "gpushared", "gpuutil", "gpuutilsys"] },
  { id: "cpu", label: "CPU", charts: ["cpu", "cpusys"] },
  { id: "disk", label: "Disk", charts: ["ioread", "iowrite", "disksys", "diskfree", "pagefile"] },
  { id: "handles", label: "Handles & threads", charts: ["handles", "threads", "gdi", "user", "syshandles"] },
  { id: "network", label: "Network", charts: ["net"] },
  { id: "process", label: "Per process" },
  { id: "session", label: "Session & events" }
];
var PROC_DETAIL = [
  ["private", "Private memory", "bytes"], ["wset", "Working set", "bytes"],
  ["gpu_ded", "Dedicated GPU memory", "bytes"], ["gpu_shared", "Shared GPU memory", "bytes"],
  ["cpu", "CPU", "pct"], ["gpu_util", "GPU utilisation", "pct"],
  ["handles", "Handles", "count"], ["threads", "Threads", "count"],
  ["gdi", "GDI objects", "count"], ["user", "USER objects", "count"],
  ["io_read", "Read activity", "rate"], ["io_write", "Write activity", "rate"],
  ["paged_pool", "Paged pool", "bytes"], ["nonpaged_pool", "Non-paged pool", "bytes"],
  ["n", "Running instances", "count"]
];

// ---------- data helpers -----------------------------------------------------------------------
function appendData(d) {
  var old = D.t.length, add = d.t.length;
  if (!add) { D.events = D.events.concat(d.events || []); return; }
  function pad(arr, n) { while (arr.length < n) arr.push(null); return arr; }
  D.t = D.t.concat(d.t);
  var m;
  for (m in d.sys) D.sys[m] = pad(D.sys[m] || [], old).concat(d.sys[m]);
  for (m in D.sys) pad(D.sys[m], old + add);
  for (var name in d.procs) {
    var src = d.procs[name], dst = D.procs[name] || (D.procs[name] = { grp: src.grp, m: {} });
    for (m in src.m) dst.m[m] = pad(dst.m[m] || [], old).concat(src.m[m]);
  }
  for (name in D.procs) for (m in D.procs[name].m) pad(D.procs[name].m[m], old + add);
  D.events = D.events.concat(d.events || []);
  if (d.meta) D.meta = d.meta;
}
function visibleRange() {
  var t = D.t;
  if (!t.length) return null;
  var first = t[0], last = t[t.length - 1];
  if (range.mode === "last") return [Math.max(first, last - range.sec), last];
  if (range.mode === "fixed") return [range.min, range.max];
  return [first, last];
}
function idxRange() {
  var r = visibleRange(), t = D.t, lo = 0, hi = t.length - 1;
  if (!r) return [0, -1];
  while (lo < t.length && t[lo] < r[0]) lo++;
  while (hi >= 0 && t[hi] > r[1]) hi--;
  return [lo, hi];
}
function lastValue(arr) {
  if (!arr) return null;
  for (var i = arr.length - 1; i >= 0; i--) if (arr[i] != null) return arr[i];
  return null;
}
function firstValue(arr) {
  if (!arr) return null;
  for (var i = 0; i < arr.length; i++) if (arr[i] != null) return arr[i];
  return null;
}
function info() { return (D.meta && D.meta.info) || {}; }

// ---------- colours ----------------------------------------------------------------------------
function slotFor(chart, name) {
  if (chart.slots[name] != null) return chart.slots[name];
  if (globalSlot[name] == null) globalSlot[name] = nextSlot++ % 8;
  var used = {}, k;
  for (k in chart.slots) used[chart.slots[k]] = true;
  var s = globalSlot[name];
  for (var i = 0; i < 8 && used[s]; i++) s = (s + 1) % 8;
  chart.slots[name] = s;
  return s;
}
function seriesColor(slot) { return css("--series-" + (slot + 1)); }

// ---------- series selection -------------------------------------------------------------------
var MAX_SERIES = 7;
function buildSeries(chart) {
  var cfg = chart.cfg, out = [], n = D.t.length;
  if (cfg.kind === "sys") {
    cfg.series.forEach(function (s, i) {
      if (D.sys[s[0]]) out.push({ name: s[1], data: D.sys[s[0]], color: seriesColor(i) });
    });
    if (cfg.ref && out.length) {
      var refData = null;
      if (cfg.ref[0] === "__vram") {
        var v = info().vram_total;
        if (v) { refData = new Array(n); for (var j = 0; j < n; j++) refData[j] = v; }
      } else refData = D.sys[cfg.ref[0]];
      if (refData) out.push({ name: cfg.ref[1], data: refData, color: css("--text-secondary"), ref: true });
    }
    return out;
  }
  if (cfg.kind === "one") {
    var src = cfg.entity === "System" ? D.sys : (D.procs[cfg.entity] || { m: {} }).m;
    if (src[cfg.metric]) out.push({ name: cfg.title, data: src[cfg.metric], color: seriesColor(0) });
    return out;
  }
  // per-process: the biggest few in the visible range get a line; the rest fold into "Other".
  var ir = idxRange(), ranked = [];
  for (var name in D.procs) {
    var arr = D.procs[name].m[cfg.metric];
    if (!arr || name === OTHER) continue;
    var peak = 0;
    for (var i = ir[0]; i <= ir[1]; i++) if (arr[i] != null && arr[i] > peak) peak = arr[i];
    if (peak > 0) ranked.push([peak, name]);
  }
  ranked.sort(function (a, b) { return b[0] - a[0]; });
  var top = ranked.slice(0, MAX_SERIES).map(function (r) { return r[1]; });
  // free colour slots of entities that left the chart, keep survivors' colours
  for (var k in chart.slots) if (top.indexOf(k) < 0) delete chart.slots[k];
  top.forEach(function (name) {
    out.push({ name: name, data: D.procs[name].m[cfg.metric], color: seriesColor(slotFor(chart, name)), entity: name });
  });
  var rest = ranked.slice(MAX_SERIES).map(function (r) { return r[1]; });
  if (D.procs[OTHER] && D.procs[OTHER].m[cfg.metric]) rest.push(OTHER);
  if (rest.length) {
    var sum = new Array(n);
    for (i = 0; i < n; i++) {
      var s = null;
      for (var r = 0; r < rest.length; r++) {
        var val = D.procs[rest[r]].m[cfg.metric][i];
        if (val != null) s = (s || 0) + val;
      }
      sum[i] = s;
    }
    out.push({ name: "All other processes", data: sum, color: css("--series-other"), other: true });
  }
  return out;
}

// ---------- tooltip ----------------------------------------------------------------------------
var tip = $("tooltip");
function showTip(chart, u) {
  var idx = u.cursor.idx;
  if (idx == null || u.cursor.left < 0) { tip.hidden = true; return; }
  tip.textContent = "";
  tip.appendChild(el("div", "when", fmtClock(D.t[idx])));
  var f = FMT[chart.cfg.unit];
  var rows = chart.series.map(function (s, i) { return { s: s, v: s.data[idx], shown: u.series[i + 1].show }; })
    .filter(function (r) { return r.shown && r.v != null; });
  if (rows.length > 2) rows.sort(function (a, b) { return (a.s.ref ? 1 : 0) - (b.s.ref ? 1 : 0) || b.v - a.v; });
  rows.forEach(function (r) {
    var row = el("div", "row");
    var key = el("span", "key" + (r.s.ref ? " dashed" : ""));
    key.style.borderTopColor = r.s.color;
    row.appendChild(key);
    row.appendChild(el("span", "n", r.s.name));
    row.appendChild(el("span", "v", f(r.v)));
    tip.appendChild(row);
  });
  if (showEvents) {
    var x = u.cursor.left;
    D.events.forEach(function (e) {
      var ex = u.valToPos(e.t, "x");
      if (Math.abs(ex - x) < 6) tip.appendChild(el("div", "ev", fmtClock(e.t) + "  " + eventText(e)));
    });
  }
  tip.hidden = false;
  var rect = u.over.getBoundingClientRect();
  var left = rect.left + u.cursor.left + 14, top = rect.top + u.cursor.top + 14;
  var w = tip.offsetWidth, h = tip.offsetHeight;
  if (left + w > window.innerWidth - 8) left = rect.left + u.cursor.left - w - 14;
  if (top + h > window.innerHeight - 8) top = window.innerHeight - h - 8;
  tip.style.left = Math.max(8, left) + "px";
  tip.style.top = Math.max(8, top) + "px";
}
function eventText(e) {
  if (e.kind === "world") return "Joined world: " + e.label + (e.detail ? " (" + e.detail + ")" : "");
  return e.label;
}

// ---------- event markers ----------------------------------------------------------------------
function drawEvents(u, labels) {
  if (!showEvents || !D.events.length) return;
  var ctx = u.ctx, b = u.bbox, pr = window.devicePixelRatio || 1;
  var xmin = u.scales.x.min, xmax = u.scales.x.max, lastLabelEnd = -1e9;
  ctx.save();
  ctx.font = (11 * pr) + "px system-ui, -apple-system, 'Segoe UI', sans-serif";
  ctx.textBaseline = "top";
  D.events.forEach(function (e) {
    if (e.t < xmin || e.t > xmax) return;
    var x = Math.round(u.valToPos(e.t, "x", true));
    if (e.kind === "world") {
      ctx.strokeStyle = css("--axis"); ctx.lineWidth = pr; ctx.setLineDash([4 * pr, 4 * pr]);
      ctx.beginPath(); ctx.moveTo(x, b.top); ctx.lineTo(x, b.top + b.height); ctx.stroke();
      ctx.setLineDash([]);
      var label = e.label.length > 22 ? e.label.slice(0, 21) + "…" : e.label;
      var w = ctx.measureText(label).width;
      if (labels && x > lastLabelEnd && x + w < b.left + b.width) {
        ctx.fillStyle = css("--text-secondary");
        ctx.fillText(label, x, b.top - 15 * pr);
        lastLabelEnd = x + w + 10 * pr;
      }
    } else {
      var isErr = e.kind === "error";
      ctx.fillStyle = isErr ? css("--critical") : css("--axis");
      var s = (isErr ? 5 : 4) * pr, y = b.top + b.height;
      ctx.beginPath(); ctx.moveTo(x, y - s * 1.6); ctx.lineTo(x - s, y); ctx.lineTo(x + s, y); ctx.closePath(); ctx.fill();
    }
  });
  ctx.restore();
}

// ---------- charts -----------------------------------------------------------------------------
function axisValues(unit) {
  return function (u, vals) {
    return vals.map(function (v) {
      if (unit === "bytes" || unit === "rate") {
        var a = Math.abs(v), s;
        if (a >= GB) s = +(v / GB).toFixed(2) + " GB";
        else if (a >= MB) s = +(v / MB).toFixed(2) + " MB";
        else if (a >= 1024) s = +(v / 1024).toFixed(0) + " KB";
        else s = v + "";
        return unit === "rate" && v ? s + "/s" : s;
      }
      if (unit === "pct") return +v.toFixed(2) + "%";
      return Math.abs(v) >= 1000 ? +(v / 1000).toFixed(2) + "k" : +v.toFixed(2) + "";
    });
  };
}
function niceSplits(unit) {
  return function (u, axisIdx, min, max) {
    var base = 1;
    if (unit === "bytes" || unit === "rate") base = max >= 2 * GB ? GB : max >= 2 * MB ? MB : max >= 2048 ? 1024 : 1;
    var raw = (max - min) / 5 / base;
    if (!(raw > 0)) return [min];
    var mag = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10)), n = raw / mag;
    var step = (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * mag;
    if (unit === "count" && step < 1) step = 1;
    step *= base;
    var out = [];
    for (var v = Math.ceil(min / step - 1e-9) * step; v <= max + step * 1e-9; v += step) out.push(v);
    return out;
  };
}
function makeChart(parent, cfg, small) {
  var card = el("div", "card");
  card.appendChild(el("h2", null, cfg.title));
  if (cfg.sub) card.appendChild(el("div", "sub", cfg.sub));
  var plot = el("div", "plot");
  card.appendChild(plot);
  var legend = el("div", "legend");
  card.appendChild(legend);
  parent.appendChild(card);
  var chart = { cfg: cfg, card: card, plot: plot, legend: legend, slots: {}, hidden: {}, u: null, series: [], key: "", small: small };
  charts.push(chart);
  if (window.ResizeObserver) {
    chart.ro = new ResizeObserver(function () {
      if (chart.u && plot.clientWidth > 0) chart.u.setSize({ width: plot.clientWidth, height: plot.clientHeight });
    });
    chart.ro.observe(plot);
  }
  updateChart(chart);
  return chart;
}
function destroyChart(chart) {
  if (chart.ro) chart.ro.disconnect();
  if (chart.u) chart.u.destroy();
  chart.u = null;
}
function updateChart(chart) {
  var series = buildSeries(chart);
  chart.series = series;
  var key = series.map(function (s) { return s.name + s.color; }).join("|");
  var data = [D.t].concat(series.map(function (s) { return s.data; }));
  if (!series.length || D.t.length < 2) {
    if (chart.u) { chart.u.destroy(); chart.u = null; }
    chart.key = "";
    chart.plot.className = "plot empty";
    chart.plot.textContent = D.t.length < 2 ? "Waiting for data…" : "No data recorded for this on this PC.";
    chart.legend.textContent = "";
    return;
  }
  if (chart.u && key === chart.key) {
    chart.u.setData(data, false);
    applyRange(chart.u);
    return;
  }
  if (chart.u) chart.u.destroy();
  chart.plot.className = "plot";
  chart.plot.textContent = "";
  chart.key = key;
  var axisColor = css("--text-secondary"), grid = css("--grid");
  var opts = {
    width: Math.max(200, chart.plot.clientWidth), height: chart.plot.clientHeight || 260,
    legend: { show: false },
    padding: [chart.small ? 8 : 18, 8, 0, 0],
    cursor: { sync: { key: "vr" }, drag: { x: true, y: false, setScale: false }, points: { size: 8 } },
    scales: { x: { time: true }, y: { range: function (u, min, max) {
      if (min == null) return [0, 1];
      if (chart.cfg.unit === "pct") return [0, Math.max(5, max * 1.1)];
      var padv = (max - min) * 0.08 || Math.abs(max) * 0.05 || 1;
      return [Math.max(0, min - padv), max + padv];
    } } },
    axes: [
      { stroke: axisColor, grid: { show: false }, ticks: { stroke: css("--axis"), width: 1 }, font: "11px system-ui" },
      { stroke: axisColor, grid: { stroke: grid, width: 1 }, ticks: { show: false }, size: 68,
        splits: niceSplits(chart.cfg.unit), values: axisValues(chart.cfg.unit), font: "11px system-ui" }
    ],
    series: [{}].concat(series.map(function (s) {
      return { label: s.name, stroke: s.color, width: 2, spanGaps: false, points: { show: false },
               dash: s.ref ? [6, 4] : undefined, show: !chart.hidden[s.name] };
    })),
    hooks: {
      setCursor: [function (u) { showTip(chart, u); }],
      draw: [function (u) { drawEvents(u, !chart.small); }],
      setSelect: [function (u) {
        if (u.select.width < 4) return;
        var min = u.posToVal(u.select.left, "x"), max = u.posToVal(u.select.left + u.select.width, "x");
        u.setSelect({ left: 0, width: 0, top: 0, height: 0 }, false);
        setRange({ mode: "fixed", min: min, max: max });
      }]
    }
  };
  chart.u = new uPlot(opts, data, chart.plot);
  chart.u.over.addEventListener("dblclick", function () { setRange({ mode: "all" }); });
  chart.u.over.addEventListener("mouseleave", function () { tip.hidden = true; });
  applyRange(chart.u);
  drawLegend(chart);
}
function applyRange(u) {
  var r = visibleRange();
  if (r) u.setScale("x", { min: r[0], max: r[1] });
}
function drawLegend(chart) {
  chart.legend.textContent = "";
  if (chart.series.length < 2) return;     // a single series is named by the chart title
  chart.series.forEach(function (s, i) {
    var b = el("button", chart.hidden[s.name] ? "off" : "");
    b.type = "button";
    b.title = "Click to show or hide";
    var key = el("span", "key" + (s.ref ? " dashed" : ""));
    key.style.borderTopColor = s.color;
    b.appendChild(key);
    b.appendChild(el("span", null, s.name));
    b.addEventListener("click", function () {
      chart.hidden[s.name] = !chart.hidden[s.name];
      chart.u.setSeries(i + 1, { show: !chart.hidden[s.name] });
      b.className = chart.hidden[s.name] ? "off" : "";
    });
    if (s.entity) b.addEventListener("dblclick", function () { openProcess(s.entity); });
    chart.legend.appendChild(b);
  });
}
function setRange(r) {
  range = r;
  renderRangeButtons();
  charts.forEach(updateChart);
}

// ---------- status bits ------------------------------------------------------------------------
var ICONS = {
  leak: '<path d="M8 1.5 15 14H1L8 1.5Z" fill="currentColor"/><rect x="7.2" y="6" width="1.6" height="4.2" fill="var(--surface-1)"/><rect x="7.2" y="11" width="1.6" height="1.6" fill="var(--surface-1)"/>',
  growth: '<circle cx="8" cy="8" r="7" fill="currentColor"/><path d="M4.5 10.5 8 5.5l3.5 5" fill="none" stroke="var(--surface-1)" stroke-width="1.6"/>',
  ok: '<circle cx="8" cy="8" r="7" fill="currentColor"/><path d="m4.6 8.2 2.3 2.3 4.5-4.8" fill="none" stroke="var(--surface-1)" stroke-width="1.6"/>',
  none: '<circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" stroke-width="1.6"/>'
};
function statusBadge(level, text) {
  var s = el("span", "status " + level);
  var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("width", "16"); svg.setAttribute("height", "16"); svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = ICONS[level] || ICONS.none;     // static markup defined above
  s.appendChild(svg);
  if (text) s.appendChild(el("span", null, text));
  return s;
}
function sparkline(values) {
  var w = 120, h = 28, svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("width", w); svg.setAttribute("height", h); svg.setAttribute("class", "spark");
  svg.setAttribute("aria-hidden", "true");
  var min = Math.min.apply(null, values), max = Math.max.apply(null, values), span = max - min || 1;
  var pts = values.map(function (v, i) {
    return (i / (values.length - 1) * (w - 2) + 1).toFixed(1) + "," + (h - 2 - (v - min) / span * (h - 4)).toFixed(1);
  }).join(" ");
  var line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
  line.setAttribute("points", pts); line.setAttribute("fill", "none");
  line.setAttribute("stroke", "var(--text-secondary)"); line.setAttribute("stroke-width", "1.5");
  svg.appendChild(line);
  return svg;
}
var CLS_LABEL = { leak: "Likely leak", growth: "Grew" };

// ---------- views ------------------------------------------------------------------------------
function renderHeader() {
  var i = info(), t = D.t;
  $("mode").textContent = i.demo ? "Demo data (simulated)" : LIVE ? "Recording" : "Recorded session";
  $("mode").className = "pill" + (LIVE && !i.demo ? " live" : "");
  var parts = [];
  if (t.length) parts.push(new Date(t[0] * 1000).toLocaleString() + " – " + fmtClock(t[t.length - 1]));
  if (i.host) parts.push(i.host);
  $("sessionInfo").textContent = parts.join("  ·  ");
  var h = $("headline");
  h.textContent = "";
  h.appendChild(statusBadge(A.headline.level === "leak" ? "leak" : A.headline.level, null));
  h.appendChild(el("span", null, A.headline.text));
  $("footer").textContent = "VR Leak Logger " + (i.version || "") + ". Trends are statistical hints, not proof: " +
    "confirm a suspect by watching it in Task Manager (Details tab, “Commit size” column).";
}
function renderTabs() {
  var nav = $("tabs");
  nav.textContent = "";
  TABS.forEach(function (t) {
    var b = el("button", null, t.label);
    b.type = "button"; b.setAttribute("role", "tab");
    b.setAttribute("aria-selected", t.id === tab ? "true" : "false");
    b.addEventListener("click", function () { tab = t.id; renderAll(); });
    nav.appendChild(b);
  });
}
function renderRangeButtons() {
  var seg = $("rangeSeg");
  seg.textContent = "";
  var opts = [["All", { mode: "all" }], ["Last 15 min", { mode: "last", sec: 900 }],
              ["Last hour", { mode: "last", sec: 3600 }], ["Last 3 hours", { mode: "last", sec: 10800 }]];
  if (range.mode === "fixed") opts.push(["Custom zoom", range]);
  opts.forEach(function (o) {
    var b = el("button", null, o[0]);
    b.type = "button";
    var on = o[1].mode === range.mode && (o[1].sec || 0) === (range.sec || 0);
    b.setAttribute("aria-pressed", on ? "true" : "false");
    b.addEventListener("click", function () { setRange(o[1]); });
    seg.appendChild(b);
  });
}
function tile(parent, label, value, delta) {
  var c = el("div", "card tile");
  c.appendChild(el("div", "label", label));
  c.appendChild(el("div", "value", value));
  c.appendChild(el("div", "delta", delta || " "));
  parent.appendChild(c);
}
function renderTiles(parent) {
  var tiles = el("div", "tiles"), t = D.t, s = D.sys, i = info();
  tile(tiles, "Recording length", t.length > 1 ? fmtSpan(t[t.length - 1] - t[0]) : "–",
    t.length ? t.length.toLocaleString("en-US") + " samples" : "");
  function memTile(label, key, capacity, capLabel) {
    var now = lastValue(s[key]), first = firstValue(s[key]);
    if (now == null) { tile(tiles, label, "–", "not available on this PC"); return; }
    var d = signed(now - first, fmtBytes) + " since start";
    if (capacity) d += " · " + Math.round(now / capacity * 100) + "% of " + fmtBytes(capacity) + (capLabel || "");
    tile(tiles, label, fmtBytes(now), d);
  }
  memTile("RAM in use", "ram_used", i.ram_total);
  memTile("Commit charge", "commit", lastValue(s.commit_limit), " limit");
  memTile("GPU memory in use", "gpu_ded", i.vram_total);
  parent.appendChild(tiles);
}
function renderSuspects(parent) {
  var card = el("div", "card wide section");
  card.appendChild(el("h2", null, "What is growing"));
  card.appendChild(el("div", "sub", "Ranked by how fast and how steadily each measurement climbs. " +
    "A leak keeps rising and its low point never comes back down; normal loading rises once and settles."));
  if (!A.findings.length) {
    card.appendChild(el("div", "empty-note", A.headline.text));
    parent.appendChild(card);
    return;
  }
  var wrap = el("div", "tablewrap"), table = el("table"), head = el("tr");
  [["Verdict"], ["Process"], ["Measurement"], ["Per hour", 1], ["Total change", 1], ["Trend"], ["Why"]].forEach(function (h) {
    head.appendChild(el("th", h[1] ? "num" : null, h[0]));
  });
  table.appendChild(head);
  A.findings.slice(0, 25).forEach(function (f) {
    var tr = el("tr", "click"), f1 = f.unit === "bytes" ? fmtBytes : fmtCount;
    tr.title = "Open all measurements for " + f.entity;
    tr.addEventListener("click", function () { openProcess(f.entity); });
    var td = el("td"); td.appendChild(statusBadge(f.cls, CLS_LABEL[f.cls])); tr.appendChild(td);
    td = el("td"); td.appendChild(el("div", "name", f.entity)); td.appendChild(el("div", "muted small", f.group)); tr.appendChild(td);
    tr.appendChild(el("td", null, f.label));
    tr.appendChild(el("td", "num", signed(f.slope_h, f1)));
    tr.appendChild(el("td", "num", signed(f.growth, f1)));
    td = el("td"); td.appendChild(sparkline(f.spark)); tr.appendChild(td);
    tr.appendChild(el("td", "why", f.text + (f.hint ? " " + f.hint : "")));
    table.appendChild(tr);
  });
  wrap.appendChild(table);
  card.appendChild(wrap);
  parent.appendChild(card);
}
function renderProcTable(parent) {
  var card = el("div", "card wide section");
  card.appendChild(el("h2", null, "Processes right now"));
  card.appendChild(el("div", "sub", "Latest values, with the change since each process was first seen. Click a row for its full history."));
  var cols = [["name", "Process"], ["grp", "Group"], ["private", "Private memory", fmtBytes], ["d_private", "Change", fmtBytes, 1],
              ["gpu_ded", "GPU memory", fmtBytes], ["d_gpu_ded", "Change", fmtBytes, 1],
              ["handles", "Handles", fmtCount], ["d_handles", "Change", fmtCount, 1], ["cpu", "CPU", FMT.pct]];
  var rows = [];
  for (var name in D.procs) {
    var m = D.procs[name].m, r = { name: name, grp: D.procs[name].grp };
    if (!m.n || m.n[m.n.length - 1] == null) continue;      // not running any more
    ["private", "gpu_ded", "handles", "cpu"].forEach(function (k) {
      r[k] = lastValue(m[k]);
      var f = firstValue(m[k]);
      r["d_" + k] = r[k] != null && f != null ? r[k] - f : null;
    });
    rows.push(r);
  }
  rows.sort(function (a, b) {
    var x = a[procSort.key], y = b[procSort.key];
    if (typeof x === "string") return procSort.dir * x.localeCompare(y);
    return procSort.dir * ((x == null ? -Infinity : x) - (y == null ? -Infinity : y));
  });
  var wrap = el("div", "tablewrap"), table = el("table"), head = el("tr");
  cols.forEach(function (c) {
    var th = el("th", "sortable" + (c[2] ? " num" : ""), c[1] + (procSort.key === c[0] ? (procSort.dir < 0 ? " ↓" : " ↑") : ""));
    th.addEventListener("click", function () {
      procSort = { key: c[0], dir: procSort.key === c[0] ? -procSort.dir : (c[2] ? -1 : 1) };
      renderAll();
    });
    head.appendChild(th);
  });
  table.appendChild(head);
  rows.forEach(function (r) {
    var tr = el("tr", "click");
    tr.addEventListener("click", function () { openProcess(r.name); });
    cols.forEach(function (c) {
      var v = r[c[0]];
      if (!c[2]) tr.appendChild(el("td", c[0] === "name" ? "name" : "muted", v));
      else tr.appendChild(el("td", "num", v == null ? "–" : c[3] ? signed(v, c[2]) : c[2](v)));
    });
    table.appendChild(tr);
  });
  wrap.appendChild(table);
  card.appendChild(wrap);
  parent.appendChild(card);
}
function chartGrid(parent, ids) {
  var grid = el("div", "grid");
  parent.appendChild(grid);
  ids.forEach(function (id) { makeChart(grid, C[id]); });
}
function openProcess(name) { focusEntity = name; tab = "process"; renderAll(); window.scrollTo(0, 0); }

function renderProcess(parent) {
  var names = Object.keys(D.procs).sort(function (a, b) { return a.toLowerCase().localeCompare(b.toLowerCase()); });
  names.unshift("System");
  if (!focusEntity || names.indexOf(focusEntity) < 0) {
    focusEntity = (A.findings[0] && A.findings[0].entity) || names[1] || "System";
  }
  var bar = el("div", "filters");
  bar.appendChild(el("span", "muted", "Process"));
  var sel = el("select");
  sel.setAttribute("aria-label", "Process");
  names.forEach(function (n) {
    var o = el("option", null, n + (D.procs[n] ? "  (" + D.procs[n].grp + ")" : ""));
    o.value = n; if (n === focusEntity) o.selected = true;
    sel.appendChild(o);
  });
  sel.addEventListener("change", function () { focusEntity = sel.value; renderAll(); });
  bar.appendChild(sel);
  parent.appendChild(bar);

  var mine = A.findings.filter(function (f) { return f.entity === focusEntity; });
  var card = el("div", "card section");
  card.appendChild(el("h2", null, focusEntity));
  if (!mine.length) card.appendChild(el("div", "empty-note", "Nothing about this process is growing steadily."));
  mine.forEach(function (f) {
    var row = el("div", "section");
    row.appendChild(statusBadge(f.cls, CLS_LABEL[f.cls] + ": " + f.label));
    row.appendChild(el("div", "muted", f.text + (f.hint ? " " + f.hint : "")));
    card.appendChild(row);
  });
  parent.appendChild(card);

  var grid = el("div", "grid small");
  parent.appendChild(grid);
  if (focusEntity === "System") {
    [["ram_used", "RAM in use", "bytes"], ["commit", "Commit charge", "bytes"], ["pool_paged", "Kernel paged pool", "bytes"],
     ["pool_nonpaged", "Kernel non-paged pool", "bytes"], ["gpu_ded", "Dedicated GPU memory", "bytes"],
     ["gpu_shared", "Shared GPU memory", "bytes"], ["cpu", "CPU", "pct"], ["gpu_util", "GPU utilisation", "pct"],
     ["handles", "Handles", "count"], ["threads", "Threads", "count"], ["processes", "Processes", "count"],
     ["sys_cache", "System cache", "bytes"]].forEach(function (d) {
      if (D.sys[d[0]]) makeChart(grid, { kind: "one", entity: "System", metric: d[0], title: d[1], unit: d[2] }, true);
    });
  } else {
    var m = (D.procs[focusEntity] || { m: {} }).m;
    PROC_DETAIL.forEach(function (d) {
      if (m[d[0]]) makeChart(grid, { kind: "one", entity: focusEntity, metric: d[0], title: d[1], unit: d[2] }, true);
    });
  }
}
function renderSession(parent) {
  var i = info(), diag = (D.meta && D.meta.diagnostics) || null;
  var card = el("div", "card section");
  card.appendChild(el("h2", null, "This PC"));
  var dl = el("dl", "info");
  function row(k, v) { if (v == null || v === "") return; dl.appendChild(el("dt", null, k)); dl.appendChild(el("dd", null, String(v))); }
  row("Computer", i.host); row("Windows", i.os); row("CPU", i.cpu);
  row("RAM", i.ram_total ? fmtBytes(i.ram_total) : null);
  row("GPU", (i.gpus || []).map(function (g) { return g[0] + (g[1] ? " (" + fmtBytes(g[1]) + ")" : ""); }).join(", "));
  row("Sample interval", i.interval ? i.interval + " s" : null);
  card.appendChild(dl);
  parent.appendChild(card);

  card = el("div", "card section");
  card.appendChild(el("h2", null, "Events"));
  card.appendChild(el("div", "sub", "From VRChat's and SteamVR's own log files, plus process starts and exits. Player names are never recorded."));
  if (!D.events.length) card.appendChild(el("div", "empty-note", "No events recorded."));
  else {
    var wrap = el("div", "tablewrap"), table = el("table"), head = el("tr");
    ["Time", "Type", "Event"].forEach(function (h) { head.appendChild(el("th", null, h)); });
    table.appendChild(head);
    var KIND = { world: "World", world_left: "World", error: "Error", proc: "Process", steamvr: "SteamVR", video: "Video", vrchat: "VRChat" };
    D.events.slice(-400).forEach(function (e) {
      var tr = el("tr");
      tr.appendChild(el("td", "num", fmtClock(e.t)));
      var td = el("td");
      if (e.kind === "error") td.appendChild(statusBadge("leak", "Error")); else td.textContent = KIND[e.kind] || e.kind;
      tr.appendChild(td);
      tr.appendChild(el("td", null, eventText(e)));
      table.appendChild(tr);
    });
    wrap.appendChild(table); card.appendChild(wrap);
  }
  parent.appendChild(card);

  if (diag) {
    card = el("div", "card section");
    card.appendChild(el("h2", null, "Diagnostics"));
    card.appendChild(el("div", "sub", "What the logger could and could not read. Useful if something looks empty."));
    dl = el("dl", "info");
    row("GPU counters", diag.gpu_status);
    row("VRChat log", diag.vrchat_log || "not found");
    row("SteamVR logs", (diag.steamvr_logs_followed || []).join(", ") || "not found");
    var denied = Object.keys(diag.access_denied || {});
    row("Reads refused", denied.length ? denied.slice(0, 25).map(function (k) { return k + " ×" + diag.access_denied[k]; }).join(", ") : "none");
    card.appendChild(dl);
    parent.appendChild(card);
  }
}
function renderAll() {
  charts.forEach(destroyChart);
  charts = [];
  tip.hidden = true;
  renderHeader();
  renderTabs();
  renderRangeButtons();
  var content = $("content");
  content.textContent = "";
  var def = TABS.filter(function (t) { return t.id === tab; })[0];
  $("filters").style.display = tab === "session" ? "none" : "";
  if (tab === "overview") {
    renderTiles(content);
    renderSuspects(content);
    chartGrid(content, ["private", "gpuded", "sysmem", "players"]);
    renderProcTable(content);
  } else if (tab === "process") renderProcess(content);
  else if (tab === "session") renderSession(content);
  else chartGrid(content, def.charts);
}
function refresh() {            // new data arrived: update in place, keep the user's place
  renderHeader();
  charts.forEach(updateChart);
}

// ---------- boot -------------------------------------------------------------------------------
function getJSON(url) { return fetch(url).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }); }
function poll() {
  var last = D.t.length ? D.t[D.t.length - 1] : null;
  getJSON("/api/data" + (last != null ? "?since=" + last : "")).then(function (d) {
    if (d.t.length || (d.events && d.events.length)) {
      appendData(d);
      if (D.t.length > 9000) { D = { t: [], sys: {}, procs: {}, events: [], meta: {} }; return poll(); }
      refresh();
    }
  }).catch(function () { $("mode").textContent = "Logger stopped"; $("mode").className = "pill"; });
}
function pollAnalysis() {
  getJSON("/api/analysis").then(function (a) {
    var changed = JSON.stringify(a.findings.map(function (f) { return [f.entity, f.metric, f.cls]; })) !==
                  JSON.stringify(A.findings.map(function (f) { return [f.entity, f.metric, f.cls]; }));
    A = a;
    if (tab === "overview" && (changed || !LIVE)) renderAll(); else renderHeader();
  }).catch(function () {});
}
$("showEvents").addEventListener("change", function (e) {
  showEvents = e.target.checked;
  charts.forEach(function (c) { if (c.u) c.u.redraw(); });
});
if (window.matchMedia) {
  var mq = window.matchMedia("(prefers-color-scheme: dark)");
  var onScheme = function () { renderAll(); };
  if (mq.addEventListener) mq.addEventListener("change", onScheme); else if (mq.addListener) mq.addListener(onScheme);
}
if (EMBED) {
  D = EMBED.data; A = EMBED.analysis; LIVE = false;
  renderAll();
} else {
  $("exportBtn").hidden = false;
  $("exportBtn").addEventListener("click", function () { window.location.href = "/api/report"; });
  Promise.all([getJSON("/api/data"), getJSON("/api/analysis")]).then(function (res) {
    D = { t: [], sys: {}, procs: {}, events: [], meta: {} };
    appendData(res[0]); A = res[1]; LIVE = !!res[0].live;
    renderAll();
    if (LIVE) {
      var every = Math.max(2, (info().interval || 5)) * 1000;
      setInterval(poll, every);
      setInterval(pollAnalysis, 20000);
    }
  });
}
window.__vr = { setTab: function (t) { tab = t; renderAll(); }, open: openProcess };
})();
