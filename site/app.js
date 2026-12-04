// AfterLaunch — vanilla JS, no dependencies. Renders data/latest.json.
const COLORS = { "Pump.fun": "#f472b6", "LetsBonk": "#4ade80", "Moonshot": "#60a5fa" };
const $ = (s) => document.querySelector(s);
let SNAP = null;

function fmtUSD(n) {
  if (n == null) return "—";
  return "$" + Math.round(n).toLocaleString("en-US");
}
function fmtPct(n) { return n == null ? "—" : n.toFixed(1) + "%"; }

function lineChart(el, series, opts) {
  // series: [{label, color, points: [{x, y}]}]; draws an inline SVG chart.
  const W = 980, H = 320, L = 46, R = 12, T = 12, B = 30;
  const iw = W - L - R, ih = H - T - B;
  const xmax = opts.xmax, ymax = opts.ymax;
  const X = (v) => L + (v / xmax) * iw;
  const Y = (v) => T + ih - (v / ymax) * ih;
  let g = "";
  for (let i = 0; i <= 4; i++) {
    const v = (ymax / 4) * i, y = Y(v);
    g += `<line class="grid" x1="${L}" y1="${y}" x2="${W - R}" y2="${y}"/>` +
         `<text class="axis-label" x="${L - 6}" y="${y + 4}" text-anchor="end">${opts.yfmt(v)}</text>`;
  }
  for (let d = 0; d <= xmax; d += Math.ceil(xmax / 6)) {
    g += `<text class="axis-label" x="${X(d)}" y="${H - 8}" text-anchor="middle">${d}</text>`;
  }
  g += `<line class="axis" x1="${L}" y1="${T}" x2="${L}" y2="${T + ih}"/>` +
       `<line class="axis" x1="${L}" y1="${T + ih}" x2="${W - R}" y2="${T + ih}"/>`;
  for (const s of series) {
    const pts = s.points.filter(p => p.y != null).map(p => `${X(p.x)},${Y(p.y)}`).join(" ");
    if (pts) g += `<polyline fill="none" stroke="${s.color}" stroke-width="2.5" points="${pts}"/>`;
  }
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img">${g}</svg>`;
}

function render() {
  const d = SNAP;
  $("#meta").textContent = `Snapshot ${d.snapshot_date} · network: ${d.network} · ${d.tokens.length} tokens tracked · ${d.attribution}`;
  if (d.mode === "sample") $("#sample-banner").hidden = false;
  $("#definition").textContent =
    `A token counts as alive when its pool holds at least ${fmtUSD(d.definition.liquidity_threshold_usd)} of liquidity and it traded at least once that day. ` +
    `Liquidity half-life: ${d.definition.half_life}. Cohort = every tracked token launched on a launchpad, followed from its launch day — no survivorship bias.`;

  // Cards + leaderboard table
  $("#cards").innerHTML = d.launchpads.map(p => `
    <div class="card">
      <div class="sub">${p.launchpad} · cohort of ${p.cohort_size}</div>
      <div class="big" style="color:${COLORS[p.launchpad] || "#fff"}">${fmtPct(p.survival_day7_pct)}</div>
      <div class="sub">still alive at day 7 · day 30: ${fmtPct(p.survival_day30_pct)}</div>
    </div>`).join("");
  $("#pad-table tbody").innerHTML = d.launchpads.map(p => `
    <tr><td>${p.launchpad}</td><td>${p.cohort_size}</td><td>${p.alive_now}</td>
    <td>${fmtPct(p.survival_day7_pct)}</td><td>${fmtPct(p.survival_day30_pct)}</td>
    <td>${p.liquidity_half_life_days == null ? "—" : p.liquidity_half_life_days + " days"}</td></tr>`).join("");

  // Survival curves
  lineChart($("#chart"),
    d.launchpads.map(p => ({
      label: p.launchpad, color: COLORS[p.launchpad] || "#ccc",
      points: p.curve.map(r => ({ x: r.day, y: r.survival_pct })),
    })),
    { xmax: 30, ymax: 100, yfmt: (v) => v + "%" });
  $("#legend").innerHTML = d.launchpads.map(p =>
    `<span style="color:${COLORS[p.launchpad] || "#ccc"}">${p.launchpad}</span>`).join("");

  // Token table + filters
  const sel = $("#pad-filter");
  sel.innerHTML = `<option value="">All</option>` + d.launchpads.map(p => `<option>${p.launchpad}</option>`).join("");
  renderTokens();
  sel.onchange = renderTokens;
  $("#status-filter").onchange = renderTokens;
}

function renderTokens() {
  const pad = $("#pad-filter").value, st = $("#status-filter").value;
  const rows = SNAP.tokens.filter(t =>
    (!pad || t.launchpad === pad) && (!st || (st === "alive") === t.alive_now));
  $("#token-table tbody").innerHTML = rows.map((t) => {
    const i = SNAP.tokens.indexOf(t);
    return `<tr data-i="${i}">
      <td><strong>${t.symbol}</strong> <span style="color:#889">${t.name}</span></td>
      <td>${t.launchpad}</td><td>${t.launch_date}</td><td>${t.age_days}d</td>
      <td class="${t.alive_now ? "alive" : "dead"}">${t.alive_now ? "Alive" : "Dead"}</td>
      <td>${t.death_day == null ? "—" : t.death_day}</td>
      <td>${fmtUSD(t.liquidity_now_usd)}</td><td>${t.trades_24h}</td></tr>`;
  }).join("");
  document.querySelectorAll("#token-table tbody tr").forEach(tr =>
    tr.onclick = () => showToken(SNAP.tokens[+tr.dataset.i]));
}

function showToken(t) {
  const el = $("#drilldown");
  el.hidden = false;
  $("#dd-title").textContent = `${t.symbol} — ${t.name}`;
  $("#dd-info").innerHTML = `
    <p>Launchpad: <strong>${t.launchpad}</strong> · launched ${t.launch_date} · age ${t.age_days} days ·
    status: <span class="${t.alive_now ? "alive" : "dead"}">${t.alive_now ? "Alive" : "Dead" + (t.death_day != null ? " since day " + t.death_day : "")}</span><br>
    Liquidity now: ${fmtUSD(t.liquidity_now_usd)} · trades (24h): ${t.trades_24h}<br>
    Token: <code>${t.token_address}</code><br>
    <a href="${t.explorer_url}" target="_blank" rel="noopener">View on Solscan ↗</a></p>`;
  const maxLiq = Math.max(...t.daily.map(r => r.liquidity_usd), 1);
  lineChart($("#dd-chart"),
    [{ label: t.symbol, color: "#9fb4ff", points: t.daily.map(r => ({ x: r.day, y: r.liquidity_usd })) }],
    { xmax: Math.max(t.age_days, 1), ymax: maxLiq, yfmt: (v) => "$" + Math.round(v / 1000) + "k" });
  el.scrollIntoView({ behavior: "smooth" });
}

fetch("data/latest.json")
  .then(r => { if (!r.ok) throw new Error("snapshot missing"); return r.json(); })
  .then(d => { SNAP = d; render(); })
  .catch(() => {
    $("#meta").textContent = "No snapshot found. Run: python3 collect.py --sample (or collect.py with an API key), then reload.";
  });
