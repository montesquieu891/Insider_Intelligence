// Insider Intelligence — web MVP (vanilla ES module, no build step).
//
// Talks only to the read-only REST API (/health, /api/*), so the static files can be hosted
// elsewhere (set <meta name="api-base">). Every value comes from SEC EDGAR via the API: no
// market prices, no scores. All interpolated text is HTML-escaped by the `html` tag below and
// only https://www.sec.gov / https://data.sec.gov links are rendered as external hrefs. The one
// exception is the opt-in price chart of the dossier: web/tradingview.js (official TradingView
// embed + "Abrir en TradingView" link), loaded only when the visitor asks for it.
// Superinvestors (13F-HR) views read GET /api/superinvestors[/{cik}] (== data/superinvestors.json,
// data/managers/{cik}.json): declared holdings and published Q-o-Q rules, never a score.

import { compactUsd, composition, donutArcs, issuerSymbol, rotation } from "./charts.js";
import { combinedBhar, effectiveCounts, observed, sliderImputation, zeroCrossing } from "./shumway.js";
import { mountTradingView, tvChartUrl } from "./tradingview.js";

const API_BASE = (document.querySelector('meta[name="api-base"]')?.content || "").replace(/\/$/, "");
const root = document.documentElement;
const view = document.getElementById("view");
const statusbar = document.getElementById("statusbar");
const header = document.getElementById("app-header");

// ------------------------------------------------------------------ safe HTML
class Raw { constructor(s) { this.s = s; } toString() { return this.s; } }
const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (v) => String(v).replace(/[&<>"']/g, (c) => ESC[c]);
const part = (v) => v instanceof Raw ? v.s : Array.isArray(v) ? v.map(part).join("")
  : v === null || v === undefined || v === false ? "" : esc(v);
function html(strings, ...vals) {
  let out = strings[0];
  vals.forEach((v, i) => { out += part(v) + strings[i + 1]; });
  return new Raw(out);
}
const SEC_RE = /^https:\/\/(www|data)\.sec\.gov\//;
const secHref = (u) => (typeof u === "string" && SEC_RE.test(u) ? u : null);
const secLink = (u, label, cls = "") => {
  const h = secHref(u);
  return h ? html`<a class="ext ${cls}" href="${h}" target="_blank" rel="noopener noreferrer">${label}</a>` : "";
};
const cik10 = (c) => String(c || "").replace(/\D/g, "").padStart(10, "0");

// ------------------------------------------------------------------ formatting
const nfInt = new Intl.NumberFormat("en-US");
const nfShares = new Intl.NumberFormat("en-US", { maximumFractionDigits: 6 });
const nfUsd0 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const isNil = (v) => v === null || v === undefined || v === "";
const fmtInt = (n) => (isNil(n) ? "—" : nfInt.format(n));
const fmtUsdFull = (n) => (isNil(n) ? "—" : nfUsd0.format(n));
function fmtUsd(n) { // compact for scanning; the exact figure goes in the title attribute
  if (isNil(n)) return "—";
  const a = Math.abs(n);
  if (a >= 1e9) return `$${(n / 1e9).toFixed(2)}B`;
  if (a >= 1e6) return `$${(n / 1e6).toFixed(2)}M`;
  if (a >= 1e4) return `$${(n / 1e3).toFixed(1)}k`;
  return nfUsd0.format(n);
}
const fmtShares = (s) => (isNil(s) ? "—" : nfShares.format(Number(s)));
function fmtPrice(s) { // declared decimals are kept literally
  if (isNil(s)) return "—";
  const [i, d = ""] = String(s).split(".");
  return `$${nfInt.format(Number(i))}.${d.padEnd(2, "0")}`;
}
const fmtPct = (n) => (isNil(n) ? "—" : `${Number(n).toFixed(1)} %`);
// The API sends ET wall-clock ISO strings ("2026-12-01T08:30:00-05:00"): no tz maths needed.
const fmtEt = (iso, secs = true) => (iso ? `${iso.slice(0, 10)} ${iso.slice(11, secs ? 19 : 16)}` : "—");
const fmtDate = (d) => (d ? String(d).slice(0, 10) : "—");
const fmtRange = (a, b) => (a && b && fmtDate(a) !== fmtDate(b) ? `${fmtDate(a)} → ${fmtDate(b).slice(5)}` : fmtDate(a));
const uniq = (xs) => [...new Set((xs || []).filter(Boolean))];
const plural = (n, one, many) => `${fmtInt(n)} ${n === 1 ? one : many}`;

// Same buckets as live/rules.entry_window_label, from the ET wall clock of the acceptance.
function windowOf(iso) {
  if (!iso) return null;
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  const weekday = new Date(Date.UTC(y, m - 1, d)).getUTCDay();
  const hm = iso.slice(11, 16);
  if (weekday >= 1 && weekday <= 5 && hm < "09:00") return "Pre-market < 09:00 ET";
  if (weekday >= 1 && weekday <= 5 && hm < "16:00") return "Intraday";
  return "Post-close";
}
const WIN_SHORT = { "Pre-market < 09:00 ET": "Pre-market", Intraday: "Intradía", "Post-close": "Post-cierre" };
function whenCell(label, iso, secs = true) {
  const pre = label === "Pre-market < 09:00 ET";
  return html`<div class="when ${pre ? "when--pre" : ""}">
    <span class="win ${pre ? "win--pre" : ""}" title="${label === "Pre-market < 09:00 ET" ? "Aceptado antes de las 09:00 ET de un día hábil: público antes de la apertura" : label || ""}">${WIN_SHORT[label] || label || "—"}</span>
    <time datetime="${iso || ""}">${fmtEt(iso, secs)}</time></div>`;
}

const TIER_LABEL = {
  primary_cluster: "Cluster primario",
  watch_cluster_2: "En observación",
  large_single_buy: "Compra grande",
  flagged_identical_price: "Precio idéntico",
};
const prettyRule = (r) => String(r || "").replace(/>=/g, "≥").replace(/<=/g, "≤");
const tierLabel = (t) => html`<span class="tier tier--${t}">${TIER_LABEL[t] || t}</span>`;

// exclusion_reasons -> short literal label (the full published rule goes in the tooltip)
const REASON_LABEL = {
  not_acquisition: "no adquisición",
  price_missing_or_non_positive: "precio ≤ 0",
  shares_missing_or_non_positive: "acciones ≤ 0",
  filing_lag_out_of_range: "lag fuera de rango",
  missing_acceptance_datetime: "sin acceptance",
  bdc_or_fund: "BDC / fondo",
  ten_percent_only: "solo 10%",
  other_only: "solo Other",
  unknown_role: "rol no declarado",
  "10b5-1": "10b5-1",
  "10b5-1_checkbox": "casilla 10b5-1",
  automated_plan: "plan automático",
  no_discretion: "sin discreción",
  private_placement_or_offering: "colocación / oferta",
  public_offering_live: "oferta pública",
  units_or_nav: "unidades / NAV",
  fractional_shares: "fraccionarias",
  non_common_equity: "no ordinaria",
  stale_gt_15d: "> 15 días",
  superseded_by_4a: "reemplazada por 4/A",
};
const SCOPE_LABEL = {
  "transaction:footnote": "footnote de la transacción",
  "post_holding:footnote": "footnote de tenencia posterior",
};

// ------------------------------------------------------------------ data sources
// Two interchangeable sources with the same contract:
//  - "api":    FastAPI (local dev) -> /health and /api/* (filters run server-side).
//  - "static": dist/ built by `python -m insider_intel.live.export_static` (CDN / Vercel) ->
//              data/*.json; filters, sorting and paging replicate api/app.py in the browser.
// The mode is fixed by <meta name="insider-data-mode" content="static">, injected only into
// dist/index.html, so the static site never probes /health (no 404 in the console).
const DATA_MODE = document.querySelector('meta[name="insider-data-mode"]')?.content === "static" ? "static" : "api";

class ApiError extends Error {
  constructor(status, detail) { super(detail || `HTTP ${status}`); this.status = status; }
}
async function api(path, params = {}) {
  const url = new URL(API_BASE + path, location.origin);
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "" || v === false) continue;
    if (Array.isArray(v)) v.forEach((x) => url.searchParams.append(k, x));
    else url.searchParams.set(k, String(v));
  }
  let r;
  try { r = await fetch(url, { headers: { Accept: "application/json" } }); }
  catch (_) { throw new ApiError(0, "No se pudo contactar a la API (¿está corriendo el servidor?)"); }
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail || detail; } catch (_) { /* non-JSON error */ }
    throw new ApiError(r.status, typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return r.json();
}

const apiSource = {
  health: () => api("/health"),
  funnel: () => api("/api/stats/funnel"),
  clusters: (p) => api("/api/radar/clusters", p),
  singles: (p) => api("/api/radar/singles", p),
  company: (cik) => api(`/api/companies/${cik}`),
  insider: (cik) => api(`/api/insiders/${cik}`),
  research: () => api("/api/research"),
  argentina: () => api("/api/argentina"),
  superinvestors: () => api("/api/superinvestors"),
  manager13f: (cik) => api(`/api/superinvestors/${cik}`),
};

// ---- static source: same semantics as api/app.py (_cluster_filters, _search, _days, _sorted)
const NO_SYNC = "No sync data yet: run `python -m insider_intel.live.sync --days 7` first.";
const staticMemo = new Map();
function staticJson(name, fresh = false) {
  if (!fresh && staticMemo.has(name)) return staticMemo.get(name);
  const url = new URL(`data/${name}`, document.baseURI);
  const p = fetch(url, { headers: { Accept: "application/json" }, cache: fresh ? "no-cache" : "default" })
    .catch(() => { throw new ApiError(0, "No se pudieron descargar los datos del sitio estático"); })
    .then((r) => {
      if (r.status === 404) throw new ApiError(503, NO_SYNC);
      if (!r.ok) throw new ApiError(r.status, `HTTP ${r.status} en data/${name}`);
      return r.json();
    });
  staticMemo.set(name, p);
  p.catch(() => staticMemo.delete(name));
  return p;
}
let manifestSets = null;
async function manifest() {
  const m = await staticJson("manifest.json");
  manifestSets ||= { issuers: new Set(m.issuer_ciks), owners: new Set(m.owner_ciks), managers: new Set(m.manager_ciks || []) };
  return { ...m, ...manifestSets };
}
const isTrue = (v) => v === true || v === "true";
const zfill10 = (s) => (s.length >= 10 ? s : "0".repeat(10 - s.length) + s);
function matchesQuery(x, q) { // api/app.py::_search
  if (!q) return true;
  const needle = q.trim().toLowerCase();
  const has = (v) => (v || "").toLowerCase().includes(needle);
  return has(x.ticker) || has(x.issuer_name) || has(x.edgar_name) || x.issuer_cik === zfill10(needle);
}
const dayMs = (d) => Date.parse(`${d}T00:00:00Z`);
function filterClusters(items, p, windowEnd, siKeys = null) { // api/app.py::_cluster_filters (+ _days)
  const min = isNil(p.min_usd) ? null : Number(p.min_usd);
  const since = isNil(p.days) ? null : dayMs(windowEnd) - Number(p.days) * 864e5;
  return items.filter((x) =>
    (min === null || (x.total_usd !== null && x.total_usd >= min))
    && (!isTrue(p.c_level_only) || x.has_c_level === true)
    && (!isTrue(p.exclude_fpi) || x.is_fpi !== true) // unknown FPI status is kept, never guessed
    && (since === null || (!!x.trigger_acceptance_date_et && dayMs(x.trigger_acceptance_date_et) > since))
    && (!siKeys || siKeysMatch(siKeys, x)) // superinvestors_only: issuer_cik, else ticker
    && matchesQuery(x, p.q));
}
const SORT_VALUE = { trigger_acceptance_utc: (v) => (v ? Date.parse(v) : null) };
const cmp = (a, b) => (typeof a === "number" && typeof b === "number" ? a - b : a < b ? -1 : a > b ? 1 : 0);
function sortClusters(items, sort, order) { // api/app.py::_sorted: [sort, cluster_id asc], nulls last
  const val = SORT_VALUE[sort] || ((v) => v);
  const dir = order === "asc" ? 1 : -1;
  return [...items].sort((x, y) => {
    const a = val(x[sort]), b = val(y[sort]);
    const an = a === null || a === undefined, bn = b === null || b === undefined;
    if (an !== bn) return an ? 1 : -1;
    return (an ? 0 : dir * cmp(a, b)) || cmp(x.cluster_id, y.cluster_id);
  });
}
function pageOf(items, p) {
  const limit = Number(p.limit ?? 50), offset = Number(p.offset ?? 0);
  return { total: items.length, limit, offset, items: items.slice(offset, offset + limit) };
}
async function staticRadar(file, p, tiers) {
  const [all, h, si] = await Promise.all([staticJson(file), staticJson("health.json"),
    isTrue(p.superinvestors_only) ? staticSuper() : null]);
  const items = tiers ? all.items.filter((x) => tiers.includes(x.tier)) : all.items;
  return pageOf(sortClusters(filterClusters(items, p, h.window.end, si && siIndex(si)),
    p.sort || "trigger_acceptance_utc", p.order || "desc"), p);
}
// No 13F run yet == the API's no_data payload (empty consensus): the filter then keeps nothing.
const SI_EMPTY = { status: "no_data", consensus: [], managers: [], crosses: [] };
const staticSuper = () => staticJson("superinvestors.json").catch((e) => {
  if (e instanceof ApiError && e.status === 503) return SI_EMPTY;
  throw e;
});
const staticSource = {
  async health() {
    const [h, m] = await Promise.all([staticJson("health.json", true), manifest()]);
    if (h.status === "no_data") return h;
    const age = (Date.now() - Date.parse(h.last_sync_utc)) / 3.6e6; // recomputed like GET /health
    return { ...h, age_hours: Math.round(age * 100) / 100, status: age > m.stale_after_hours ? "stale" : "ok" };
  },
  funnel: () => staticJson("funnel.json"),
  async clusters(p) {
    const tiers = p.tier ? [].concat(p.tier) : (await staticJson("clusters.json")).tiers;
    return { tiers, ...(await staticRadar("clusters.json", p, tiers)) };
  },
  singles: (p) => staticRadar("singles.json", { ...p, min_usd: p.min_usd ?? 100000 }, null),
  async company(cik) {
    if (!(await manifest()).issuers.has(cik)) throw new ApiError(404, `issuer ${cik} has no Form 4 P rows in the window`);
    return staticJson(`companies/${cik}.json`);
  },
  async insider(cik) {
    if (!(await manifest()).owners.has(cik)) throw new ApiError(404, `insider ${cik} has no Form 4 P rows in the window`);
    return staticJson(`insiders/${cik}.json`);
  },
  research: () => staticJson("research.json"),
  argentina: () => staticJson("argentina.json"),
  superinvestors: staticSuper,
  async manager13f(cik) {
    if (!(await manifest()).managers.has(cik)) throw new ApiError(404, `manager ${cik} has no 13F file`);
    return staticJson(`managers/${cik}.json`);
  },
};
const source = DATA_MODE === "static" ? staticSource : apiSource;

// The funnel payload carries the published rules (tier text, reason labels): cache per sync.
let funnelCache = null;
function getFunnel(force = false) {
  if (!funnelCache || force) funnelCache = source.funnel().catch((e) => { funnelCache = null; throw e; });
  return funnelCache;
}
async function reasonTitles() {
  try {
    const r = (await getFunnel()).rules.exclusion_reasons;
    return Object.fromEntries(Object.entries(r).map(([k, v]) => [k, `[${v.step}] ${v.label}`]));
  } catch (_) { return {}; }
}

// ------------------------------------------------------------------ layout metrics
function measure() {
  const sticky = getComputedStyle(header).position === "sticky";
  root.style.setProperty("--header-h", `${sticky ? header.offsetHeight : 0}px`);
  const tb = view.querySelector(".toolbar");
  root.style.setProperty("--toolbar-h", `${tb ? tb.offsetHeight : 0}px`);
}
const ro = new ResizeObserver(measure);
ro.observe(header);

// ------------------------------------------------------------------ shared fragments
function stateBlock(err, retry = false) {
  if (err instanceof ApiError && err.status === 503) {
    return html`<div class="empty"><h2>Todavía no hay datos sincronizados</h2>
      <p>Ejecutá el monitor incremental para poblar <span class="mono">data/live/serving/</span>:</p>
      <code>python -m insider_intel.live.sync --days 14 --intraday</code></div>`;
  }
  if (err instanceof ApiError && err.status === 404) {
    return html`<div class="empty"><h2>Sin compras P en la ventana sincronizada</h2>
      <p>${err.message}</p><a class="btn" href="#/radar">Volver al radar</a></div>`;
  }
  return html`<div class="empty empty--error"><h2>No se pudo cargar</h2><p>${err?.message || String(err)}</p>
    ${retry ? html`<button class="btn" type="button" data-retry>Reintentar</button>` : ""}</div>`;
}
const skeletonRows = (cols, rows = 8) => html`${Array.from({ length: rows }, (_, i) => html`<tr class="skeleton-row" aria-hidden="true">
  ${Array.from({ length: cols }, (_, j) => html`<td><div class="sk ${["sk--w1", "sk--w3", "sk--w2"][(i + j) % 3]}"></div>${j === 0 ? html`<div class="sk sk--w2"></div>` : ""}</td>`)}</tr>`)}`;
const skeletonPage = () => html`<div aria-busy="true" aria-label="Cargando">
  <div class="page-head"><div class="sk sk--w2"></div><div class="sk sk--w1" style="height:26px"></div></div>
  <table class="table table--static"><tbody>${skeletonRows(5, 6)}</tbody></table></div>`;

function issuerTags(x) {
  const flags = x.universe_flags || [];
  const tags = [];
  if (x.is_fpi) tags.push(["FPI", "Foreign Private Issuer: presenta 20-F / 6-K en EDGAR"]);
  if (flags.includes("not_major_us_exchange")) tags.push(["OTC", "Sin cotización vigente en una bolsa nacional mayor de EE. UU. (según EDGAR)"]);
  if (x.is_spac_sic || flags.includes("spac_sic_6770")) tags.push(["SPAC", "SIC 6770 (blank check)"]);
  if (x.is_fund_or_bdc_edgar || flags.includes("fund_or_bdc_edgar")) tags.push(["BDC/Fondo", "Fondo o BDC según EDGAR"]);
  if (flags.includes("submissions_unavailable")) tags.push(["s/ meta", "No se pudo leer el submissions JSON del emisor"]);
  return tags.length ? html`<span class="tags">${tags.map(([t, title]) => html`<span class="tag" title="${title}">${t}</span>`)}</span>` : "";
}
const ownerLink = (o) => (o.owner_cik
  ? html`<a href="#/insider/${cik10(o.owner_cik)}">${o.owner_name || o.owner_cik}</a>`
  : html`<span>${o.owner_name || "—"}</span>`);
const ownerRole = (o) => (o ? o.officer_title || (o.roles || []).join(", ") : "");
function ownersCompact(owners) {
  const os = owners || [];
  if (!os.length) return html`<span class="muted">—</span>`;
  return html`${ownerLink(os[0])}${os.length > 1
    ? html` <span class="owner-more" title="${os.slice(1).map((o) => o.owner_name).join(" · ")}">+${os.length - 1}</span>` : ""}
    ${ownerRole(os[0]) ? html`<span class="sub">${ownerRole(os[0])}</span>` : ""}`;
}
function ownersFull(owners) {
  const os = owners || [];
  if (os.length < 2) return "";
  return html`<p class="cite__owners">Reportantes del mismo Form 4 (joint filing, cuentan como una sola unidad):
    ${os.map((o, i) => html`${i ? " · " : ""}${ownerLink(o)}${ownerRole(o) ? html` <span>(${ownerRole(o)})</span>` : ""}`)}</p>`;
}
const reasonTags = (reasons, titles) => html`<span class="reasons">${(reasons || []).map((r) =>
  html`<span class="reason" title="${titles[r] || r}">${REASON_LABEL[r] || r}</span>`)}</span>`;

function highlight(text, needle) {
  const i = needle ? text.toLowerCase().indexOf(needle.toLowerCase()) : -1;
  if (i < 0) return text;
  return html`${text.slice(0, i)}<mark>${text.slice(i, i + needle.length)}</mark>${text.slice(i + needle.length)}`;
}
// "reason: [scope] «matched» — literal text"  |  "reason: field=value"
const EV_RE = /^([\w-]+):\s*(?:\[([^\]]+)\]\s*)?(?:«([^»]*)»\s*—\s*)?([\s\S]*)$/;
function citation(line, titles) {
  const m = String(line).match(EV_RE);
  if (!m) return html`<li class="cite"><p class="cite__field">${line}</p></li>`;
  const [, reason, scope, matched, text] = m;
  return html`<li class="cite">
    <div class="cite__head"><span class="reason">${REASON_LABEL[reason] || reason}</span>
      <span class="cite__rule">${titles[reason] || ""}</span>
      ${scope ? html`<span class="cite__src">${SCOPE_LABEL[scope] || scope}</span>` : ""}</div>
    ${matched !== undefined ? html`<blockquote class="cite__quote">${highlight(text, matched)}</blockquote>`
      : html`<p class="cite__field">${text}</p>`}</li>`;
}
const disclose = (id, label, open = false) =>
  html`<button class="disclose" type="button" data-toggle="${id}" aria-expanded="${open}" aria-controls="${id}">${label}</button>`;
const detailRow = (id, cols, body, open = false) =>
  html`<tr class="detail-row" id="${id}" ${open ? "" : new Raw("hidden")}><td colspan="${cols}">${body}</td></tr>`;

// ------------------------------------------------------------------ status strip
async function refreshStatus() {
  try {
    const [h, f] = await Promise.all([source.health(), getFunnel(true).catch(() => null)]);
    if (h.status === "no_data") {
      statusbar.innerHTML = html`<span class="kpi"><span class="pulse pulse--off"></span><span class="label">Sin datos</span>
        <span class="kpi__sub">python -m insider_intel.live.sync --days 14 --intraday</span></span>`.s;
      return;
    }
    const w = h.window;
    const atom = h.intraday_atom || {};
    const stale = h.status === "stale";
    statusbar.innerHTML = html`
      <span class="kpi" title="Antigüedad del sync: ${h.age_hours} h">
        <span class="pulse ${stale ? "pulse--stale" : ""}"></span><span class="label">Último sync</span>
        <span class="kpi__v ${stale ? "kpi__v--warn" : ""}">${fmtEt(h.last_sync_et, false)} ET</span>
        ${stale ? html`<span class="kpi__sub">desactualizado</span>` : ""}</span>
      <span class="kpi"><span class="label">Ventana</span><span class="kpi__v">${w.days} d</span>
        <span class="kpi__sub">${w.start.slice(5)} → ${w.end.slice(5)}</span></span>
      <span class="kpi"><span class="label">Form 4 inspeccionados</span><span class="kpi__v">${fmtInt(h.filings_inspected)}</span></span>
      <span class="kpi"><span class="label">Ruido filtrado</span><span class="kpi__v">${fmtPct(f?.headline?.noise_filtered_pct)}</span>
        ${f ? html`<span class="kpi__sub">${fmtInt(f.headline.p_rows_filtered)}/${fmtInt(f.headline.p_rows_raw)} P</span>` : ""}</span>
      <span class="kpi"><span class="label">Clusters primarios</span><span class="kpi__v">${fmtInt(h.clusters?.primary_cluster)}</span></span>
      <span class="kpi"><span class="label">Intradía</span><span class="kpi__v">${atom.enabled
        ? (atom.status === "ok" ? `${fmtInt(atom.in_window_accessions)} Atom` : atom.status) : "off"}</span></span>`.s;
  } catch (e) {
    statusbar.innerHTML = html`<span class="kpi"><span class="pulse pulse--off"></span><span class="label">API no disponible</span>
      <span class="kpi__sub">${e.message}</span></span>`.s;
  }
  measure();
}

// ------------------------------------------------------------------ router
const routes = [
  [/^#\/radar(?:\?(.*))?$/, (m, t) => renderRadar(new URLSearchParams(m[1] || ""), t)],
  [/^#\/company\/(\d{1,10})$/, (m, t) => renderCompany(cik10(m[1]), t)],
  [/^#\/insider\/(\d{1,10})$/, (m, t) => renderInsider(cik10(m[1]), t)],
  [/^#\/funnel$/, (m, t) => renderFunnel(m, t)],
  [/^#\/research$/, (m, t) => renderResearch(t)],
  [/^#\/argentina(?:\?(.*))?$/, (m, t) => renderArgentina(new URLSearchParams(m[1] || ""), t)],
  [/^#\/superinvestors(?:\?(.*))?$/, (m, t) => renderSuperinvestors(new URLSearchParams(m[1] || ""), t)],
  [/^#\/superinvestors\/(\d{1,10})(?:\?(.*))?$/, (m, t) => renderManager(cik10(m[1]), new URLSearchParams(m[2] || ""), t)],
];
let navToken = 0;
let inAppNavs = 0;
const stale = (token) => token !== navToken;
// Views register teardown work (third-party iframes, observers) here; it runs on every route change.
const viewCleanups = [];
const onLeave = (fn) => viewCleanups.push(fn);
function runCleanups() {
  while (viewCleanups.length) {
    try { viewCleanups.pop()(); } catch (_) { /* a failed teardown never blocks navigation */ }
  }
}
async function route() {
  const hash = location.hash || "#/radar";
  const token = ++navToken;
  runCleanups();
  for (const [re, fn] of routes) {
    const m = hash.match(re);
    if (!m) continue;
    const section = hash.startsWith("#/funnel") ? "funnel" : hash.startsWith("#/research") ? "research"
      : hash.startsWith("#/argentina") ? "argentina" : hash.startsWith("#/superinvestors") ? "superinvestors" : "radar";
    document.querySelectorAll("[data-nav]").forEach((a) => {
      if (a.dataset.nav === section) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    });
    root.style.setProperty("--toolbar-h", "0px");
    await fn(m, token);
    measure();
    return;
  }
  location.replace("#/radar");
}
const backButton = () => html`<button class="back" type="button" data-back>← Volver</button>`;

// ------------------------------------------------------------------ view: Market Radar
const TABS = [
  { id: "primary", label: "Clusters Primarios", tier: "primary_cluster" },
  { id: "watch", label: "En Observación", tier: "watch_cluster_2" },
  { id: "large", label: "Compras Grandes", tier: "large_single_buy" },
  { id: "identical", label: "Precio Idéntico", tier: "flagged_identical_price", note: "auditado" },
];
const MIN_OPTIONS = [[0, "Todos"], [50000, "$50k"], [100000, "$100k"], [500000, "$500k"], [1000000, "$1M"]];
const CLUSTER_SORTS = ["trigger_acceptance_utc", "total_usd", "n_units", "last_tx_date"];
const SINGLE_SORTS = ["trigger_acceptance_utc", "total_usd", "last_tx_date"];
const DEFAULT_SORT = "trigger_acceptance_utc";
const PAGE = 100;

function radarState(qs) {
  const tab = TABS.some((t) => t.id === qs.get("tab")) ? qs.get("tab") : "primary";
  const min = Number(qs.get("min") || 0);
  const sort = CLUSTER_SORTS.includes(qs.get("sort")) ? qs.get("sort") : DEFAULT_SORT;
  return { tab, q: qs.get("q") || "", clevel: qs.get("clevel") === "1", nofpi: qs.get("nofpi") === "1", si: qs.get("si") === "1",
           min: MIN_OPTIONS.some(([v]) => v === min) ? min : 0, sort, order: qs.get("order") === "asc" ? "asc" : "desc" };
}
function radarHash(s) {
  const qs = new URLSearchParams();
  qs.set("tab", s.tab);
  if (s.q) qs.set("q", s.q);
  if (s.clevel) qs.set("clevel", "1");
  if (s.nofpi) qs.set("nofpi", "1");
  if (s.si) qs.set("si", "1");
  if (s.min) qs.set("min", String(s.min));
  if (s.sort !== DEFAULT_SORT) qs.set("sort", s.sort);
  if (s.order !== "desc") qs.set("order", s.order);
  return `#/radar?${qs}`;
}
const sortFor = (tab, s) => (tab.tier === "large_single_buy" && !SINGLE_SORTS.includes(s.sort) ? DEFAULT_SORT : s.sort);
function radarRequest(tab, s, limit, offset) {
  const params = { q: s.q.trim(), c_level_only: s.clevel, exclude_fpi: s.nofpi, superinvestors_only: s.si, sort: sortFor(tab, s), order: s.order, limit, offset };
  if (tab.tier === "large_single_buy") return source.singles({ ...params, min_usd: Math.max(s.min, 100000) });
  return source.clusters({ ...params, tier: tab.tier, min_usd: s.min || undefined });
}
const activeFilters = (s) => Number(!!s.q.trim()) + Number(s.clevel) + Number(s.nofpi) + Number(s.si) + Number(s.min > 0);

function radarColumns(tab) {
  const single = tab.tier === "large_single_buy";
  return [
    { label: "Emisor", cls: "c-issuer" },
    { label: "Publicación (ET)", sort: "trigger_acceptance_utc", cls: "c-when" },
    { label: "Compras", sort: "last_tx_date", cls: "c-dates hide-md" },
    { label: single ? "Unidades" : "Unidades ≥ $10k", sort: single ? null : "n_units", cls: "c-units r" },
    { label: "Volumen USD", sort: "total_usd", cls: "c-usd r" },
    { label: "Compradores · cargos", cls: "c-buyer" },
    { label: "", cls: "c-sec col-sec hide-lg", sr: "Filing en SEC.gov" },
  ];
}

async function renderRadar(qs, token) {
  const s = radarState(qs);
  const tabOf = () => TABS.find((t) => t.id === s.tab);
  document.title = "Insider Intelligence — Radar de compras de insiders (SEC Form 4)";
  view.innerHTML = html`
    <div class="page-head">
      <span class="eyebrow">Market Radar · compras P discrecionales en SEC Form 4</span>
      <h1>Compras de insiders filtradas, con la hora exacta en que se hicieron públicas</h1>
      <p class="lede">Cada nivel es una regla publicada sobre compras limpias (L5 + acción ordinaria + lag ≤ 15 días + versión vigente).
        La hora es la <span class="mono">ACCEPTANCE-DATETIME</span> de EDGAR en hora de Nueva York.</p>
    </div>
    <div class="toolbar">
      <div class="tabs" role="tablist" aria-label="Niveles de señal">
        ${TABS.map((t) => html`<button class="tab" role="tab" id="tab-${t.id}" data-tab="${t.id}" aria-selected="${t.id === s.tab}"
          aria-controls="radar-panel" tabindex="${t.id === s.tab ? 0 : -1}">${t.label}${t.note ? html` <span class="tab__note">${t.note}</span>` : ""}<span class="tab__n" data-count="${t.id}">·</span></button>`)}
      </div>
      <form class="filters" id="filters" role="search" onsubmit="return false">
        <label class="search"><span class="sr-only">Buscar por ticker, empresa o CIK</span>
          <span class="search__icon" aria-hidden="true">⌕</span>
          <input id="q" type="search" name="q" value="${s.q}" placeholder="Ticker, empresa o CIK" autocomplete="off" spellcheck="false" maxlength="100">
          <span class="kbd" aria-hidden="true">/</span>
          <button class="search__clear" type="button" data-clear-q aria-label="Borrar búsqueda">×</button></label>
        <button class="btn filters-toggle" type="button" data-filters-toggle aria-expanded="false" aria-controls="filters-more">Filtros <span class="filters-toggle__n" data-active-n></span></button>
        <div class="filters__more" id="filters-more">
          <label class="switch"><input type="checkbox" name="clevel" ${s.clevel ? new Raw("checked") : ""}> Solo C-level</label>
          <label class="switch"><input type="checkbox" name="nofpi" ${s.nofpi ? new Raw("checked") : ""}> Ocultar FPIs</label>
          <label class="switch" title="Emisores en el último 13F-HR de al menos un gestor curado (rezago de hasta 45 días)"><input type="checkbox" name="si" ${s.si ? new Raw("checked") : ""}> Solo con Superinvestors</label>
          <span class="seg"><span class="label">Mínimo</span><span class="seg__group" role="group" aria-label="Monto mínimo">
            ${MIN_OPTIONS.map(([v, l]) => html`<button type="button" data-min="${v}" aria-pressed="${v === s.min}">${l}</button>`)}
          </span></span>
        </div>
        <span class="filters__end">
          <span class="legend"><span class="win win--pre">Pre-market</span><span>= aceptado antes de las 09:00 ET</span></span>
          <span id="result-meta" aria-live="polite"></span>
        </span>
      </form>
      <p class="rule" id="rule-note"></p>
    </div>
    <div id="radar-panel" role="tabpanel" aria-labelledby="tab-${s.tab}"></div>`.s;

  const panel = document.getElementById("radar-panel");
  const form = document.getElementById("filters");
  const tabBar = view.querySelector(".tabs");
  const selectedTab = tabBar.querySelector('[aria-selected="true"]');
  if (selectedTab) tabBar.scrollLeft = selectedTab.offsetLeft - tabBar.offsetLeft - 16;
  measure();

  let tierRules = {};
  getFunnel().then((f) => { tierRules = f.rules.tiers; showRule(); }).catch(() => {});
  function showRule() {
    const tab = tabOf();
    const extra = tab.tier === "flagged_identical_price"
      ? " Se listan aparte para auditoría: un precio idéntico entre todos los compradores es típico de planes u ofertas." : "";
    document.getElementById("rule-note").innerHTML = tierRules[tab.tier] ? html`<b>Regla publicada:</b> ${prettyRule(tierRules[tab.tier])}.${extra}`.s : "";
  }
  function syncActiveCount() {
    const n = activeFilters(s);
    const el = form.querySelector("[data-active-n]");
    el.textContent = n ? String(n) : "";
  }
  syncActiveCount();

  let items = [];
  let total = 0;
  let reqId = 0;
  let siData = null;
  function tableShell(body) {
    const tab = tabOf();
    const cols = radarColumns(tab);
    const sort = sortFor(tab, s);
    return html`<table class="table radar"><caption class="sr-only">${tab.label}</caption><thead><tr>
      ${cols.map((c) => {
        const active = c.sort && c.sort === sort;
        return html`<th scope="col" class="${c.cls}" ${c.sort ? new Raw(`aria-sort="${active ? (s.order === "asc" ? "ascending" : "descending") : "none"}"`) : ""}>
          ${c.sort ? html`<button class="sort" type="button" data-sort="${c.sort}">${c.label}</button>` : c.label}
          ${c.sr ? html`<span class="sr-only">${c.sr}</span>` : ""}</th>`;
      })}</tr></thead><tbody>${body}</tbody></table>`;
  }
  async function load(append = false) {
    const id = ++reqId;
    const tab = tabOf();
    if (!append) {
      items = []; panel.innerHTML = tableShell(skeletonRows(7)).s; panel.setAttribute("aria-busy", "true");
      loadCounts();
    }
    try {
      const [page, si] = await Promise.all([radarRequest(tab, s, PAGE, items.length), getSuper().catch(() => null)]);
      if (id !== reqId || stale(token)) return;
      siData = si?.status === "ok" ? si : null;
      items = items.concat(page.items);
      total = page.total;
      panel.removeAttribute("aria-busy");
      document.getElementById("result-meta").innerHTML = html`<span class="num">${fmtInt(total)}</span> ${total === 1 ? "resultado" : "resultados"}`.s;
      if (!items.length) { panel.innerHTML = emptyRadar(tab, s).s; return; }
      const idx = siData && siIndex(siData);
      panel.innerHTML = html`${tableShell(items.map((c) => radarRow(c, tab, siData && siTag(siData, siLookup(idx, c.issuer_cik, [c.ticker])))))}
        ${items.length < total ? html`<div class="more"><button class="btn" type="button" data-more>Cargar ${fmtInt(Math.min(PAGE, total - items.length))} más · quedan ${fmtInt(total - items.length)}</button></div>` : ""}`.s;
    } catch (e) {
      if (id !== reqId || stale(token)) return;
      panel.removeAttribute("aria-busy");
      panel.innerHTML = stateBlock(e, true).s;
    }
  }
  let countId = 0;
  async function loadCounts() {
    const id = ++countId;
    const totals = await Promise.all(TABS.map((t) => radarRequest(t, s, 1, 0).then((p) => p.total).catch(() => null)));
    if (id !== countId || stale(token)) return;
    TABS.forEach((t, i) => {
      const el = view.querySelector(`[data-count="${t.id}"]`);
      if (el) el.textContent = totals[i] === null ? "–" : fmtInt(totals[i]);
    });
  }
  function commit() { history.replaceState(null, "", radarHash(s)); syncActiveCount(); load(); }
  function resetFilters() {
    Object.assign(s, { q: "", clevel: false, nofpi: false, si: false, min: 0 });
    form.q.value = ""; form.clevel.checked = false; form.nofpi.checked = false; form.si.checked = false;
    form.querySelectorAll("[data-min]").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.min === "0")));
    commit();
  }

  let debounce;
  form.q.addEventListener("input", () => { clearTimeout(debounce); debounce = setTimeout(() => { s.q = form.q.value; commit(); }, 220); });
  form.q.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (form.q.value) { form.q.value = ""; s.q = ""; commit(); } else form.q.blur();
  });
  form.querySelector("[data-clear-q]").addEventListener("click", () => { form.q.value = ""; s.q = ""; commit(); form.q.focus(); });
  form.clevel.addEventListener("change", () => { s.clevel = form.clevel.checked; commit(); });
  form.nofpi.addEventListener("change", () => { s.nofpi = form.nofpi.checked; commit(); });
  form.si.addEventListener("change", () => { s.si = form.si.checked; commit(); });
  form.querySelectorAll("[data-min]").forEach((b) => b.addEventListener("click", () => {
    s.min = Number(b.dataset.min);
    form.querySelectorAll("[data-min]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    commit();
  }));
  form.querySelector("[data-filters-toggle]").addEventListener("click", (e) => {
    const open = !form.hasAttribute("data-open");
    form.toggleAttribute("data-open", open);
    e.currentTarget.setAttribute("aria-expanded", String(open));
    measure();
  });

  const tabs = [...view.querySelectorAll("[data-tab]")];
  const selectTab = (b) => {
    s.tab = b.dataset.tab;
    tabs.forEach((x) => { const on = x === b; x.setAttribute("aria-selected", String(on)); x.tabIndex = on ? 0 : -1; });
    panel.setAttribute("aria-labelledby", b.id);
    showRule();
    commit();
  };
  tabs.forEach((b, i) => {
    b.addEventListener("click", () => selectTab(b));
    b.addEventListener("keydown", (e) => {
      const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
      if (!d) return;
      e.preventDefault();
      const next = tabs[(i + d + tabs.length) % tabs.length];
      next.focus(); selectTab(next);
    });
  });
  panel.addEventListener("click", (e) => {
    const sortBtn = e.target.closest("[data-sort]");
    if (sortBtn) {
      const key = sortBtn.dataset.sort;
      if (sortFor(tabOf(), s) === key) s.order = s.order === "desc" ? "asc" : "desc";
      else { s.sort = key; s.order = "desc"; }
      commit();
      return;
    }
    if (e.target.closest("[data-more]")) { load(true); return; }
    if (e.target.closest("[data-reset]")) { resetFilters(); return; }
    if (e.target.closest("[data-retry]")) { load(); return; }
    if (e.target.closest("a, button")) return;
    const tr = e.target.closest("tr[data-href]");
    if (tr && !window.getSelection()?.toString()) location.hash = tr.dataset.href;
  });
  panel.addEventListener("keydown", (e) => {
    const tr = e.target.closest?.("tr[data-href]");
    if (tr && e.key === "Enter" && e.target === tr) location.hash = tr.dataset.href;
  });
  await load();
}

function emptyRadar(tab, s) {
  const n = activeFilters(s);
  if (n) {
    return html`<div class="empty"><h2>Ningún resultado con estos filtros</h2>
      <p>${tab.label}: no hay filas que cumplan ${n === 1 ? "el filtro activo" : `los ${n} filtros activos`}${s.q.trim() ? html` (búsqueda «<span class="mono">${s.q.trim()}</span>»)` : ""}. Puede estar en otra pestaña o haber quedado excluido como ruido: buscalo en su dossier.</p>
      <button class="btn" type="button" data-reset>Limpiar filtros</button></div>`;
  }
  return html`<div class="empty"><h2>Sin ${tab.label.toLowerCase()} en la ventana sincronizada</h2>
    <p>Ninguna ventana de 7 días cumple la regla de este nivel con los filings disponibles.</p></div>`;
}

function buyerCell(c) {
  const bs = [...(c.buyers || [])].sort((a, b) => (Number(b.has_c_level) - Number(a.has_c_level)) || (b.usd - a.usd));
  if (!bs.length) return html`<span class="muted">—</span>`;
  const lead = bs[0];
  const names = lead.owner_names || [];
  const ciks = lead.owner_ciks || [];
  const linkable = names.length === ciks.length && ciks.length > 0;
  const title = (lead.officer_titles || [])[0] || (lead.roles || []).join(", ");
  const rest = bs.length - 1;
  const restC = bs.slice(1).filter((b) => b.has_c_level).length;
  return html`<div class="buyer">
    <div class="buyer__lead">
      ${linkable ? html`<a class="buyer__name" href="#/insider/${cik10(ciks[0])}">${names[0]}</a>` : html`<span class="buyer__name">${names[0] || "—"}</span>`}
      ${names.length > 1 ? html`<span class="owner-more" title="${names.slice(1).join(" · ")}">+${names.length - 1} en el filing</span>` : ""}
      ${lead.has_c_level ? html`<span class="tag tag--clevel">C-level</span>` : ""}
    </div>
    ${title ? html`<span class="buyer__title ${lead.has_c_level ? "buyer__title--c" : ""}" title="${title}">${title}</span>` : ""}
    ${rest ? html`<span class="buyer__rest">+${plural(rest, "comprador", "compradores")}${restC ? ` · ${restC} C-level` : ""}</span>` : ""}
  </div>`;
}

function radarRow(c, tab, siSignal = "") {
  const single = tab.tier === "large_single_buy";
  const identical = !single && c.all_buyers_identical_price;
  return html`<tr class="row-link" data-href="#/company/${c.issuer_cik}" tabindex="0">
    <td class="c-issuer"><div class="issuer"><div class="issuer__top">
      <a class="ticker" href="#/company/${c.issuer_cik}">${c.ticker || "s/ticker"}</a>${issuerTags(c)}${siSignal}</div>
      <span class="issuer__name" title="${c.edgar_name || c.issuer_name}">${c.edgar_name || c.issuer_name}</span></div></td>
    <td class="c-when">${whenCell(c.entry_window_label, c.trigger_acceptance_et)}</td>
    <td class="c-dates hide-md"><span class="dates num">${fmtRange(c.first_tx_date, c.last_tx_date)}</span></td>
    <td class="c-units r"><span class="num">${single ? fmtInt(c.n_units) : fmtInt(c.n_units_ge_10k)}</span>
      ${!single && c.n_units > c.n_units_ge_10k ? html`<span class="sub num">de ${fmtInt(c.n_units)}</span>` : ""}</td>
    <td class="c-usd r"><span class="usd" title="${fmtUsdFull(c.total_usd)}">${fmtUsd(c.total_usd)}</span>
      ${identical ? html`<span class="sub">precio idéntico</span>` : ""}</td>
    <td class="c-buyer">${buyerCell(c)}</td>
    <td class="c-sec hide-lg">${secLink(c.trigger_sec_url, "SEC", "sec")}</td>
  </tr>`;
}

// ------------------------------------------------------------------ view: Company dossier
async function renderCompany(cik, token) {
  view.innerHTML = skeletonPage().s;
  let d, titles;
  let si = null;
  try { [d, titles, si] = await Promise.all([source.company(cik), reasonTitles(), getSuper().catch(() => null)]); }
  catch (e) { if (!stale(token)) view.innerHTML = html`${backButton()}${stateBlock(e)}`.s; return; }
  if (stale(token)) return;
  const i = d.issuer;
  const name = i.edgar_name || i.issuer_name;
  document.title = `${i.ticker || name} — Insider Intelligence`;
  const clusters = [...d.clusters].sort((a, b) => String(b.trigger_acceptance_utc).localeCompare(String(a.trigger_acceptance_utc)));
  const tickers = uniq([i.ticker, ...(i.edgar_tickers || [])]);
  view.innerHTML = html`
    <div class="page-head">
      ${backButton()}
      <span class="eyebrow">Dossier del emisor</span>
      <div class="page-head__top"><h1>${name}</h1>${issuerTags(i)}</div>
      <dl class="facts">
        <div class="fact"><dt>Ticker</dt><dd><span class="ticker">${tickers.join(" · ") || "—"}</span></dd></div>
        <div class="fact"><dt>Bolsa</dt><dd>${uniq(i.edgar_exchanges).join(" · ") || "—"}</dd></div>
        <div class="fact"><dt>Industria (SIC)</dt><dd>${i.sic ? html`<span class="mono">${i.sic}</span> ${i.sic_description || ""}` : "—"}</dd></div>
        <div class="fact"><dt>CIK</dt><dd>${copyButton(i.issuer_cik)}</dd></div>
        ${i.entity_type ? html`<div class="fact"><dt>Tipo</dt><dd>${i.entity_type}</dd></div>` : ""}
      </dl>
      <div class="links">
        ${secLink(d.sec_links.edgar_company_form4, "Form 4 del emisor en EDGAR")}
        ${secLink(d.sec_links.submissions_json, "submissions JSON")}
        <span class="muted">metadatos: ${i.submissions_source || "—"}</span>
      </div>
      <dl class="summary">
        <div><dt>Compras P</dt><dd>${fmtInt(i.n_p_rows)}</dd></div>
        <div><dt>Limpias (L5)</dt><dd class="is-clean">${fmtInt(i.n_clean_rows)}</dd></div>
        <div><dt>Ruido filtrado</dt><dd class="is-noise">${fmtInt(i.n_excluded_rows)}</dd></div>
        <div><dt>USD limpio declarado</dt><dd title="${fmtUsdFull(i.clean_usd)}">${fmtUsd(i.clean_usd)}</dd></div>
        <div><dt>Último filing (ET)</dt><dd>${fmtEt(i.last_acceptance_et, false)}</dd></div>
      </dl>
    </div>

    <section class="section" aria-labelledby="h-clusters">
      <div class="section__head"><h2 class="h2" id="h-clusters">Clusters detectados <span class="count">${fmtInt(clusters.length)}</span></h2>
        <span class="section__aside">episodios de 7 días sobre compras limpias</span></div>
      ${clusters.length ? html`<div class="clusters">${clusters.map((c) => clusterBlock(c))}</div>`
        : html`<p class="empty" style="padding:16px 0">Ninguna ventana de 7 días de este emisor alcanza un nivel publicado.</p>`}
    </section>

    ${priceBlock(i)}

    <section class="section" aria-labelledby="h-tx">
      <div class="section__head"><h2 class="h2" id="h-tx">Transacciones P del emisor</h2>
        <span class="section__aside">montos y precios declarados en cada Form 4</span></div>
      <div class="subtabs" role="tablist" aria-label="Compras limpias o filtradas">
        <button class="tab" role="tab" id="tt-clean" data-ttab="clean" aria-selected="true" aria-controls="tx-panel">Compras Limpias (L5) <span class="tab__n">${fmtInt(d.clean_purchases.length)}</span></button>
        <button class="tab" role="tab" id="tt-noise" data-ttab="noise" aria-selected="false" aria-controls="tx-panel" tabindex="-1">Ruido Filtrado <span class="tab__n">${fmtInt(d.excluded_purchases.length)}</span></button>
      </div>
      <div id="tx-panel" role="tabpanel" aria-labelledby="tt-clean"></div>
    </section>
    ${holdingsBlock(si, i)}`.s;

  const panel = document.getElementById("tx-panel");
  const show = (which) => {
    view.querySelectorAll("[data-ttab]").forEach((b) => {
      const on = b.dataset.ttab === which;
      b.setAttribute("aria-selected", String(on)); b.tabIndex = on ? 0 : -1;
    });
    panel.setAttribute("aria-labelledby", `tt-${which}`);
    panel.innerHTML = (which === "clean" ? cleanTable(d.clean_purchases) : noiseTable(d.excluded_purchases, titles)).s;
  };
  view.querySelectorAll("[data-ttab]").forEach((b) => b.addEventListener("click", () => show(b.dataset.ttab)));
  // Dossiers with no clean purchase (e.g. everything filtered out) open on the evidence.
  show(d.clean_purchases.length || !d.excluded_purchases.length ? "clean" : "noise");
  priceWire();
}

// ---- dossier block: opt-in market price chart (official TradingView embed, web/tradingview.js).
// Hidden when no ticker of the issuer passes the strict check of web/charts.js (validTicker).
function priceBlock(i) {
  const sym = issuerSymbol(i);
  if (!sym) return "";
  return html`<section class="section tv" aria-labelledby="h-tv">
    <div class="section__head"><h2 class="h2" id="h-tv">Cotización de mercado (TradingView)</h2>
      <button class="btn tv__toggle" type="button" id="tv-toggle" data-symbol="${sym}" aria-expanded="false" aria-controls="tv-panel">Ver gráfico de precio</button></div>
    <div class="tv__panel" id="tv-panel" hidden><div class="tv__frame" id="tv-host"></div></div>
    <p class="note tv__note">Gráfico de <span class="mono">${sym}</span> servido por TradingView en tu navegador, sólo si lo abrís: no forma parte de los datos auditados de EDGAR.
      <a href="${tvChartUrl(sym)}" target="_blank" rel="noopener noreferrer">Abrir en TradingView ↗</a></p>
  </section>`;
}
function priceWire() {
  const btn = document.getElementById("tv-toggle");
  if (!btn) return;
  const panel = document.getElementById("tv-panel"), host = document.getElementById("tv-host");
  let unmount = null, themeObs = null;
  const colors = () => {
    const cs = getComputedStyle(root);
    return { background: cs.getPropertyValue("--bg").trim(), grid: cs.getPropertyValue("--line").trim() };
  };
  const mount = () => { unmount?.(); unmount = mountTradingView(host, btn.dataset.symbol, root.dataset.theme, colors()); };
  const close = () => { themeObs?.disconnect(); themeObs = null; unmount?.(); unmount = null; };
  btn.addEventListener("click", () => {
    const open = btn.getAttribute("aria-expanded") !== "true";
    btn.setAttribute("aria-expanded", String(open));
    btn.textContent = open ? "Ocultar gráfico" : "Ver gráfico de precio";
    panel.hidden = !open;
    if (!open) { close(); return; }
    mount();
    // rebuilt from scratch when the theme changes while the chart is open
    themeObs = new MutationObserver(mount);
    themeObs.observe(root, { attributes: true, attributeFilter: ["data-theme"] });
  });
  onLeave(close);
}

function copyButton(value) {
  return html`<button class="copy" type="button" data-copy="${value}" title="Copiar CIK">${value}<span class="copy__icon" aria-hidden="true">copiar</span></button>`;
}

function clusterBlock(c) {
  const accLinks = (accs) => (accs || []).map((a, k) => html`${k ? html`<br>` : ""}${secLink(indexUrl(c, a), a, "mono sec")}`);
  return html`<article class="cluster">
    <div class="cluster__meta">
      ${tierLabel(c.tier)}
      <div><div class="cluster__total" title="${fmtUsdFull(c.total_usd)}">${fmtUsdFull(c.total_usd)}</div>
        <span class="sub">volumen declarado</span></div>
      <dl class="cluster__facts">
        <dt>Compras</dt><dd class="num">${fmtRange(c.first_tx_date, c.last_tx_date)}</dd>
        <dt>Publicación</dt><dd>${whenCell(c.entry_window_label, c.trigger_acceptance_et)}</dd>
        <dt>Unidades</dt><dd><span class="num">${fmtInt(c.n_units_ge_10k)}</span> ≥ $10k <span class="muted">de ${fmtInt(c.n_units)}</span></dd>
        <dt>Filings</dt><dd class="num">${fmtInt(c.n_filings)}</dd>
        ${c.all_buyers_identical_price && c.n_units > 1 ? html`<dt>Precio</dt><dd>idéntico entre compradores</dd>` : ""}
      </dl>
      <div>${secLink(c.trigger_sec_url, "Filing que disparó el nivel")}</div>
      <p class="cluster__rule">Regla: ${prettyRule(c.tier_rule)}</p>
    </div>
    <table class="table table--static">
      <thead><tr><th scope="col">Unidad económica</th><th scope="col">Cargo / rol</th><th scope="col" class="r">USD</th>
        <th scope="col" class="r hide-md">Precios</th><th scope="col" class="hide-md">Fechas</th><th scope="col">Form 4</th></tr></thead>
      <tbody>${(c.buyers || []).map((b) => {
        const names = b.owner_names || [], ciks = b.owner_ciks || [];
        const linked = names.length === ciks.length;
        return html`<tr>
          <td class="full">${names.map((n, k) => html`${k ? html`<br>` : ""}${linked ? html`<a href="#/insider/${cik10(ciks[k])}">${n}</a>` : n}`)}
            ${b.is_joint_filing ? html` <span class="tag" title="Varios reportantes en un mismo Form 4: cuentan como una unidad">joint</span>` : ""}
            ${b.has_shared_vehicle_duplicate ? html` <span class="tag" title="El mismo vehículo indirecto reportado por otro insider: se cuenta una vez">vehículo compartido</span>` : ""}</td>
          <td data-label="Cargo"><span class="${b.has_c_level ? "" : "muted"}">${(b.officer_titles || []).join(" · ") || (b.roles || []).join(", ") || "—"}</span></td>
          <td class="r" data-label="USD"><span class="usd">${fmtUsdFull(b.usd)}</span></td>
          <td class="r hide-md num" data-label="Precios">${(b.prices || []).map(fmtPrice).join(" · ")}</td>
          <td class="hide-md num" data-label="Fechas">${fmtRange(b.first_tx_date, b.last_tx_date)}</td>
          <td data-label="Form 4">${accLinks(b.accessions)}</td>
        </tr>`;
      })}</tbody></table>
  </article>`;
}
function indexUrl(c, acc) { // full-submission .txt -> human-readable filing index page
  const i = (c.accessions || []).indexOf(acc);
  const u = i >= 0 && c.sec_urls ? c.sec_urls[i] : null;
  return u ? u.replace(/\.txt$/, "-index.htm") : null;
}

let detailSeq = 0;
function cleanTable(rows) {
  if (!rows.length) return html`<div class="empty"><h2>Sin compras limpias en la ventana</h2><p>Todas las compras P de este emisor quedaron filtradas: revisá la pestaña Ruido Filtrado.</p></div>`;
  return html`<table class="table"><thead><tr>
      <th scope="col">Fecha compra</th><th scope="col">Aceptación (ET)</th><th scope="col" class="r hide-md">Lag</th>
      <th scope="col">Ejecutivo · cargo</th><th scope="col" class="r">Acciones</th><th scope="col" class="r">Precio</th>
      <th scope="col" class="r">Monto USD</th><th scope="col" class="hide-md">Tenencia</th><th scope="col">Detalle</th></tr></thead>
    <tbody>${rows.map((x) => {
      const id = `d${++detailSeq}`;
      const hasFn = !!x.footnote_excerpt;
      return html`<tr>
        <td class="full"><span class="num">${fmtDate(x.transaction_date)}</span>${x.cluster_tier ? html`<span class="sub">${TIER_LABEL[x.cluster_tier]}</span>` : ""}</td>
        <td class="full">${whenCell(windowOf(x.acceptance_datetime_et), x.acceptance_datetime_et)}</td>
        <td class="r hide-md num" data-label="Lag">${isNil(x.effective_lag_days) ? "—" : `${x.effective_lag_days} d`}</td>
        <td class="full">${ownersCompact(x.owners)}</td>
        <td class="r" data-label="Acciones"><span class="num">${fmtShares(x.shares)}</span></td>
        <td class="r" data-label="Precio"><span class="num">${fmtPrice(x.price_per_share)}</span></td>
        <td class="r" data-label="Monto USD"><span class="usd">${fmtUsdFull(x.value_usd)}</span></td>
        <td class="hide-md" data-label="Tenencia" title="${x.nature_of_ownership || ""}">${x.direct_or_indirect === "I" ? "Indirecta" : x.direct_or_indirect === "D" ? "Directa" : "—"}</td>
        <td class="full"><div class="cell-stack">${secLink(x.sec_index_url || x.sec_url, "Form 4 en SEC.gov")}
          ${hasFn || (x.owners || []).length > 1 ? disclose(id, hasFn ? "Footnote literal" : "Reportantes") : ""}</div></td>
      </tr>${hasFn || (x.owners || []).length > 1 ? detailRow(id, 9, html`<div class="citations">
          ${hasFn ? html`<div class="cite"><div class="cite__head"><span class="cite__src">footnotes de la transacción</span></div>
            <blockquote class="cite__quote">${x.footnote_excerpt}</blockquote></div>` : ""}${ownersFull(x.owners)}</div>`) : ""}`;
    })}</tbody></table>`;
}

function noiseTable(rows, titles) {
  if (!rows.length) return html`<div class="empty"><h2>Ninguna compra P descartada</h2><p>Todas las compras P de este emisor en la ventana pasaron las reglas.</p></div>`;
  return html`<table class="table"><thead><tr>
      <th scope="col">Fecha compra</th><th scope="col">Aceptación (ET)</th><th scope="col">Ejecutivo · cargo</th>
      <th scope="col" class="r hide-md">Acciones</th><th scope="col" class="r hide-md">Precio</th><th scope="col" class="r">Monto USD</th>
      <th scope="col">Motivos de exclusión</th><th scope="col">Form 4</th></tr></thead>
    <tbody>${rows.map((x, k) => {
      const id = `d${++detailSeq}`;
      const open = k === 0;
      return html`<tr>
        <td class="full"><span class="num">${fmtDate(x.transaction_date)}</span></td>
        <td class="full">${whenCell(windowOf(x.acceptance_datetime_et), x.acceptance_datetime_et)}</td>
        <td class="full">${ownersCompact(x.owners)}</td>
        <td class="r hide-md" data-label="Acciones"><span class="num">${fmtShares(x.shares)}</span></td>
        <td class="r hide-md" data-label="Precio"><span class="num">${fmtPrice(x.price_per_share)}</span></td>
        <td class="r" data-label="Monto USD"><span class="usd">${fmtUsdFull(x.value_usd)}</span></td>
        <td class="full"><div class="cell-stack">${reasonTags(x.exclusion_reasons, titles)}${disclose(id, "Evidencia literal", open)}</div></td>
        <td class="full">${secLink(x.sec_index_url || x.sec_url, "SEC.gov")}</td>
      </tr>${detailRow(id, 8, html`<div class="citations citations--noise"><ul class="cite-list">
        ${(x.exclusion_evidence || []).map((e) => citation(e, titles))}</ul>${ownersFull(x.owners)}</div>`, open)}`;
    })}</tbody></table>`;
}

// ------------------------------------------------------------------ view: Insider profile
async function renderInsider(cik, token) {
  view.innerHTML = skeletonPage().s;
  let d, titles;
  try { [d, titles] = await Promise.all([source.insider(cik), reasonTitles()]); }
  catch (e) { if (!stale(token)) view.innerHTML = html`${backButton()}${stateBlock(e)}`.s; return; }
  if (stale(token)) return;
  const p = d.insider;
  document.title = `${p.owner_name} — Insider Intelligence`;
  const all = [...d.clean_purchases.map((x) => ({ ...x, clean: true })), ...d.excluded_purchases.map((x) => ({ ...x, clean: false }))]
    .sort((a, b) => String(b.acceptance_datetime_utc).localeCompare(String(a.acceptance_datetime_utc)));
  view.innerHTML = html`
    <div class="page-head">
      ${backButton()}
      <span class="eyebrow">Perfil del insider · reporting owner</span>
      <div class="page-head__top"><h1>${p.owner_name}</h1>${p.is_c_level ? html`<span class="tag tag--clevel">C-level</span>` : ""}</div>
      <dl class="facts">
        <div class="fact"><dt>CIK</dt><dd>${copyButton(p.owner_cik)}</dd></div>
        <div class="fact"><dt>Roles</dt><dd>${(p.roles || []).join(", ") || "—"}</dd></div>
        <div class="fact"><dt>Cargos declarados</dt><dd>${(p.officer_titles || []).join(" · ") || "—"}</dd></div>
        <div class="fact"><dt>Empresas</dt><dd>${(p.issuer_ciks || []).map((c, k) => html`${k ? " · " : ""}<a href="#/company/${c}"><span class="ticker">${p.tickers?.[k] || "s/ticker"}</span></a> <span class="muted">${p.issuer_names?.[k] || ""}</span>`)}</dd></div>
      </dl>
      <div class="links">${secLink(d.sec_links.edgar_owner_filings, "Filings del reportante en EDGAR")}</div>
      <dl class="summary">
        <div><dt>Compras P</dt><dd>${fmtInt(p.n_p_rows)}</dd></div>
        <div><dt>Limpias (L5)</dt><dd class="is-clean">${fmtInt(p.n_clean_rows)}</dd></div>
        <div><dt>Filtradas</dt><dd class="is-noise">${fmtInt(p.n_excluded_rows)}</dd></div>
        <div><dt>USD limpio declarado</dt><dd title="${fmtUsdFull(p.clean_usd)}">${fmtUsd(p.clean_usd)}</dd></div>
      </dl>
    </div>
    <section class="section" aria-labelledby="h-itx">
      <div class="section__head"><h2 class="h2" id="h-itx">Transacciones P <span class="count">${fmtInt(all.length)}</span></h2>
        <span class="section__aside">orden cronológico por aceptación en EDGAR</span></div>
      <table class="table"><thead><tr>
        <th scope="col">Estado</th><th scope="col">Empresa</th><th scope="col">Fecha compra</th><th scope="col">Aceptación (ET)</th>
        <th scope="col" class="r hide-md">Acciones</th><th scope="col" class="r hide-md">Precio</th><th scope="col" class="r">Monto USD</th>
        <th scope="col">Detalle</th></tr></thead>
      <tbody>${all.map((x) => {
        const id = `d${++detailSeq}`;
        const hasDetail = x.clean ? !!x.footnote_excerpt : true;
        return html`<tr>
          <td class="full">${x.clean ? html`<span class="status-clean">limpia</span>${x.cluster_tier ? html`<span class="sub">${TIER_LABEL[x.cluster_tier]}</span>` : ""}`
            : reasonTags(x.exclusion_reasons, titles)}</td>
          <td class="full"><a href="#/company/${x.issuer_cik}"><span class="ticker">${x.ticker || "s/ticker"}</span></a><span class="sub">${x.issuer_name}</span></td>
          <td data-label="Fecha compra"><span class="num">${fmtDate(x.transaction_date)}</span></td>
          <td class="full">${whenCell(windowOf(x.acceptance_datetime_et), x.acceptance_datetime_et)}</td>
          <td class="r hide-md" data-label="Acciones"><span class="num">${fmtShares(x.shares)}</span></td>
          <td class="r hide-md" data-label="Precio"><span class="num">${fmtPrice(x.price_per_share)}</span></td>
          <td class="r" data-label="Monto USD"><span class="usd">${fmtUsdFull(x.value_usd)}</span></td>
          <td class="full"><div class="cell-stack">${secLink(x.sec_index_url || x.sec_url, "Form 4 en SEC.gov")}
            ${hasDetail ? disclose(id, x.clean ? "Footnote literal" : "Evidencia literal") : ""}</div></td>
        </tr>${hasDetail ? detailRow(id, 8, x.clean
          ? html`<div class="citations"><div class="cite"><blockquote class="cite__quote">${x.footnote_excerpt}</blockquote></div></div>`
          : html`<div class="citations citations--noise"><ul class="cite-list">${(x.exclusion_evidence || []).map((e) => citation(e, titles))}</ul></div>`) : ""}`;
      })}</tbody></table>
    </section>`.s;
}

// ------------------------------------------------------------------ view: Funnel & methodology
function funnelStep(r, max, prev) {
  const pct = max ? (100 * r.value) / max : 0;
  // A conversion rate only makes sense between steps measured in the same unit.
  const base = r.of || (prev && prev.unit === r.unit ? prev : null);
  const conv = base && base.value ? (100 * r.value) / base.value : null;
  return html`<div class="fstep">
    <div class="fstep__label">${r.label}${r.note ? html`<small>${r.note}</small>` : ""}</div>
    <div class="fstep__track" role="img" aria-label="${r.label}: ${fmtInt(r.value)} ${r.unit}"><div class="fstep__fill ${r.cls || ""}" style="width:${pct.toFixed(2)}%"></div></div>
    <div class="fstep__v"><b>${fmtInt(r.value)}</b><small>${r.unit}</small>${conv !== null ? html`<small>${conv.toFixed(1)} % ${r.of ? r.ofLabel : "del paso previo"}</small>` : ""}</div>
  </div>`;
}
function rankRow(r, max, cls = "") {
  return html`<div class="rank">
    <div class="rank__label">${r.label}${r.note ? html`<small>${r.note}</small>` : ""}</div>
    <div class="rank__v">${fmtInt(r.value)}${r.unit ? html`<small>${r.unit}</small>` : ""}</div>
    <div class="rank__track" aria-hidden="true"><div class="rank__fill ${r.cls || cls}" style="width:${max ? ((100 * r.value) / max).toFixed(2) : 0}%"></div></div>
  </div>`;
}

async function renderFunnel(_m, token) {
  view.innerHTML = skeletonPage().s;
  let f;
  try { f = await getFunnel(); } catch (e) { if (!stale(token)) view.innerHTML = stateBlock(e).s; return; }
  if (stale(token)) return;
  document.title = "Embudo y metodología — Insider Intelligence";
  const sec = f.sections;
  const hl = f.headline;
  const nClusters = ["primary_cluster", "watch_cluster_2", "flagged_identical_price"].reduce((a, t) => a + (hl.clusters[t] || 0), 0);
  const main = [
    { label: "Form 4 / 4/A inspeccionados", value: hl.form4_inspected, unit: "filings" },
    { label: "Con compras P no-derivadas", value: hl.form4_with_p, unit: "filings" },
    { label: "Filas P crudas (L0)", value: hl.p_rows_raw, unit: "filas" },
    { label: "Compras limpias", note: "L5 + ordinaria + lag ≤ 15 d + versión vigente", value: hl.p_rows_clean, unit: "filas", cls: "fstep__fill--clean", of: { value: hl.p_rows_raw }, ofLabel: "de L0" },
    { label: "Clusters (≥ 2 unidades ≥ $10k)", note: `${fmtInt(hl.clusters.primary_cluster)} primarios · ${fmtInt(hl.clusters.watch_cluster_2)} en observación · ${fmtInt(hl.clusters.flagged_identical_price)} precio idéntico`, value: nClusters, unit: "episodios", cls: "fstep__fill--ink" },
  ];
  const levels = sec.p_rows || [];
  const reasons = (sec.exclusion_reason || []).filter((r) => r.n_rows > 0).sort((a, b) => b.n_rows - a.n_rows)
    .map((r) => ({ label: REASON_LABEL[r.step] || r.step, note: prettyRule(r.label), value: r.n_rows, unit: `${fmtInt(r.n_filings)} filings` }));
  const tiers = (sec.clusters || []).filter((r) => TIER_LABEL[r.step])
    .map((r) => ({ label: TIER_LABEL[r.step], value: r.n_rows, unit: `${fmtInt(r.n_issuers)} emisores`, cls: r.step === "primary_cluster" ? "rank__fill--clean" : "rank__fill--neutral" }));
  const episodes = (sec.clusters || []).filter((r) => !TIER_LABEL[r.step]);
  const files = Object.fromEntries((sec.filings || []).map((r) => [r.step, r.n_filings || 0]));

  view.innerHTML = html`
    <div class="page-head">
      <span class="eyebrow">Embudo de transparencia · ventana <span class="mono">${f.window.start} → ${f.window.end}</span> · ${f.window.days} días</span>
      <h1>De ${fmtInt(hl.form4_inspected)} Form 4 a ${fmtInt(hl.p_rows_clean)} compras limpias</h1>
      <p class="lede">${fmtPct(hl.noise_filtered_pct)} de las compras P declaradas no pasan las reglas publicadas. Cada descarte conserva sus motivos y la evidencia literal del Form 4.</p>
    </div>

    <section class="section" aria-labelledby="h-main">
      <div class="section__head"><h2 class="h2" id="h-main">Embudo del sync actual</h2>
        <span class="section__aside">escala lineal común; las unidades cambian entre pasos</span></div>
      <div class="funnel">${main.map((r, k) => funnelStep(r, main[0].value, k ? main[k - 1] : null))}</div>
      <p class="note">Descubiertos ${fmtInt(files.discovered)} (${fmtInt(files.from_daily_index)} vía índices diarios, ${fmtInt(files.from_atom_only)} sólo vía feed Atom intradía) ·
        descargas fallidas ${fmtInt(files.fetch_failed)} · XML inutilizable ${fmtInt(files.xml_unusable)} · excepciones del parser ${fmtInt(files.parse_exception)}.</p>
    </section>

    <div class="split section">
      <section aria-labelledby="h-levels">
        <div class="section__head"><h2 class="h2" id="h-levels">Filas P por nivel</h2><span class="section__aside">acumulativo</span></div>
        <table class="table table--static levels"><thead><tr><th scope="col">Nivel</th><th scope="col" class="r">Filas</th><th scope="col" class="r">Δ</th><th scope="col" class="r">Emisores</th></tr></thead>
          <tbody>${levels.map((r, k) => {
            const d = k ? r.n_rows - levels[k - 1].n_rows : null;
            const last = k === levels.length - 1;
            return html`<tr><td class="full">${prettyRule(r.label)}<span class="minibar" aria-hidden="true"><span class="${last ? "is-clean" : ""}" style="width:${levels[0].n_rows ? ((100 * r.n_rows) / levels[0].n_rows).toFixed(2) : 0}%"></span></span></td>
              <td class="r" data-label="Filas"><span class="num">${fmtInt(r.n_rows)}</span></td>
              <td class="r" data-label="Δ"><span class="num ${d ? "delta" : "muted"}">${d === null ? "—" : d ? `−${fmtInt(-d)}` : "0"}</span></td>
              <td class="r" data-label="Emisores"><span class="num">${fmtInt(r.n_issuers)}</span></td></tr>`;
          })}</tbody></table>
      </section>
      <section aria-labelledby="h-reasons">
        <div class="section__head"><h2 class="h2" id="h-reasons">Ruido filtrado por motivo</h2><span class="section__aside">una fila puede tener varios motivos</span></div>
        ${reasons.length ? html`<div class="ranking">${reasons.map((r) => rankRow(r, reasons[0].value))}</div>` : html`<p class="empty">Sin descartes.</p>`}
      </section>
    </div>

    <section class="section" aria-labelledby="h-tiers">
      <div class="section__head"><h2 class="h2" id="h-tiers">Niveles publicados</h2>
        <span class="section__aside">${episodes.map((r) => `${r.label}: ${fmtInt(r.n_rows)}`).join(" · ")}</span></div>
      <div class="ranking" style="max-width:720px">${tiers.map((r) => rankRow(r, Math.max(...tiers.map((t) => t.value), 1)))}</div>
    </section>

    <section class="section" aria-labelledby="h-method">
      <div class="section__head"><h2 class="h2" id="h-method">Nota metodológica</h2></div>
      <div class="method">
        <article class="article">
          <h3>En tiempo real: qué hace este filtro</h3>
          <p>Lee los Form 4 y 4/A publicados en EDGAR (índices diarios más el feed intradía), los parsea con el parser congelado del estudio
            y descarta el ruido estructural de las compras código P: planes 10b5-1 (footnote o casilla), planes automáticos (DRIP, ESPP, 16a-3(g)),
            colocaciones y ofertas públicas, fondos y BDC, reportantes que sólo son 10% owners, acciones fraccionarias, filings tardíos y versiones
            reemplazadas por un 4/A. Después agrupa compras de distintos insiders del mismo emisor en ventanas de 7 días y las clasifica con reglas fijas.</p>
          <h3>El reloj de publicación</h3>
          <p class="pull">La hora mostrada es la <em>ACCEPTANCE-DATETIME</em> del filing en hora de Nueva York: el instante en que la información
            se hizo pública. Un filing aceptado antes de las 09:00 ET de un día hábil (<strong>Pre-market</strong>) llega antes de la apertura de esa misma sesión.</p>
          <h3>Qué encontró el estudio 2016–2022</h3>
          <p>In-sample, con protocolo pre-registrado y sin precios posteriores a 2022: en los clusters primarios, el componente más robusto fue el
            <em>salto de apertura</em> posterior a la publicación, del cierre previo a la apertura de la sesión de entrada. Ese tramo ocurre antes de que
            se pueda operar sobre el filing, así que no es capturable. Ninguno de los 4 alfas primarios a 20 y 60 sesiones fue distinto de cero tras
            corregir por multiplicidad (Holm, FWER 5 %), y el período 2023–2026 sigue cerrado como holdout fuera de muestra.</p>
          <p><a href="#/research">Ver el estudio completo: anatomía del retorno, alfas, clusters vs. individuales y sesgo de supervivencia →</a></p>
          <h3>Qué no hace</h3>
          <p>No promete alfa a 20–60 días, no emite recomendaciones de inversión, no calcula scores y no usa precios de mercado: los montos son los
            declarados en cada Form 4 y cada fila enlaza a su filing oficial en SEC.gov.</p>
          ${f.not_applied?.length ? html`<p class="fine">No aplicado en esta capa: ${f.not_applied.join(" · ")}</p>` : ""}
        </article>
        <aside aria-label="Reglas de los niveles">
          <span class="eyebrow">Reglas de los niveles</span>
          <dl class="deflist">${Object.entries(f.rules.tiers).map(([t, rule]) => html`<div><dt>${tierLabel(t)}</dt><dd>${prettyRule(rule)}</dd></div>`)}</dl>
        </aside>
      </div>
    </section>`.s;
}

// ------------------------------------------------------------------ view: Study 2016–2022
// Every figure comes from GET /api/research (data/research.json in static mode), which copies
// docs/t4b_empirical_results_2016_2022.md literally: numbers travel as the report's own strings
// ("+1.10", "0.9140", "5.7e-05"). This view only swaps the decimal point for a comma and never
// rounds, so the page and the report cannot disagree. Charts are plain HTML/CSS + one inline SVG.
let researchCache = null;
function getResearch() {
  if (!researchCache) researchCache = source.research().catch((e) => { researchCache = null; throw e; });
  return researchCache;
}

const NB = " ";
const SUP = { "-": "⁻", 0: "⁰", 1: "¹", 2: "²", 3: "³", 4: "⁴", 5: "⁵", 6: "⁶", 7: "⁷", 8: "⁸", 9: "⁹" };
const groupEs = (n) => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
const ri = (n) => (isNil(n) ? "—" : groupEs(n)); // 1082 -> "1.082"
function rv(s) { // literal report number -> es display, digits untouched ("-0.43" -> "−0,43")
  if (isNil(s)) return "—";
  const [m, e] = String(s).toLowerCase().split("e");
  const body = m.replace("-", "−").replace(".", ",");
  return e === undefined ? body : `${body}×10${[...String(Number(e))].map((c) => SUP[c] || "").join("")}`;
}
const rp = (s) => (isNil(s) ? "—" : `${rv(s)}${NB}%`);
const fv = (s) => Number.parseFloat(s);
// Report prose keeps its Markdown `code` spans: render them as mono text (still escaped).
const mdCode = (s) => html`${String(s || "").split("`").map((t, i) => (i % 2 ? html`<span class="mono">${t}</span>` : t))}`;
const sig = (p) => fv(p) < 0.05;
const hLabel = (h) => `H${NB}=${NB}${h}`;
const tp = (t, p) => html`<span class="num">t${NB}=${NB}${rv(t)}</span> <span class="muted num">p${NB}=${NB}${rv(p)}</span>`;

// ---- small chart kit (CSS bars on a shared linear scale; colour = meaning, never decoration)
function niceStep(span) {
  const raw = span / 6, mag = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 2.5, 5, 10].map((k) => k * mag).find((s) => s >= raw) || raw;
}
function linScale(values) {
  const lo0 = Math.min(0, ...values), hi0 = Math.max(0, ...values);
  const step = niceStep(hi0 - lo0 || 1);
  const lo = Math.floor(lo0 / step) * step, hi = Math.ceil(hi0 / step) * step;
  const x = (v) => (100 * (v - lo)) / (hi - lo || 1);
  const ticks = [];
  for (let v = lo; v <= hi + step / 2; v += step) ticks.push(Math.round(v * 1e6) / 1e6);
  return { x, ticks };
}
const pos = (v) => `${Math.min(100, Math.max(0, v)).toFixed(2)}%`;
function dvRow(r, sc) {
  const z = sc.x(0), v = sc.x(r.v);
  const left = Math.min(z, v), width = Math.max(Math.abs(v - z), 0.35);
  return html`<div class="dv ${r.cls || ""}">
    <div class="dv__label">${r.label}${r.sub ? html`<small>${r.sub}</small>` : ""}</div>
    <div class="dv__track" role="img" aria-label="${r.aria}">
      ${sc.ticks.map((t) => html`<span class="dv__grid ${t === 0 ? "dv__grid--zero" : ""}" style="left:${pos(sc.x(t))}"></span>`)}
      <span class="dv__bar" style="left:${pos(left)};width:${width.toFixed(2)}%"></span>
      ${r.ci ? html`<span class="dv__ci" style="left:${pos(sc.x(fv(r.ci[0])))};width:${(sc.x(fv(r.ci[1])) - sc.x(fv(r.ci[0]))).toFixed(2)}%"></span>` : ""}
    </div>
    <div class="dv__v"><b>${r.valueText}</b>${r.note ? html`<small>${r.note}</small>` : ""}</div>
  </div>`;
}
const dvAxis = (sc, unit = "%") => html`<div class="dv dv--axis" aria-hidden="true"><span></span>
  <div class="dv__axis">${sc.ticks.map((t) => html`<span style="left:${pos(sc.x(t))}">${rv(String(t))}${t === 0 ? "" : unit}</span>`)}</div><span></span></div>`;

function tabsWire(container, onSelect) { // roving-tabindex tablist (same pattern as the radar)
  const tabs = [...container.querySelectorAll('[role="tab"]')];
  const select = (b) => {
    tabs.forEach((x) => { const on = x === b; x.setAttribute("aria-selected", String(on)); x.tabIndex = on ? 0 : -1; });
    onSelect(b);
  };
  tabs.forEach((b, i) => {
    b.addEventListener("click", () => select(b));
    b.addEventListener("keydown", (e) => {
      const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
      if (!d) return;
      e.preventDefault();
      const next = tabs[(i + d + tabs.length) % tabs.length];
      next.focus(); select(next);
    });
  });
  return select;
}
function segWire(group, onSelect) {
  const bs = [...group.querySelectorAll("button")];
  bs.forEach((b) => b.addEventListener("click", () => {
    bs.forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    onSelect(b);
  }));
}

// ---- section builders
const ANATOMY_CHART = ["pre_filing", "open_gap", "bhar_20", "bhar_60"];
function anatomyChart(R) {
  const rows = R.return_anatomy.rows.filter((r) => ANATOMY_CHART.includes(r.id))
    .sort((a, b) => ANATOMY_CHART.indexOf(a.id) - ANATOMY_CHART.indexOf(b.id));
  const sc = linScale(rows.flatMap((r) => r.ci95.map(fv)));
  return html`<div class="dvchart">${rows.map((r) => {
    const s = sig(r.p);
    const gap = r.id === "open_gap";
    return dvRow({
      v: fv(r.mean), ci: r.ci95,
      cls: gap ? "dv--pre" : s ? "dv--ink" : "dv--noise-ish",
      label: html`${r.label}`,
      sub: html`${r.capturable ? html`<span class="cap cap--yes">ejecutable</span>` : gap
        ? html`<span class="win win--pre">Pre-market</span> <span class="cap">no capturable</span>` : html`<span class="cap">no capturable</span>`}
        <span class="muted num">n${NB}=${NB}${ri(r.n)}</span>`,
      aria: `${r.label}: media ${rp(r.mean)}, IC 95 % ${rp(r.ci95[0])} a ${rp(r.ci95[1])}, t ${rv(r.t)}, p ${rv(r.p)}`,
      valueText: rp(r.mean),
      note: html`${tp(r.t, r.p)}<span class="sigtag ${s ? "sigtag--on" : ""}">${s ? "significativo" : "dentro del ruido"}</span>`,
    }, sc);
  })}${dvAxis(sc)}</div>`;
}

const SR_SERIES = [["EW", 20], ["EW", 60], ["ADDV", 20], ["ADDV", 60]];
function sharpeSvg(R, sel) {
  const rows = R.ctpr.costs.rows;
  const W = 360, H = 196, L = 30, Rm = 14, T = 16, B = 30;
  const ymax = Math.ceil(Math.max(...rows.map((r) => fv(r.sharpe))) * 10) / 10;
  const x = (bps) => L + (bps / 100) * (W - L - Rm);
  const y = (s) => T + (1 - s / ymax) * (H - T - B);
  const costs = [...new Set(rows.map((r) => r.cost_bps))];
  const series = SR_SERIES.map(([w, h]) => ({ w, h, pts: rows.filter((r) => r.weights === w && r.h === h) }));
  const yt = []; for (let v = 0; v <= ymax + 1e-9; v += 0.2) yt.push(Math.round(v * 10) / 10);
  const path = (pts) => pts.map((r, i) => `${i ? "L" : "M"}${x(r.cost_bps).toFixed(1)},${y(fv(r.sharpe)).toFixed(1)}`).join("");
  const on = series.find((s) => s.w === sel[0] && s.h === sel[1]);
  return html`<svg class="srchart" viewBox="0 0 ${W} ${H}" role="img"
      aria-label="Sharpe anual ${on.w} ${hLabel(on.h)} por costo: ${on.pts.map((r) => `${r.cost_bps} bps ${rv(r.sharpe)}`).join(", ")}">
    ${yt.map((v) => html`<line class="srchart__grid" x1="${L}" x2="${W - Rm}" y1="${y(v)}" y2="${y(v)}"></line>
      <text class="srchart__tick" x="${L - 6}" y="${y(v) + 3.5}" text-anchor="end">${rv(v.toFixed(1))}</text>`)}
    ${costs.map((c) => html`<text class="srchart__tick" x="${x(c)}" y="${H - 12}" text-anchor="middle">${c}</text>`)}
    <text class="srchart__tick" x="${L}" y="${H - 0.5}">costo round-trip (bps) →</text>
    ${series.filter((s) => s !== on).map((s) => html`<path class="srchart__ln" d="${path(s.pts)}"></path>`)}
    <path class="srchart__ln srchart__ln--on" d="${path(on.pts)}"></path>
    ${on.pts.map((r) => html`<circle class="srchart__dot" cx="${x(r.cost_bps)}" cy="${y(fv(r.sharpe))}" r="3.2"></circle>
      <text class="srchart__v" x="${x(r.cost_bps)}" y="${y(fv(r.sharpe)) - 9}" text-anchor="middle">${rv(r.sharpe)}</text>`)}
  </svg>`;
}
function sharpeTable(R, sel) {
  const pts = R.ctpr.costs.rows.filter((r) => r.weights === sel[0] && r.h === sel[1]);
  return html`<table class="table table--static mini"><thead><tr><th scope="col">Costo</th><th scope="col" class="r">Sharpe</th>
    <th scope="col" class="r"><span class="greek">α</span> 7F neto</th><th scope="col" class="r">t <span class="greek">α</span></th><th scope="col" class="r">DSR</th></tr></thead>
    <tbody>${pts.map((r) => html`<tr><td class="num">${r.cost_bps}${NB}bps</td><td class="r num">${rv(r.sharpe)}</td>
      <td class="r num">${rp(r.alpha_net_annual)}</td><td class="r num">${rv(r.t_alpha)}</td><td class="r num">${rv(r.dsr)}</td></tr>`)}</tbody></table>`;
}

const MODEL_LABEL = { capm: "CAPM", ff5: "FF5", ff5_mom_strev: "7 factores" };
function h1Panel(R) {
  const fam = R.ctpr.primary_family;
  return html`
    <p class="panel-lede">Hipótesis primaria: la deriva ejecutable de los eventos primarios tiene alfa ≠ 0 en un portafolio de calendario
      (CTPR diario) contra 7 factores. Familia de 4 tests corregida por ${fam.method}.</p>
    <table class="table table--static rtable"><thead><tr><th scope="col">Pesos</th><th scope="col">Horizonte</th>
      <th scope="col" class="r"><span class="greek">α</span> anual</th><th scope="col">t · umbral |t| ≥ 1,96</th><th scope="col" class="r">p crudo</th>
      <th scope="col" class="r">p Holm</th><th scope="col">Lectura</th></tr></thead>
      <tbody>${fam.rows.map((r) => html`<tr>
        <td class="full"><b>${r.weights}</b> <span class="muted">${r.weights === "EW" ? "equiponderado" : "ADDV 60 d, tope 10 %"}</span></td>
        <td data-label="Horizonte" class="num">${hLabel(r.h)} sesiones</td>
        <td data-label="α anual" class="r num">${rp(r.alpha_annual)}</td>
        <td data-label="t" class="tcell">${tMeter(r.t)}</td>
        <td data-label="p crudo" class="r num">${rv(r.p_raw)}</td>
        <td data-label="p Holm" class="r num"><b>${rv(r.p_holm)}</b></td>
        <td data-label="Lectura">${sig(r.p_holm) ? html`<span class="sigtag sigtag--on">≠ 0</span>` : html`<span class="sigtag">no distinto de 0</span>`}</td></tr>`)}</tbody></table>
    <p class="note">${R.ctpr.notes}</p>
    <details class="more-data"><summary>Los ${R.ctpr.regressions.length} modelos (CAPM, FF5 y 7 factores) con sus betas</summary>
      <table class="table table--static rtable"><thead><tr><th scope="col">Pesos · H</th><th scope="col">Modelo</th><th scope="col" class="r">Días</th>
        <th scope="col" class="r"><span class="greek">α</span> diario (bps)</th><th scope="col" class="r"><span class="greek">α</span> anual</th><th scope="col" class="r">t</th><th scope="col" class="r">p</th>
        <th scope="col" class="r">R²</th><th scope="col" class="r hide-md"><span class="greek">β</span> Mkt</th><th scope="col" class="r hide-md"><span class="greek">β</span> SMB</th><th scope="col" class="r hide-md"><span class="greek">β</span> HML</th>
        <th scope="col" class="r hide-md"><span class="greek">β</span> Mom</th><th scope="col" class="r hide-md"><span class="greek">β</span> ST_Rev</th></tr></thead>
        <tbody>${R.ctpr.regressions.map((r) => html`<tr class="${r.model === "ff5_mom_strev" ? "is-primary" : ""}">
          <td class="full num">${r.weights} · ${hLabel(r.h)}</td><td data-label="Modelo">${MODEL_LABEL[r.model] || r.model} <span class="muted mono">${r.model}</span></td>
          <td data-label="Días" class="r num">${ri(r.days)}</td><td data-label="α diario (bps)" class="r num">${rv(r.alpha_daily_bps)}</td>
          <td data-label="α anual" class="r num">${rp(r.alpha_annual)}</td><td data-label="t" class="r num">${rv(r.t)}</td><td data-label="p" class="r num">${rv(r.p)}</td>
          <td data-label="R²" class="r num">${rv(r.r2)}</td>
          ${["beta_mkt", "beta_smb", "beta_hml", "beta_mom", "beta_st_rev"].map((k) => html`<td class="r num hide-md hide-sm">${rv(r[k])}</td>`)}</tr>`)}</tbody></table>
    </details>`;
}
function tMeter(t) { // |t| on a 0–4 scale with the 1,96 two-sided 5 % reference
  const v = Math.min(Math.abs(fv(t)), 4) / 4 * 100;
  return html`<span class="tmeter" role="img" aria-label="t = ${rv(t)}"><span class="tmeter__track"><span class="tmeter__fill ${Math.abs(fv(t)) >= 1.96 ? "is-on" : ""}" style="width:${v.toFixed(1)}%"></span>
    <span class="tmeter__ref" style="left:${(1.96 / 4 * 100).toFixed(1)}%"></span></span><span class="num">${rv(t)}</span></span>`;
}

function h2Panel(R) {
  const I = R.incremental;
  const main = I.matched_differential.filter((r) => r.matching === "1:1" && (r.h === 20 || r.h === 60));
  const rest = I.matched_differential.filter((r) => !main.includes(r));
  const unbalanced = I.balance_1to1.filter((b) => Math.abs(fv(b.smd_after)) >= 0.1);
  const diffRow = (r) => html`<tr>
    <td class="full num"><b>${r.matching}</b> · ${hLabel(r.h)}</td><td data-label="Pares" class="r num">${ri(r.pairs)}</td>
    <td data-label="BHAR cluster" class="r num">${rp(r.bhar_cluster)}</td><td data-label="BHAR control" class="r num">${rp(r.bhar_control)}</td>
    <td data-label="Diferencia media" class="r num"><b>${rp(r.diff_mean)}</b></td><td data-label="Mediana" class="r num hide-sm">${rp(r.diff_median)}</td>
    <td data-label="t" class="r num">${rv(r.t)}</td><td data-label="p" class="r num">${rv(r.p)}</td>
    <td data-label="p Wilcoxon" class="r num hide-sm">${rv(r.p_wilcoxon)}</td><td data-label="p permutación" class="r num hide-sm">${rv(r.p_permutation)}</td></tr>`;
  const head = html`<thead><tr><th scope="col">Matching · H</th><th scope="col" class="r">Pares</th><th scope="col" class="r">BHAR cluster</th>
    <th scope="col" class="r">BHAR control</th><th scope="col" class="r">Diferencia media</th><th scope="col" class="r">Mediana</th>
    <th scope="col" class="r">t</th><th scope="col" class="r">p</th><th scope="col" class="r">p Wilcoxon</th><th scope="col" class="r">p permutación</th></tr></thead>`;
  return html`
    <p class="panel-lede">¿Un cluster informa más que una compra individual comparable? Cada cluster se empareja con compras de un solo insider
      (M₂ limpio, sin otra compra multi-unidad a ±30 sesiones) del mismo trimestre. ${I.matching.method}.</p>
    <dl class="summary summary--tight">
      <div><dt>Clusters emparejados 1:1</dt><dd>${ri(I.matching.matched_1to1)}<small>de ${ri(I.matching.clusters)}</small></dd></div>
      <div><dt>M₂ limpio</dt><dd>${ri(I.m2_clean)}<small>de ${ri(I.controls_investable)} controles</small></dd></div>
      <div><dt>1:3 completos</dt><dd>${ri(I.matching.matched_1to3_full)}<small>${ri(I.matching.matched_1to3_any)} con ≥ 1</small></dd></div>
    </dl>
    <h3 class="h3">Diferencial emparejado de BHAR (cluster − media de sus controles)</h3>
    <table class="table table--static rtable">${head}<tbody>${main.map(diffRow)}</tbody></table>
    <p class="note">Pares con BHAR disponible a cada horizonte (censura del holdout y series incompletas).</p>
    <details class="more-data"><summary>Otros horizontes (H = 1, 5) y emparejamiento 1:3</summary>
      <table class="table table--static rtable">${head}<tbody>${rest.map(diffRow)}</tbody></table></details>

    <h3 class="h3">Regresión con controles (clusters + M₂ limpio)</h3>
    <p class="formula mono">${I.regression.formula}</p>
    <table class="table table--static rtable"><thead><tr><th scope="col">Variable dependiente</th><th scope="col">Especificación</th>
      <th scope="col" class="r">n</th><th scope="col" class="r"><span class="greek">β</span> is_cluster</th><th scope="col" class="r">EE dos vías</th>
      <th scope="col" class="r">t</th><th scope="col" class="r">p</th></tr></thead>
      <tbody>${I.regression.rows.map((r) => html`<tr><td class="full mono">${r.dependent}</td><td data-label="Especificación">${r.spec}</td>
        <td data-label="n" class="r num">${ri(r.n)}</td><td data-label="β is_cluster" class="r num"><b>${rp(r.beta_is_cluster)}</b></td>
        <td data-label="EE dos vías" class="r num">${rp(r.se_two_way)}</td><td data-label="t" class="r num">${rv(r.t)}</td><td data-label="p" class="r num">${rv(r.p)}</td></tr>`)}</tbody></table>
    <p class="note">${I.regression.errors}, ${ri(I.regression.rows[0].issuers)} emisores y ${ri(I.regression.rows[0].months)} meses (H${NB}=${NB}20).
      ${unbalanced.length ? html`Tras el emparejamiento quedan desbalanceadas (|SMD| ≥ 0,1) ${unbalanced.map((b, k) => html`${k ? ", " : ""}<span class="mono">${b.variable}</span> (${rv(b.smd_after)})`)}:
      el emparejamiento no iguala del todo retornos previos y volatilidad, y la regresión los incluye como controles junto con tamaño, liquidez y año.` : ""}</p>`;
}

function testLabel(id) {
  const h = (id.match(/_H(\d+)$/) || [])[1];
  const hs = h ? ` · ${hLabel(h)}` : "";
  let m;
  if (id.startsWith("H2_is_cluster")) return `H2 · cluster vs. individual (regresión)${hs}`;
  if (id.startsWith("H3_c_level_vs_directors")) return `H3 · ≥ 1 C-level vs. sólo directores${hs}`;
  if (id.startsWith("s1_mat_b")) return `S1 · materialidad B · α 7F EW${hs}`;
  if (id.startsWith("s2_with_identical")) return `S2 · con precio idéntico · α 7F EW${hs}`;
  if (id.startsWith("s3_2plus")) return `S3 · ≥ 2 unidades · α 7F EW${hs}`;
  if (id.startsWith("price_ge_5")) return `Precio ≥ US$ 5 · α 7F EW${hs}`;
  if ((m = id.match(/^year_(\d{4})_minus_(\d{4})/))) return `${m[1]} − ${m[2]} · BHAR${hs}`;
  return id;
}
function secondaryPanel(R) {
  const rows = R.secondary_family.rows;
  const fam = rows.filter((r) => r.family === "secondary");
  const out = rows.filter((r) => r.family !== "secondary");
  const bySet = Object.fromEntries(R.by_set.map((r) => [r.set, r]));
  const cl = bySet["≥ 1 C-level"], dir = bySet["Sólo directores"];
  const h3 = fam.find((r) => r.test === "H3_c_level_vs_directors_H20");
  const nSig = fam.filter((r) => fv(r.q_bh) < 0.05).length;
  const row = (r, inFam) => html`<tr class="${r.test.startsWith("H3") ? "is-h3" : ""}">
    <td class="full">${testLabel(r.test)}<span class="sub mono">${r.test}</span></td>
    <td data-label="Método" class="hide-md">${r.method}</td><td data-label="n" class="r num">${ri(r.n)}</td>
    <td data-label="Estimación" class="r num">${rp(r.estimate)}</td><td data-label="t" class="r num">${rv(r.t)}</td>
    <td data-label="p crudo" class="r num">${rv(r.p_raw)}</td>
    ${inFam ? html`<td data-label="q BH" class="r num"><b>${rv(r.q_bh)}</b></td>` : ""}
    <td data-label="${inFam ? "q extendida" : "q extendida (informativa)"}" class="r num ${inFam ? "muted" : ""}">${rv(r.q_bh_extended)}</td></tr>`;
  const head = (inFam) => html`<thead><tr><th scope="col">Test</th><th scope="col" class="hide-md">Método</th><th scope="col" class="r">n</th>
    <th scope="col" class="r">Estimación</th><th scope="col" class="r">t</th><th scope="col" class="r">p crudo</th>
    ${inFam ? html`<th scope="col" class="r">q BH</th>` : ""}<th scope="col" class="r">q extendida</th></tr></thead>`;
  return html`
    <p class="panel-lede">Familia secundaria pre-registrada (H2, H3 y S1–S3, a ${hLabel(20)} y ${hLabel(60)}), corregida por
      ${R.secondary_family.method}: <b>${nSig} de ${fam.length}</b> con q${NB}&lt;${NB}0,05.</p>
    <table class="table table--static rtable">${head(true)}<tbody>${fam.map((r) => row(r, true))}</tbody></table>
    ${h3 && cl && dir ? html`<aside class="callout">
      <span class="eyebrow">Lo contra-intuitivo, sin sobre-venderlo</span>
      <p>Los clusters formados <b>sólo por directores</b> tuvieron más BHAR que los que incluyen al menos un C-level:
        ${rp(dir.bhar_20)} (t${NB}=${NB}${rv(dir.t_bhar_20)}, ${ri(dir.events)} eventos) contra ${rp(cl.bhar_20)}
        (t${NB}=${NB}${rv(cl.t_bhar_20)}, ${ri(cl.events)} eventos) a ${hLabel(20)}. Pero la prueba pre-registrada H3 da
        β${NB}=${NB}${rp(h3.estimate)} con p${NB}=${NB}${rv(h3.p_raw)} y q${NB}BH${NB}=${NB}${rv(h3.q_bh)}: tras corregir por multiplicidad
        no es distinguible de cero. Es una pista para el holdout, no un hallazgo.</p></aside>` : ""}
    <details class="more-data"><summary>Fuera de la familia (${out.length}): precio ≥ US$ 5 y estabilidad por año</summary>
      <p class="note">${R.secondary_family.note}</p>
      <table class="table table--static rtable">${head(false)}<tbody>${out.map((r) => row(r, false))}</tbody></table></details>`;
}

function yearsChart(R, h) {
  const rows = R.by_year.bhar.filter((r) => r.h === h).sort((a, b) => a.year - b.year);
  const cov = Object.fromEntries(R.by_year.coverage.rows.map((c) => [c.year, c]));
  const sc = linScale(rows.flatMap((r) => r.ci95.map(fv)));
  return html`<div class="yrs">
    <div class="yr yr--head" aria-hidden="true"><span>Año</span><span>Cobertura de precios</span><span>BHAR medio · IC 95${NB}%</span><span></span></div>
    ${rows.map((r) => {
      const c = cov[r.year];
      const z = sc.x(0), v = sc.x(fv(r.mean));
      const s = sig(r.p);
      return html`<div class="yr">
        <span class="yr__year num">${r.year}<small>n${NB}=${NB}${ri(r.n)}</small></span>
        <span class="yr__cov" title="${ri(c.executable)} ejecutables de ${ri(c.executable + c.missing_no_executable_price)} eventos primarios">
          <span class="cov"><span class="cov__fill ${fv(c.coverage_pct) < 50 ? "is-low" : ""}" style="width:${c.coverage_pct}%"></span><span class="cov__ref"></span></span>
          <span class="num">${rp(c.coverage_pct)}</span></span>
        <span class="dv__track" role="img" aria-label="${r.year}: BHAR ${rp(r.mean)}, IC ${rp(r.ci95[0])} a ${rp(r.ci95[1])}, t ${rv(r.t)}, p ${rv(r.p)}">
          ${sc.ticks.map((t) => html`<span class="dv__grid ${t === 0 ? "dv__grid--zero" : ""}" style="left:${pos(sc.x(t))}"></span>`)}
          <span class="dv__bar ${fv(r.mean) < 0 ? "is-neg" : "is-pos"} ${s ? "is-sig" : ""}" style="left:${pos(Math.min(z, v))};width:${Math.max(Math.abs(v - z), 0.35).toFixed(2)}%"></span>
          <span class="dv__ci" style="left:${pos(sc.x(fv(r.ci95[0])))};width:${(sc.x(fv(r.ci95[1])) - sc.x(fv(r.ci95[0]))).toFixed(2)}%"></span></span>
        <span class="yr__v"><b class="num">${rp(r.mean)}</b><small>${tp(r.t, r.p)}</small></span>
      </div>`;
    })}
    <div class="yr yr--axis" aria-hidden="true"><span></span><span class="yr__covaxis"><span>0</span><span>50${NB}%</span><span>100${NB}%</span></span>
      <div class="dv__axis">${sc.ticks.map((t) => html`<span style="left:${pos(sc.x(t))}">${rv(String(t))}${t === 0 ? "" : "%"}</span>`)}</div><span></span></div>
  </div>`;
}
function yearsTable(R, h) {
  const dummies = Object.fromEntries(R.secondary_family.rows.filter((r) => r.test.startsWith("year_") && r.test.endsWith(`_H${h}`))
    .map((r) => [Number(r.test.slice(5, 9)), r]));
  const sets = Object.fromEntries(R.by_set.map((r) => [r.set, r]));
  const cov = Object.fromEntries(R.by_year.coverage.rows.map((c) => [c.year, c]));
  return html`<table class="table table--static rtable"><thead><tr><th scope="col">Año</th><th scope="col" class="r">Eventos ejecutables</th>
    <th scope="col" class="r">Sin precio</th><th scope="col" class="r"><span class="greek">α</span> 7F EW (CTPR)</th><th scope="col" class="r">t <span class="greek">α</span></th>
    <th scope="col" class="r">Δ BHAR vs. 2016</th><th scope="col" class="r">p crudo</th><th scope="col" class="r">q extendida</th></tr></thead>
    <tbody>${R.by_year.coverage.rows.map((c) => {
      const s = sets[String(c.year)] || {};
      const d = dummies[c.year];
      return html`<tr><td class="full num"><b>${c.year}</b></td><td data-label="Eventos ejecutables" class="r num">${ri(s.events)}</td>
        <td data-label="Sin precio" class="r num">${ri(cov[c.year].missing_no_executable_price)}</td>
        <td data-label="α 7F EW" class="r num">${rp(s[`alpha7f_ew_${h}`])}</td><td data-label="t α" class="r num">${rv(s[`t_alpha_${h}`])}</td>
        <td data-label="Δ BHAR vs. 2016" class="r num">${d ? rp(d.estimate) : html`<span class="muted">base</span>`}</td>
        <td data-label="p crudo" class="r num">${d ? rv(d.p_raw) : "—"}</td><td data-label="q extendida" class="r num">${d ? rv(d.q_bh_extended) : "—"}</td></tr>`;
    })}</tbody></table>`;
}

const SCEN_LABEL = {
  s0_observed_only: "Sólo observados (base)",
  s1_conservative: "S1 conservador",
  s1b_conservative_late0: "S1b conservador, tardíos sin castigo",
  s2_shumway_all_non_ma: "S2 Shumway, todo no-M&A",
  s3_extreme_lower: "S3 cota extrema (pesimista)",
};
const GROUP_LABEL = {
  near_non_ma: "Salida ≤ 180 d, sin M&A", near_ma: "Salida ≤ 180 d, M&A",
  late_non_ma: "Salida > 180 d, sin M&A", late_ma: "Salida > 180 d, M&A", unknown_timing: "Sin fecha terminal",
};
function survivalBlock(R) {
  const S = R.survival;
  const sc = linScale(S.bounds.map((b) => fv(b.bhar_mean)));
  const tot = S.groups.reduce((a, g) => a + g.events, 0);
  const groups = (h) => S.bounds.filter((b) => b.h === h).map((b) => dvRow({
    v: fv(b.bhar_mean),
    cls: b.scenario === "s0_observed_only" ? "dv--ink" : b.scenario === "s3_extreme_lower" ? "dv--neg" : "dv--muted",
    label: SCEN_LABEL[b.scenario] || b.scenario, sub: html`<span class="mono muted">${b.scenario}</span>`,
    aria: `${hLabel(h)} ${SCEN_LABEL[b.scenario] || b.scenario}: BHAR ${rp(b.bhar_mean)}`,
    valueText: rp(b.bhar_mean),
    note: html`<span class="num">Δ ${rp(b.change_vs_observed)}</span> <span class="muted num">imput. ${rv(b.imputed_effective)}</span>`,
  }, sc));
  return html`<div class="split split--surv">
    <section aria-labelledby="h-miss">
      <h3 class="h3" id="h-miss">${ri(S.missing_events)} eventos primarios sin precio ejecutable</h3>
      <div class="stack" role="img" aria-label="${S.groups.map((g) => `${GROUP_LABEL[g.group] || g.group}: ${g.events}`).join("; ")}">
        ${S.groups.map((g) => html`<span class="stack__seg stack__seg--${g.group}" style="flex-basis:${(100 * g.events / tot).toFixed(2)}%"></span>`)}</div>
      <ul class="stack-legend">${S.groups.map((g) => html`<li><span class="sw stack__seg--${g.group}"></span>${GROUP_LABEL[g.group] || g.group}
        <b class="num">${ri(g.events)}</b><small class="num muted">${ri(g.price_ge_2)} con precio ≥ US$ 2</small></li>`)}</ul>
      <p class="article-sm">${mdCode(S.reading)}</p>
      <p class="note">${mdCode(S.timing_definition)}</p>
    </section>
    <section aria-labelledby="h-bounds">
      <h3 class="h3" id="h-bounds">Cotas de Shumway sobre el BHAR medio</h3>
      <div class="dvchart dvchart--compact"><p class="dvgroup">${hLabel(20)}</p>${groups(20)}<p class="dvgroup">${hLabel(60)}</p>${groups(60)}${dvAxis(sc)}</div>
      <p class="note">${S.imputations} Tasa de aprobación de ADDV aplicada a los faltantes: ${ri(S.addv_pass_rate.num)} / ${ri(S.addv_pass_rate.den)} = ${rv(S.addv_pass_rate.value)}.</p>
    </section>
  </div>
  ${shumwayBlock(R)}`;
}

// ---- interactive Shumway bound: one imputed delisting return r for every non-M&A missing event
// (M&A exits at 0 %), recomputed in the browser with web/shumway.js (== quant/survival_bounds.py).
const SH_PRESETS = [[0, "Base", "= S1b"], [30, "Shumway", "= S2 · S3"], [100, "Pesimista", "más allá de S3"]];
const SH_DEFAULT = 30;
const shPct = (x) => { // fraction -> signed es percent with 2 decimals ("+0,61 %", "−2,70 %")
  const v = Math.round(x * 1e4) / 100;
  return rp(`${v > 0 ? "+" : ""}${(Object.is(v, -0) ? 0 : v).toFixed(2)}`);
};
const shR = (k) => rp(k ? `-${k}` : "0"); // slider position 0..100 -> "0 %" / "−30 %"
function shumwayModel(R) {
  const S = R.survival, eff = effectiveCounts(S);
  return [20, 60].map((h) => {
    const o = observed(S, h);
    return { h, ...o, eff, cross: zeroCrossing(o.n, o.mean, eff) };
  });
}
function shumwayRows(M, k) {
  const r = -k / 100;
  const sc = linScale([...M.map((m) => m.mean * 100), ...M.map((m) => 100 * combinedBhar(m.n, m.mean, m.eff, sliderImputation(-1)))]);
  return html`${M.map((m) => {
    const v = combinedBhar(m.n, m.mean, m.eff, sliderImputation(r));
    return dvRow({
      v: 100 * v, cls: v < 0 ? "dv--neg" : "dv--ink",
      label: hLabel(m.h), sub: html`<span class="num muted">observado ${shPct(m.mean)} · n${NB}=${NB}${ri(m.n)}</span>`,
      aria: `${hLabel(m.h)}: BHAR ajustado ${shPct(v)} con retorno imputado ${shR(k)}`,
      valueText: shPct(v), note: html`<span class="num">Δ ${shPct(v - m.mean)}</span>`,
    }, sc);
  })}${dvAxis(sc)}`;
}
function shumwayBlock(R) {
  const M = shumwayModel(R);
  const effNon = ["near_non_ma", "late_non_ma", "unknown_timing"].reduce((a, g) => a + M[0].eff[g], 0);
  return html`<section class="shumway" aria-labelledby="h-shumway">
    <div class="shumway__head">
      <h3 class="h3" id="h-shumway">Simulador: retorno imputado de deslistado</h3>
      <span class="seg"><span class="seg__group seg__group--sm" role="group" aria-label="Escenarios del reporte" id="sh-seg">
        ${SH_PRESETS.map(([k, name, tag]) => html`<button type="button" data-k="${k}" aria-pressed="${k === SH_DEFAULT}" title="${name} ${shR(k)} (${tag})">${name} ${shR(k)}</button>`)}</span></span>
    </div>
    <div class="shumway__body">
      <div class="shumway__ctl">
        <label class="label shumway__lbl" for="sh-range"><span>Retorno imputado a los ${rv(effNon.toFixed(1))} faltantes efectivos sin M&amp;A</span>
          <output class="num shumway__r" id="sh-out" for="sh-range">${shR(SH_DEFAULT)}</output></label>
        <input type="range" class="shumway__range" id="sh-range" min="0" max="100" step="1" value="${SH_DEFAULT}" aria-valuetext="${shR(SH_DEFAULT)}">
        <div class="shumway__scale" aria-hidden="true">
          ${[0, 25, 50, 75, 100].map((k) => html`<span class="num" style="left:${k}%">${shR(k)}</span>`)}
          ${M.filter((m) => m.cross !== null && m.cross <= 0 && m.cross >= -1).map((m) => html`<i class="shumway__cross" style="left:${pos(-100 * m.cross)}" title="${hLabel(m.h)}: cruce por cero"><b class="num">${m.h}</b></i>`)}
        </div>
        <p class="note">El BHAR medio ajustado cruza cero con un retorno imputado de
          ${M.map((m, i) => html`${i ? " y " : ""}<b class="num">≈${NB}${shR(Math.round(-100 * m.cross))}</b> en ${hLabel(m.h)}`)}
          (r* = −n · BHAR<sub>obs</sub> / Σ faltantes efectivos sin M&amp;A; precisión entera porque los insumos publicados están redondeados a centésimas).
          Las salidas por M&amp;A quedan en 0${NB}%. Con 0${NB}% se reproduce S1b y con −30${NB}%, S2 y S3: ningún faltante cercano sin M&amp;A
          tiene precio ≥ US$${NB}2. −100${NB}% excede el peor escenario del reporte y es solo una cota de estrés.</p>
      </div>
      <div class="dvchart dvchart--compact" id="sh-chart" aria-live="polite">${shumwayRows(M, SH_DEFAULT)}</div>
    </div>
  </section>`;
}
function shumwayWire(R) {
  const range = document.getElementById("sh-range");
  if (!range) return;
  const M = shumwayModel(R), out = document.getElementById("sh-out"), chart = document.getElementById("sh-chart");
  const btns = [...document.querySelectorAll("#sh-seg button")];
  const set = (k) => {
    range.value = String(k);
    range.setAttribute("aria-valuetext", shR(k));
    out.textContent = shR(k);
    chart.innerHTML = shumwayRows(M, k).s;
    btns.forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.k) === k)));
  };
  range.addEventListener("input", () => set(Number(range.value)));
  btns.forEach((b) => b.addEventListener("click", () => set(Number(b.dataset.k))));
}

async function renderResearch(token) {
  view.innerHTML = skeletonPage().s;
  let R;
  try { R = await getResearch(); }
  catch (e) {
    if (!stale(token)) {
      view.innerHTML = html`<div class="empty empty--error"><h2>No se pudo cargar el estudio</h2><p>${e?.message || String(e)}</p>
        <button class="btn" type="button" data-retry-research>Reintentar</button></div>`.s;
      view.querySelector("[data-retry-research]")?.addEventListener("click", () => renderResearch(++navToken));
    }
    return;
  }
  if (stale(token)) return;
  document.title = "Estudio 2016–2022 — Insider Intelligence";
  const st = R.study;
  const A = Object.fromEntries(R.return_anatomy.rows.map((r) => [r.id, r]));
  const fam = R.ctpr.primary_family.rows;
  const holm = fam.map((r) => r.p_holm);
  const holmMin = holm.reduce((a, b) => (fv(b) < fv(a) ? b : a));
  const holmSig = holm.filter(sig).length;
  const sec = R.secondary_family.rows.filter((r) => r.family === "secondary");
  const secSig = sec.filter((r) => fv(r.q_bh) < 0.05).length;
  const ew20 = R.ctpr.costs.rows.filter((r) => r.weights === "EW" && r.h === 20).sort((a, b) => a.cost_bps - b.cost_bps);
  const s60 = R.survival.bounds.filter((b) => b.h === 60);
  const s60base = s60.find((b) => b.scenario === "s0_observed_only"), s60low = s60.find((b) => b.scenario === "s3_extreme_lower");
  const cov = R.by_year.coverage;
  const covLow = cov.rows.filter((c) => fv(c.coverage_pct) < 50).map((c) => c.year);
  const covHi = cov.rows[cov.rows.length - 1];
  const dsrAll = [...new Set(R.ctpr.costs.rows.map((r) => r.dsr))];
  const lastRun = R.trials_log.runs[R.trials_log.runs.length - 1];
  let srSel = ["EW", 20];
  let yrH = 20;

  view.innerHTML = html`<div class="research">
    <div class="page-head">
      <span class="eyebrow">Estudio pre-registrado · in-sample ${st.period.first_quarter}–${st.period.last_quarter} · protocolo 03 + 03a–03c + 03d</span>
      <h1>${st.title}</h1>
      <p class="verdict">El mercado reacciona al Form 4 <b>antes de la apertura</b>: el salto del cierre previo a la apertura de la sesión de entrada
        promedia ${rp(A.open_gap.mean)} (t${NB}=${NB}${rv(A.open_gap.t)}). Desde el primer precio ejecutable, a los horizontes
        pre-registrados de 20 y 60 sesiones, <b>no hay alfa estadísticamente distinto de cero</b>: ${holmSig ? `${holmSig} de ${fam.length}` : `ninguno de los ${fam.length}`} alfas
        de 7 factores sobrevive a Holm y ${secSig ? `${secSig}` : "ninguno"} de los ${sec.length} tests secundarios sobrevive a Benjamini-Hochberg.</p>
    </div>
    <dl class="summary rkpis">
      <div><dt>Muestra</dt><dd>${ri(R.sample.primary_investable_events)}<small>eventos · ${st.period.months} meses</small></dd></div>
      <div class="rkpi--pre"><dt>Salto de apertura</dt><dd>${rp(A.open_gap.mean)}<small>t${NB}=${NB}${rv(A.open_gap.t)}</small></dd></div>
      <div><dt>Alfas 7F (H1)</dt><dd>p Holm ${holm.every((p) => p === holmMin) ? "=" : "≥"} ${rv(holmMin)}<small>${holmSig}/${fam.length} ≠ 0</small></dd></div>
      <div><dt>Tests secundarios</dt><dd>${secSig} / ${sec.length}<small>q BH &lt; 0,05</small></dd></div>
    </dl>

    <section class="section" aria-labelledby="h-anat">
      <div class="section__head"><h2 class="h2" id="h-anat">Anatomía del retorno</h2>
        <span class="section__aside">eventos primarios invertibles · media con IC 95${NB}% (bootstrap por emisor)</span></div>
      <div class="rgrid">
        <figure class="fig">
          ${anatomyChart(R)}
          <figcaption class="note">${R.return_anatomy.definition} ${R.return_anatomy.inference}
            A ${hLabel(1)} y ${hLabel(5)} el BHAR también es positivo (${rp(A.bhar_1.mean)}, t${NB}=${NB}${rv(A.bhar_1.t)}; ${rp(A.bhar_5.mean)}, t${NB}=${NB}${rv(A.bhar_5.t)}),
            pero la inferencia de H1 usa ${hLabel(20)} y ${hLabel(60)}.</figcaption>
          <details class="more-data"><summary>Tabla completa de los tres tramos (${R.return_anatomy.rows.length} medidas)</summary>
            <table class="table table--static rtable"><thead><tr><th scope="col">Medida</th><th scope="col" class="r">n</th><th scope="col" class="r">Media</th>
              <th scope="col" class="r">Mediana</th><th scope="col" class="r">Win rate</th><th scope="col" class="r">IC 95 %</th><th scope="col" class="r">t</th><th scope="col" class="r">p</th></tr></thead>
              <tbody>${R.return_anatomy.rows.map((r) => html`<tr class="${r.id === "open_gap" ? "is-pre" : ""}"><td class="full">${r.label}</td>
                <td data-label="n" class="r num">${ri(r.n)}</td><td data-label="Media" class="r num">${rp(r.mean)}</td><td data-label="Mediana" class="r num">${rp(r.median)}</td>
                <td data-label="Win rate" class="r num">${rp(r.win_rate)}</td><td data-label="IC 95 %" class="r num">[${rp(r.ci95[0])}, ${rp(r.ci95[1])}]</td>
                <td data-label="t" class="r num">${rv(r.t)}</td><td data-label="p" class="r num">${rv(r.p)}</td></tr>`)}</tbody></table></details>
        </figure>
        <figure class="fig fig--side" aria-labelledby="h-sr">
          <span class="eyebrow" id="h-sr">Erosión del Sharpe por costos de transacción</span>
          <p class="fig__lede">Sharpe anual ${srSel[0]} ${hLabel(srSel[1])}: de ${rv(ew20[0].sharpe)} sin costos a ${rv(ew20[ew20.length - 1].sharpe)} con ${ew20[ew20.length - 1].cost_bps}${NB}bps.</p>
          <span class="seg"><span class="label">Portafolio</span><span class="seg__group seg__group--sm" role="group" aria-label="Portafolio" id="sr-seg">
            ${SR_SERIES.map(([w, h]) => html`<button type="button" data-w="${w}" data-h="${h}" aria-pressed="${w === srSel[0] && h === srSel[1]}" aria-label="${w} ${hLabel(h)}" title="${w} ${hLabel(h)}">${w} · ${h}</button>`)}</span></span>
          <div id="sr-chart">${sharpeSvg(R, srSel)}</div>
          <div id="sr-table">${sharpeTable(R, srSel)}</div>
          <p class="note">${R.ctpr.costs.notes} DSR con N${NB}=${NB}${R.ctpr.costs.dsr_n}: ${dsrAll.length === 1 ? html`<b>${rv(dsrAll[0])}</b> en las ${R.ctpr.costs.rows.length} combinaciones` : dsrAll.map(rv).join(" · ")}.</p>
        </figure>
      </div>
    </section>

    <section class="section" aria-labelledby="h-tests">
      <div class="section__head"><h2 class="h2" id="h-tests">Tests econométricos</h2>
        <span class="section__aside">familias y correcciones fijadas antes de ver retornos</span></div>
      <div class="subtabs" role="tablist" aria-label="Familias de tests">
        <button class="tab" role="tab" id="rt-h1" data-rtab="h1" aria-selected="true" aria-controls="rtest-panel">Alfas 7 factores <span class="tab__n">H1</span></button>
        <button class="tab" role="tab" id="rt-h2" data-rtab="h2" aria-selected="false" aria-controls="rtest-panel" tabindex="-1">Clusters vs. individuales <span class="tab__n">H2</span></button>
        <button class="tab" role="tab" id="rt-sec" data-rtab="sec" aria-selected="false" aria-controls="rtest-panel" tabindex="-1">Familia secundaria <span class="tab__n">H2 · H3 · S1–S3</span></button>
      </div>
      <div id="rtest-panel" class="rpanel" role="tabpanel" aria-labelledby="rt-h1">${h1Panel(R)}</div>
    </section>

    <section class="section" aria-labelledby="h-years">
      <div class="section__head"><h2 class="h2" id="h-years">Regímenes anuales</h2>
        <span class="seg"><span class="label">Horizonte</span><span class="seg__group" role="group" aria-label="Horizonte" id="yr-seg">
          ${[20, 60].map((h) => html`<button type="button" data-h="${h}" aria-pressed="${h === yrH}">${hLabel(h)}</button>`)}</span></span></div>
      <p class="panel-lede">BHAR medio por año del evento. Es estabilidad temporal <b>fuera de la familia de tests</b> (03d.3): ningún año entra en la inferencia formal.
        ${covLow.length ? html`La cobertura de precios queda por debajo del 50${NB}% en ${covLow.join(" y ")} (${covHi.year}: ${rp(covHi.coverage_pct)}):
        la fuente gratuita sólo tiene historia de tickers vigentes, así que el sesgo de supervivencia pesa más cuanto más atrás.` : ""}</p>
      <div id="yr-chart">${yearsChart(R, yrH)}</div>
      <p class="note">Cobertura = ${cov.provenance.definition}. <b>Dato derivado:</b> ${cov.provenance.note}</p>
      <details class="more-data"><summary>Coeficientes por año (base 2016) y α CTPR por año</summary><div id="yr-table">${yearsTable(R, yrH)}</div>
        <p class="note">${R.by_year.note}</p></details>
    </section>

    <section class="section" aria-labelledby="h-surv">
      <div class="section__head"><h2 class="h2" id="h-surv">Sesgo de supervivencia</h2>
        <span class="section__aside">${hLabel(60)}: de ${rp(s60base.bhar_mean)} observado a ${rp(s60low.bhar_mean)} en la cota pesimista</span></div>
      ${survivalBlock(R)}
    </section>

    <section class="section" aria-labelledby="h-trace">
      <div class="section__head"><h2 class="h2" id="h-trace">Trazabilidad científica</h2>
        <span class="section__aside">fuente: <span class="mono">${st.source_report}</span></span></div>
      <div class="method">
        <article class="article">
          <h3>Puente al producto</h3>
          <p class="pull">Si el componente robusto es el <em>salto de apertura</em>, lo que importa es <strong>cuándo</strong> se hizo pública la compra,
            no una promesa de deriva posterior. Por eso el Radar en tiempo real muestra la <em>ACCEPTANCE-DATETIME</em> de EDGAR en hora de Nueva York,
            marca en ámbar los filings <strong>Pre-market</strong> (aceptados antes de las 09:00 ET), clasifica con reglas publicadas en vez de scores y no
            anuncia alfa a 20–60 días: el estudio no lo encontró.</p>
          <h3>Deflated Sharpe: por qué colapsa</h3>
          <p>El Deflated Sharpe (Bailey y López de Prado, 2014) descuenta que el mejor de N intentos luce bien por azar. Con
            N${NB}=${NB}${R.ctpr.costs.dsr_n} portafolios brutos en el log de ensayos y una varianza de Sharpe entre ellos de
            V[SR]${NB}=${NB}${rv(R.ctpr.costs.dsr_var_sr)} (en unidades diarias), el Sharpe que cabría esperar del mejor intento bajo la hipótesis
            nula supera al observado (${rv(ew20[0].sharpe)} anual en EW ${hLabel(20)} sin costos). La probabilidad de que el Sharpe verdadero
            sea positivo tras esa deflación es nula: DSR${NB}=${NB}${rv(dsrAll[0])}.</p>
          <h3>Estatus inferencial</h3>
          <p>${st.inferential_status} Lectura del reporte: ${st.reading}</p>
        </article>
        <aside aria-label="Registro del estudio">
          <span class="eyebrow">Registro</span>
          <dl class="deflist">
            <div><dt class="label">Protocolo pre-registrado</dt><dd><span class="mono">${st.protocol.doc}</span> + ${st.protocol.amendments.join(" + ")}
              <span class="hash mono" title="SHA-256">${st.protocol.sha256}</span></dd></div>
            <div><dt class="label">Enmienda 03d · ${st.amendment_03d.date}</dt><dd>${st.amendment_03d.summary}
              <span class="hash mono" title="SHA-256">${st.amendment_03d.sha256}</span></dd></div>
            <div><dt class="label">Log de ensayos</dt><dd><span class="mono">${R.trials_log.doc}</span>: ${R.trials_log.runs_logged} corridas registradas;
              configuración <span class="mono">${R.trials_log.config}</span>, N${NB}=${NB}${R.trials_log.n_trials_dsr}. Corrida oficial
              <span class="mono">${lastRun.at}</span> (commit <span class="mono">${lastRun.commit}</span>).</dd></div>
            <div><dt class="label">Muralla del holdout ${st.holdout.years}</dt><dd><span class="sigtag sigtag--wall">cerrado</span> ${st.holdout.rule}
              Última barra leída: <span class="mono">${st.last_price_bar_read}</span>; intentos de red: <span class="num">${st.network_attempts}</span>.</dd></div>
            <div><dt class="label">Ejecución</dt><dd><span class="mono">${st.executed_at}</span> · <span class="mono">${st.command}</span></dd></div>
          </dl>
        </aside>
      </div>
    </section>
  </div>`.s;

  const panel = document.getElementById("rtest-panel");
  tabsWire(view.querySelector(".research .subtabs"), (b) => {
    const k = b.dataset.rtab;
    panel.setAttribute("aria-labelledby", b.id);
    panel.innerHTML = (k === "h1" ? h1Panel(R) : k === "h2" ? h2Panel(R) : secondaryPanel(R)).s;
  });
  segWire(document.getElementById("sr-seg"), (b) => {
    srSel = [b.dataset.w, Number(b.dataset.h)];
    const pts = R.ctpr.costs.rows.filter((r) => r.weights === srSel[0] && r.h === srSel[1]).sort((a, c) => a.cost_bps - c.cost_bps);
    view.querySelector(".fig__lede").textContent = `Sharpe anual ${srSel[0]} ${hLabel(srSel[1])}: de ${rv(pts[0].sharpe)} sin costos a ${rv(pts[pts.length - 1].sharpe)} con ${pts[pts.length - 1].cost_bps}${NB}bps.`;
    document.getElementById("sr-chart").innerHTML = sharpeSvg(R, srSel).s;
    document.getElementById("sr-table").innerHTML = sharpeTable(R, srSel).s;
  });
  segWire(document.getElementById("yr-seg"), (b) => {
    yrH = Number(b.dataset.h);
    document.getElementById("yr-chart").innerHTML = yearsChart(R, yrH).s;
    document.getElementById("yr-table").innerHTML = yearsTable(R, yrH).s;
  });
  shumwayWire(R);
}

// ------------------------------------------------------------------ view: Argentina watchlist
// Independent collection (GET /api/argentina == data/argentina.json): every non-derivative Form 4
// row of 19 Argentine issuers listed in the US, minimal filtering, flags never hide a row. The
// whole window (a few hundred rows) is loaded once and filtered in the browser.
const AR_OPS = [["p", ["Compras", " abiertas", " (P)"]], ["s", ["Ventas", "", " (S)"]], ["all", ["Todos", " los Form 4", ""]]];
const AR_PAGE = 120;
const AR_RECENT_DAYS = 30;
let arCache = null;
function getArgentina(force = false) {
  if (!arCache || force) arCache = source.argentina().catch((e) => { arCache = null; throw e; });
  return arCache;
}
function arState(qs, d) {
  const tickers = new Set(d.watchlist.map((w) => w.ticker));
  const t = (qs.get("t") || "").toUpperCase();
  const op = AR_OPS.some(([k]) => k === qs.get("op")) ? qs.get("op") : "p";
  const sector = Object.hasOwn(d.sectors || {}, qs.get("sector") || "") ? qs.get("sector") : "";
  return { t: tickers.has(t) ? t : "", op, sector, lead: qs.get("lead") === "1", q: qs.get("q") || "" };
}
function arHash(s) {
  const qs = new URLSearchParams();
  if (s.t) qs.set("t", s.t);
  if (s.op !== "p") qs.set("op", s.op);
  if (s.sector) qs.set("sector", s.sector);
  if (s.lead) qs.set("lead", "1");
  if (s.q) qs.set("q", s.q);
  const q = qs.toString();
  return q ? `#/argentina?${q}` : "#/argentina";
}
const arOpMatch = (x, op) => (op === "p" ? x.is_open_market_buy : op === "s" ? x.is_open_market_sell : true);
function arFilter(rows, s, ignoreTicker = false) {
  const needle = s.q.trim().toLowerCase();
  return rows.filter((x) => arOpMatch(x, s.op)
    && (ignoreTicker || !s.t || x.ticker === s.t)
    && (!s.sector || x.sector === s.sector)
    && (!s.lead || x.is_c_level || x.is_director)
    && (!needle || [x.ticker, x.company, x.edgar_issuer_name, ...(x.owners || []).map((o) => o.owner_name)]
      .some((v) => (v || "").toLowerCase().includes(needle))));
}
function arTags(x) {
  const t = [];
  if (x.is_10b5_1) t.push(["10b5-1", x.is_10b5_1_checkbox ? "Casilla aff10b5One marcada en el Form 4" : "Una footnote de la transacción menciona un plan Rule 10b5-1"]);
  if (x.is_amended_4a) t.push(["4/A", x.amends_accession ? `Enmienda: reemplaza las filas de ${x.amends_accession}` : "Form 4/A (original fuera de la ventana)"]);
  if (x.is_ten_percent_only) t.push(["10%", "Reportante sólo 10% owner (no officer ni director)"]);
  if (x.is_joint_filing) t.push(["joint", "Varios reportantes en el mismo Form 4"]);
  if (x.missing_acceptance_datetime) t.push(["s/ acceptance", "Sin ACCEPTANCE-DATETIME en el SGML"]);
  if (x.price_currency === "ARS") t.push(["ARS", "Precio declarado en pesos argentinos: fuera de los totales en USD"]);
  else if (x.price_converted_from_ars) t.push(["ARS→USD", "Precio en pesos convertido a USD por el reportante (ver footnote)"]);
  return t.length ? html`<span class="tags">${t.map(([l, title]) => html`<span class="tag" title="${title}">${l}</span>`)}</span>` : "";
}
function arOp(x, labels) {
  const c = x.transaction_code || "?";
  const cls = x.is_open_market_buy ? "op--p" : x.is_open_market_sell ? "op--s" : "";
  return html`<span class="op ${cls}" title="${labels[c] || x.transaction_label || ""}"><b>${c}</b> ${x.is_open_market_buy ? "Compra" : x.is_open_market_sell ? "Venta" : (labels[c] || x.transaction_label || "").split(" ")[0]}</span>`;
}
function arInsider(x) {
  const os = x.owners || [];
  const o = os[0] || {};
  const role = (x.officer_titles || [])[0] || (x.roles || []).join(", ");
  return html`<div class="buyer"><div class="buyer__lead"><span class="buyer__name">${o.owner_name || "—"}</span>
      ${os.length > 1 ? html`<span class="owner-more" title="${os.slice(1).map((q) => q.owner_name).join(" · ")}">+${os.length - 1}</span>` : ""}
      ${x.is_c_level ? html`<span class="tag tag--clevel">C-level</span>` : ""}</div>
    ${role ? html`<span class="buyer__title ${x.is_c_level ? "buyer__title--c" : ""}" title="${role}">${role}</span>` : ""}</div>`;
}
function arDetail(x, labels) {
  const os = x.owners || [];
  return html`<div class="citations">
    <dl class="cluster__facts ar-facts">
      <dt>Operación</dt><dd><span class="mono">${x.transaction_code || "?"}</span> · ${labels[x.transaction_code] || x.transaction_label}${x.acquired_disposed ? html` <span class="muted">(${x.acquired_disposed === "A" ? "adquisición" : x.acquired_disposed === "D" ? "disposición" : x.acquired_disposed})</span>` : ""}</dd>
      <dt>Título</dt><dd>${x.security_title || "—"}</dd>
      <dt>Fecha de la operación</dt><dd class="num">${fmtDate(x.transaction_date)}</dd>
      <dt>Tenencia posterior</dt><dd><span class="num">${fmtShares(x.shares_owned_following)}</span> ${x.direct_or_indirect === "I" ? html`<span class="muted">indirecta${x.nature_of_ownership ? ` · ${x.nature_of_ownership}` : ""}</span>` : x.direct_or_indirect === "D" ? html`<span class="muted">directa</span>` : ""}</dd>
      <dt>Formulario</dt><dd><span class="mono">${x.document_type || "4"}</span> · ${secLink(x.sec_url, x.accession_number, "mono sec")}${x.amends_accession ? html` <span class="muted">enmienda de</span> <span class="mono">${x.amends_accession}</span>` : ""}</dd>
      <dt>Régimen</dt><dd>${x.regime}${x.regime === "FPI" ? html` <span class="muted">· Section 16 por HFIAA</span>` : ""}</dd>
      ${x.price_currency === "ARS" ? html`<dt>Moneda del precio</dt><dd>ARS declarado · monto <span class="num">ARS ${nfInt.format(Math.round(x.value_ars || 0))}</span> <span class="muted">(fuera de los totales en USD)</span></dd>`
        : x.price_converted_from_ars ? html`<dt>Moneda del precio</dt><dd>USD convertido desde ARS por el reportante</dd>` : ""}
    </dl>
    ${(x.footnotes || []).length ? html`<ul class="cite-list">${x.footnotes.map((f) => html`<li class="cite"><div class="cite__head"><span class="cite__src">footnote ${f.id}</span></div>
      <blockquote class="cite__quote">${f.text}</blockquote></li>`)}</ul>` : html`<p class="cite__field muted">Sin footnotes en la transacción.</p>`}
    ${x.remarks ? html`<div class="cite"><div class="cite__head"><span class="cite__src">remarks del filing</span></div><p class="cite__field">${x.remarks}</p></div>` : ""}
    ${os.length > 1 ? html`<p class="cite__owners">Reportantes del mismo Form 4: ${os.map((o, i) => html`${i ? " · " : ""}${o.owner_name || o.owner_cik}${(o.officer_title || (o.roles || []).join(", ")) ? html` <span>(${o.officer_title || o.roles.join(", ")})</span>` : ""}`)}</p>` : ""}
    <div class="links">${x.has_dossier ? html`<a href="#/company/${x.issuer_cik}">Dossier de ${x.ticker} en el Radar</a>` : html`<span class="muted">Sin dossier en el Radar activo (no tiene compras P en su ventana).</span>`}
      ${secLink(x.sec_txt_url, "Filing completo (.txt)")}</div>
  </div>`;
}
let arSeq = 0;
function arRow(x, labels) {
  const id = `ar${++arSeq}`;
  return html`<tr class="row-link" data-detail="${id}" tabindex="0" aria-expanded="false">
    <td class="c-when">${whenCell(x.session_label || windowOf(x.acceptance_et), x.acceptance_et, false)}<span class="sub num">op. ${fmtDate(x.transaction_date)}</span></td>
    <td class="c-issuer"><div class="issuer"><div class="issuer__top"><button class="ticker ticker-btn" type="button" data-chip="${x.ticker}" title="Filtrar ${x.ticker}">${x.ticker}</button>
      ${x.regime === "FPI" ? html`<span class="tag" title="Foreign Private Issuer (20-F / 6-K): Form 4 bajo HFIAA">FPI</span>` : ""}</div>
      <span class="issuer__name" title="${x.edgar_issuer_name || x.company}">${x.company} <span class="muted">· ${x.sector_label}</span></span></div></td>
    <td class="c-buyer">${arInsider(x)}</td>
    <td class="c-op"><div class="cell-stack">${arOp(x, labels)}${arTags(x)}</div></td>
    <td class="c-shares r" data-label="Acciones"><span class="num">${fmtShares(x.shares)}</span><span class="sub ar-sec-title" title="${x.security_title || ""}">${x.security_title || ""}</span></td>
    <td class="c-price r" data-label="Precio"><span class="num">${isNil(x.price) ? "—" : x.price_currency === "ARS" ? `ARS ${nfShares.format(x.price)}` : fmtPrice(x.price)}</span></td>
    <td class="c-usd r">${x.price_currency === "ARS"
      ? html`<span class="usd muted" title="ARS ${nfInt.format(Math.round(x.value_ars || 0))} declarados en pesos">—</span><span class="sub">en ARS</span>`
      : isNil(x.value_usd) && !x.is_open_market_buy && !x.is_open_market_sell
        ? html`<span class="usd muted" title="No aplica: el código ${x.transaction_code || "?"} no es una operación de mercado">—</span>`
        : html`<span class="usd" title="${fmtUsdFull(x.value_usd)}">${fmtUsd(x.value_usd)}</span>`}</td>
    <td class="c-sec"><div class="cell-stack">${secLink(x.sec_url, "SEC.gov", "sec")}
      <button class="disclose" type="button" data-ar-toggle="${id}" aria-expanded="false" aria-controls="${id}">Detalle</button></div></td>
  </tr>${detailRow(id, 8, arDetail(x, labels))}`;
}
function arChips(d, s) {
  const bySector = {};
  d.watchlist.forEach((w) => { (bySector[w.sector] ||= []).push(w); });
  const end = d.window_end ? dayMs(d.window_end) : Date.now();
  const recent = (w) => !!w.last_buy_acceptance_et && end - dayMs(w.last_buy_acceptance_et.slice(0, 10)) <= AR_RECENT_DAYS * 864e5;
  const chip = (w) => html`<button type="button" class="chip ${s.sector && w.sector !== s.sector ? "chip--dim" : ""}" data-chip="${w.ticker}" aria-pressed="${s.t === w.ticker}"
      title="${w.display_name} · ${plural(w.n_buys_p, "compra P", "compras P")} · ${plural(w.n_form4_filings, "Form 4", "Form 4")} en ${d.window_days} d">
      ${recent(w) ? html`<span class="chip__dot" aria-label="compras en los últimos ${AR_RECENT_DAYS} días"></span>` : ""}<span class="chip__t">${w.ticker}</span><span class="chip__n">${w.n_buys_p || "·"}</span></button>`;
  return html`<div class="chips" role="group" aria-label="Filtrar por emisor">
    <button type="button" class="chip chip--all" data-chip="" aria-pressed="${!s.t}"><span class="chip__t">Todos</span><span class="chip__n">${fmtInt(d.total_buys_p)}</span></button>
    ${Object.entries(d.sectors).map(([k, label]) => (bySector[k] || []).length ? html`<span class="chips__group"><span class="chips__label">${label}</span>${bySector[k].map(chip)}</span>` : "")}
  </div>`;
}
function arEmpty(d, s) {
  const w = s.t ? d.watchlist.find((x) => x.ticker === s.t) : null;
  const opName = s.op === "p" ? "compras abiertas P" : s.op === "s" ? "ventas abiertas S" : "Form 4";
  if (w) {
    const others = w.n_transactions;
    return html`<div class="empty"><h2>${w.ticker}: sin ${opName} en los últimos ${d.window_days} días</h2>
      <p>${w.display_name} presentó ${plural(w.n_form4_filings, "Form 4", "Form 4")} en la ventana${w.last_form4_date ? html` (último: <span class="num">${w.last_form4_date}</span>)` : ""}.
        ${s.op !== "all" && others ? html`Tiene ${plural(others, "operación", "operaciones")} de otros códigos (A, F, M, S…).` : ""}${s.lead || s.sector || s.q.trim() ? " Hay filtros adicionales activos." : ""}</p>
      <div class="links">${s.op !== "all" && others ? html`<button class="btn" type="button" data-ar-op="all">Ver todos los Form 4 de ${w.ticker}</button>` : ""}
        ${s.lead || s.sector || s.q.trim() ? html`<button class="btn" type="button" data-ar-reset>Limpiar filtros</button>` : ""}
        ${secLink(w.sec_company_url, `Form 4 de ${w.ticker} en EDGAR`)}</div></div>`;
  }
  return html`<div class="empty"><h2>Sin ${opName} con estos filtros</h2>
    <p>Ninguna fila de la watchlist cumple los filtros activos en los últimos ${d.window_days} días.</p>
    <div class="links">${s.op !== "all" ? html`<button class="btn" type="button" data-ar-op="all">Ver todos los Form 4</button>` : ""}
      <button class="btn" type="button" data-ar-reset>Limpiar filtros</button></div></div>`;
}
async function renderArgentina(qs, token) {
  view.innerHTML = skeletonPage().s;
  let d;
  try { d = await getArgentina(); }
  catch (e) {
    if (!stale(token)) {
      view.innerHTML = html`<div class="empty empty--error"><h2>No se pudo cargar la watchlist argentina</h2><p>${e?.message || String(e)}</p>
        <button class="btn" type="button" data-retry-ar>Reintentar</button></div>`.s;
      view.querySelector("[data-retry-ar]")?.addEventListener("click", () => { arCache = null; renderArgentina(qs, ++navToken); });
    }
    return;
  }
  if (stale(token)) return;
  document.title = "Activos argentinos — Insider Intelligence";
  const s = arState(qs, d);
  const labels = d.code_labels || {};
  const noData = d.status === "no_data";
  const last = d.last_form4;
  view.innerHTML = html`<div id="ar-root">
    <div class="page-head">
      <span class="eyebrow">Watchlist Argentina · ${fmtInt(d.issuers_monitored)} emisores con ADRs / acciones en EE. UU.</span>
      <h1>Insiders de activos argentinos en SEC Form 4</h1>
      <p class="ar-scope">${d.scope_note}</p>
      <dl class="summary ar-kpis">
        <div><dt>Emisores monitoreados</dt><dd>${fmtInt(d.issuers_monitored)}<small>ADRs / argentinas en SEC</small></dd></div>
        <div><dt>Compras abiertas P</dt><dd class="is-clean">${fmtInt(d.total_buys_p)}<small>${d.window_days} d · ${plural(d.issuers_with_buys, "emisor", "emisores")}</small></dd></div>
        <div><dt>Volumen USD de compras</dt><dd title="${fmtUsdFull(d.total_buys_usd)}">${fmtUsd(d.total_buys_usd)}<small>declarado</small></dd></div>
        <div><dt>Último Form 4 argentino</dt><dd>${last ? html`<span class="ticker">${last.ticker}</span><small>${fmtEt(last.acceptance_et, false)} ET</small>` : "—"}</dd></div>
      </dl>
    </div>
    ${noData ? html`<div class="empty"><h2>Todavía no se corrió el monitor argentino</h2>
      <p>La watchlist de ${fmtInt(d.issuers_monitored)} emisores está definida; falta poblar <span class="mono">serving/argentina.json</span>:</p>
      <code>python -m insider_intel.live.argentina --days ${d.window_days}</code></div>` : ""}
    <div class="toolbar ar-toolbar">
      <div id="ar-chips">${arChips(d, s)}</div>
      <form class="filters" id="ar-filters" role="search" onsubmit="return false">
        <span class="seg"><span class="seg__group" role="group" aria-label="Tipo de operación" id="ar-op">
          ${AR_OPS.map(([k, [a, b, c]]) => html`<button type="button" data-op="${k}" aria-pressed="${k === s.op}">${a}${b ? html`<span class="seg__long">${b}</span>` : ""}${c}</button>`)}</span></span>
        <label class="search"><span class="sr-only">Buscar por ticker, empresa o insider</span>
          <span class="search__icon" aria-hidden="true">⌕</span>
          <input id="q" type="search" name="q" value="${s.q}" placeholder="Ticker, empresa o insider" autocomplete="off" spellcheck="false" maxlength="100">
          <span class="kbd" aria-hidden="true">/</span>
          <button class="search__clear" type="button" data-clear-q aria-label="Borrar búsqueda">×</button></label>
        <button class="btn filters-toggle" type="button" data-filters-toggle aria-expanded="false" aria-controls="ar-more">Filtros <span class="filters-toggle__n" data-active-n></span></button>
        <div class="filters__more" id="ar-more">
          <label class="select"><span class="label">Sector</span>
            <select name="sector"><option value="">Todos</option>${Object.entries(d.sectors).map(([k, l]) => html`<option value="${k}" ${k === s.sector ? new Raw("selected") : ""}>${l}</option>`)}</select></label>
          <label class="switch"><input type="checkbox" name="lead" ${s.lead ? new Raw("checked") : ""}> Solo C-level / Directores</label>
        </div>
        <span class="filters__end">
          <span class="legend"><span class="win win--pre">Pre-market</span><span>= aceptado antes de las 09:00 ET</span></span>
          <span id="ar-meta" aria-live="polite"></span>
        </span>
      </form>
    </div>
    <div id="ar-panel"></div>
    <p class="note">${d.rules?.open_market_buy ? html`<b>Compra abierta:</b> ${d.rules.open_market_buy}. ` : ""}${d.rules?.amendments_4a ? html`<b>4/A:</b> ${d.rules.amendments_4a}. ` : ""}${d.rules?.currency ? html`<b>Moneda:</b> ${d.rules.currency}${d.n_rows_price_in_ars ? ` (${plural(d.n_rows_price_in_ars, "fila", "filas")} en ARS en la ventana)` : ""}. ` : ""}Montos y precios son los declarados en cada Form 4
      (pueden ser ADS o acciones locales: ver el título bajo la cantidad). ${d.generated_at_utc ? html`Generado <span class="mono">${d.generated_at_utc.slice(0, 16).replace("T", " ")} UTC</span> sobre filings desde <span class="mono">${d.window_start}</span>.` : ""}</p></div>`.s;

  const arRoot = document.getElementById("ar-root");
  const panel = document.getElementById("ar-panel");
  const form = document.getElementById("ar-filters");
  let shown = AR_PAGE;
  const activeN = () => Number(!!s.q.trim()) + Number(s.lead) + Number(!!s.sector);
  function draw() {
    const rows = arFilter(d.transactions, s);
    form.querySelector("[data-active-n]").textContent = activeN() ? String(activeN()) : "";
    document.getElementById("ar-meta").innerHTML = html`<span class="num">${fmtInt(rows.length)}</span> ${rows.length === 1 ? "operación" : "operaciones"}`.s;
    if (!rows.length) { panel.innerHTML = noData ? "" : arEmpty(d, s).s; return; }
    const page = rows.slice(0, shown);
    panel.innerHTML = html`<table class="table ar"><caption class="sr-only">Operaciones de insiders en emisores argentinos</caption><thead><tr>
        <th scope="col" class="c-when">Publicación (ET)</th><th scope="col" class="c-issuer">Emisor · sector</th>
        <th scope="col" class="c-buyer">Insider · rol</th><th scope="col" class="c-op">Operación</th>
        <th scope="col" class="r">Acciones</th><th scope="col" class="r">Precio</th><th scope="col" class="r">Volumen USD</th>
        <th scope="col" class="c-sec"><span class="sr-only">Filing en SEC.gov y detalle</span></th></tr></thead>
      <tbody>${page.map((x) => arRow(x, labels))}</tbody></table>
      ${rows.length > page.length ? html`<div class="more"><button class="btn" type="button" data-ar-more>Mostrar ${fmtInt(Math.min(AR_PAGE, rows.length - page.length))} más · quedan ${fmtInt(rows.length - page.length)}</button></div>` : ""}`.s;
  }
  function commit(redrawChips = false) {
    history.replaceState(null, "", arHash(s));
    shown = AR_PAGE;
    if (redrawChips) document.getElementById("ar-chips").innerHTML = arChips(d, s).s;
    draw();
    measure();
  }
  function setOp(op) {
    s.op = op;
    form.querySelectorAll("[data-op]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.op === op)));
    commit();
  }
  function setTicker(t) {
    s.t = t;
    if (t && s.sector && d.watchlist.find((w) => w.ticker === t)?.sector !== s.sector) { s.sector = ""; form.sector.value = ""; }
    commit(true);
  }
  arRoot.addEventListener("click", (e) => {
    const chip = e.target.closest("[data-chip]");
    if (chip) { setTicker(chip.dataset.chip === s.t ? "" : chip.dataset.chip); return; }
    const op = e.target.closest("[data-op], [data-ar-op]");
    if (op) { setOp(op.dataset.op || op.dataset.arOp); return; }
    if (e.target.closest("[data-ar-reset]")) {
      Object.assign(s, { q: "", lead: false, sector: "" });
      form.q.value = ""; form.lead.checked = false; form.sector.value = "";
      commit(true); return;
    }
    if (e.target.closest("[data-ar-more]")) { shown += AR_PAGE; draw(); return; }
    const tog = e.target.closest("[data-ar-toggle]");
    const tr = tog ? panel.querySelector(`tr[data-detail="${tog.dataset.arToggle}"]`) : (!e.target.closest("a, button") && e.target.closest("tr[data-detail]"));
    if (tr && !window.getSelection()?.toString()) toggleDetail(tr);
  });
  function toggleDetail(tr) {
    const row = document.getElementById(tr.dataset.detail);
    if (!row) return;
    const open = row.hidden;
    row.hidden = !open;
    tr.setAttribute("aria-expanded", String(open));
    tr.querySelector("[data-ar-toggle]")?.setAttribute("aria-expanded", String(open));
  }
  panel.addEventListener("keydown", (e) => {
    const tr = e.target.closest?.("tr[data-detail]");
    if (tr && e.target === tr && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); toggleDetail(tr); }
  });
  let debounce;
  form.q.addEventListener("input", () => { clearTimeout(debounce); debounce = setTimeout(() => { s.q = form.q.value; commit(); }, 180); });
  form.q.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (form.q.value) { form.q.value = ""; s.q = ""; commit(); } else form.q.blur();
  });
  form.querySelector("[data-clear-q]").addEventListener("click", () => { form.q.value = ""; s.q = ""; commit(); form.q.focus(); });
  form.sector.addEventListener("change", () => {
    s.sector = form.sector.value;
    if (s.t && s.sector && d.watchlist.find((w) => w.ticker === s.t)?.sector !== s.sector) s.t = "";
    commit(true);
  });
  form.lead.addEventListener("change", () => { s.lead = form.lead.checked; commit(); });
  form.querySelector("[data-filters-toggle]").addEventListener("click", (e) => {
    const open = !form.hasAttribute("data-open");
    form.toggleAttribute("data-open", open);
    e.currentTarget.setAttribute("aria-expanded", String(open));
    measure();
  });
  draw();
}

// ------------------------------------------------------------------ view: Superinvestors (13F-HR)
// Curated 13F-HR collection (GET /api/superinvestors == data/superinvestors.json, per manager
// GET /api/superinvestors/{cik} == data/managers/{cik}.json). The 13F x Form 4 cross is computed
// server-side / at export time against the active Radar sync. No scores: counts, declared
// values and published Q-o-Q rules only.
const SI_TABS = [
  { id: "cross", label: "Cruce 13F × Insiders" },
  { id: "consensus", label: "Consenso", long: " (Grand Portfolio)" },
  { id: "managers", label: "Gestores" },
];
const SI_SORTS = {
  consensus: ["n_holders", "net_buyers", "value_usd", "max_weight_pct"],
  managers: ["value_usd", "n_positions", "filing_date", "display_name"],
};
const SI_FOCUS = [["", "Todos"], ["us", "EE. UU."], ["global", "Global"], ["latam", "LatAm / EM"]];
const SI_PAGE = 100;
const ACT = {
  NEW: ["NEW", "act--up", "Posición nueva: no figuraba en el 13F anterior"],
  ADD: [null, "act--up", "Aumento de acciones > 0,5 % vs. el 13F anterior"],
  HOLD: ["=", "act--hold", "Sin cambio relevante de acciones (±0,5 %)"],
  REDUCE: [null, "act--down", "Reducción de acciones > 0,5 % vs. el 13F anterior"],
  SOLD_OUT: ["SOLD OUT", "act--down", "Salida total: ya no figura en el último 13F"],
};
const SI_FILTERS = [["all", "Todas"], ["new", "Nuevas", "NEW"], ["add", "Aumentos", "ADD"], ["reduce", "Reducciones", "REDUCE"], ["sold", "Salidas", "SOLD_OUT"]];
const fmtPctEs = (n, d = 1) => (isNil(n) ? "—" // small weights keep 2 decimals instead of "0,0 %"
  : `${Number(n).toFixed(n > 0 && n < 0.1 ? 2 : d).replace(".", ",")} %`);
const fmtSigned = (n) => (isNil(n) ? "—" : `${n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(n).toFixed(1).replace(".", ",")} %`);
const normTicker = (t) => (t ? String(t).trim().toUpperCase().replace(/[/.]/g, "-") : "");
const secForm4Url = (cik) => `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${cik10(cik)}&type=4&dateb=&owner=include&count=40`;

let siCache = null;
function getSuper(force = false) {
  if (!siCache || force) siCache = source.superinvestors().catch((e) => { siCache = null; throw e; });
  return siCache;
}
// issuer -> curated holders of Q_curr (issuer_cik first, ticker as fallback: same rule as the API)
const siIndexMemo = new WeakMap();
function siIndex(d) {
  if (siIndexMemo.has(d)) return siIndexMemo.get(d);
  const byCik = new Map(), byTicker = new Map();
  for (const r of d.consensus || []) {
    if (!r.n_holders) continue;
    const add = (map, key) => {
      if (!key) return;
      const e = map.get(key) || { rows: [], managers: new Set() };
      e.rows.push(r);
      r.holders.forEach((h) => { if (h.a !== "SOLD_OUT") e.managers.add(h.m); });
      map.set(key, e);
    };
    add(byCik, r.issuer_cik);
    add(byTicker, normTicker(r.ticker));
  }
  const idx = { byCik, byTicker, ciks: new Set(byCik.keys()), tickers: new Set(byTicker.keys()) };
  siIndexMemo.set(d, idx);
  return idx;
}
function siLookup(idx, cik, tickers) {
  if (!idx) return null;
  if (cik && idx.byCik.has(cik)) return idx.byCik.get(cik);
  for (const t of tickers || []) { const e = idx.byTicker.get(normTicker(t)); if (e) return e; }
  return null;
}
const siKeysMatch = (keys, x) => keys.ciks.has(x.issuer_cik) || keys.tickers.has(normTicker(x.ticker));
function siTag(d, e) { // discreet Radar signal: "3 fondos"
  if (!e || !e.managers.size) return "";
  const names = [...e.managers].map((m) => d.managers[m]?.display_name).filter(Boolean);
  return html`<span class="tag tag--si" title="En cartera 13F de: ${names.join(" · ")} (último 13F, rezago de hasta 45 días)">${plural(e.managers.size, "fondo", "fondos")}</span>`;
}
function actCell(h, split = false) {
  const a = h.a ?? h.action;
  if (!a) return html`<span class="act act--hold" title="Sin 13F anterior para comparar">—</span>`;
  const [label, cls, title] = ACT[a];
  const c = h.c ?? h.shares_change_pct;
  const text = label ?? fmtSigned(c);
  return html`<span class="act ${cls}" title="${title}${split ? " · el cociente de acciones es entero: posible split" : ""}">${text}${split ? html`<sup aria-label="posible split">*</sup>` : ""}</span>`;
}
function radarBadge(r) {
  if (!r || !r.has_l5) return "";
  const t = r.best_tier;
  return html`<span class="si-insider" title="Compras limpias L5 de insiders en el Radar activo${r.buyers?.length ? `: ${r.buyers.join(" · ")}` : ""}">${t ? tierLabel(t) : html`<span class="status-clean">compras L5</span>`}</span>`;
}
const siIssuerLink = (r, label) => (r?.has_dossier && r.issuer_cik ? html`<a class="ticker" href="#/company/${r.issuer_cik}">${label}</a>` : html`<span class="ticker">${label}</span>`);

function siState(qs) {
  const tab = SI_TABS.some((t) => t.id === qs.get("tab")) ? qs.get("tab") : "cross";
  const sorts = SI_SORTS[tab] || [];
  const sort = sorts.includes(qs.get("sort")) ? qs.get("sort") : sorts[0] || "";
  const focus = SI_FOCUS.some(([k]) => k === qs.get("focus")) ? qs.get("focus") : "";
  return { tab, q: qs.get("q") || "", sort, order: qs.get("order") === "asc" ? "asc" : "desc", ins: qs.get("ins") === "1", focus };
}
function siHash(s) {
  const qs = new URLSearchParams();
  if (s.tab !== "cross") qs.set("tab", s.tab);
  if (s.q) qs.set("q", s.q);
  if (s.sort && s.sort !== (SI_SORTS[s.tab] || [])[0]) qs.set("sort", s.sort);
  if (s.order !== "desc") qs.set("order", s.order);
  if (s.ins) qs.set("ins", "1");
  if (s.focus) qs.set("focus", s.focus);
  const q = qs.toString();
  return q ? `#/superinvestors?${q}` : "#/superinvestors";
}
function siNoData() {
  return html`<div class="empty"><h2>Todavía no se corrió el monitor 13F</h2>
    <p>La lista curada de gestores está definida; falta poblar <span class="mono">serving/superinvestors.json</span>:</p>
    <code>python -m insider_intel.live.superinvestors</code></div>`;
}
function siSortHead(label, key, s, cls = "") {
  const active = s.sort === key;
  return html`<th scope="col" class="${cls}" aria-sort="${active ? (s.order === "asc" ? "ascending" : "descending") : "none"}"><button class="sort" type="button" data-si-sort="${key}">${label}</button></th>`;
}
const has = (v, n) => (v || "").toLowerCase().includes(n);

function crossTable(d, s) {
  const n = s.q.trim().toLowerCase();
  const rows = (d.crosses || []).filter((g) => !n || has(g.ticker, n) || has(g.name, n)
    || (g.radar.buyers || []).some((b) => has(b, n)) || g.holders.some((h) => has(d.managers[h.m]?.display_name, n)));
  if (!(d.crosses || []).length) {
    return html`<div class="empty"><h2>Sin cruces 13F × Form 4 en la ventana actual</h2>
      <p>${d.radar_synced ? "Ningún emisor con compras limpias L5 en el Radar activo figura en el último 13F de los gestores curados." : "No hay un sync del Radar cargado: el cruce necesita data/live/serving/."}</p></div>`;
  }
  if (!rows.length) return html`<div class="empty"><h2>Ningún cruce coincide con «<span class="mono">${s.q.trim()}</span>»</h2><button class="btn" type="button" data-si-reset>Limpiar búsqueda</button></div>`;
  return html`<table class="table si-cross"><caption class="sr-only">Emisores con compras limpias de insiders y en cartera de Superinvestors</caption><thead><tr>
      <th scope="col" class="c-issuer">Emisor</th><th scope="col" class="c-tier">Radar (Form 4)</th>
      <th scope="col" class="c-buyer">Compradores insiders</th><th scope="col" class="r c-usd">USD limpio L5</th>
      <th scope="col" class="c-funds">Superinvestors (13F)</th><th scope="col" class="c-sec"><span class="sr-only">SEC.gov</span></th></tr></thead>
    <tbody>${rows.map((g) => {
      const r = g.radar;
      const hs = g.holders;
      return html`<tr class="row-link" data-href="#/company/${g.issuer_cik}" tabindex="0">
        <td class="c-issuer"><div class="issuer"><div class="issuer__top">${siIssuerLink(r, g.ticker || "s/ticker")}</div>
          <span class="issuer__name" title="${g.name}">${g.name}</span></div></td>
        <td class="c-tier"><div class="cell-stack">${radarBadge(r)}<span class="sub">${plural(r.n_clean_rows, "compra L5", "compras L5")}${r.last_acceptance_et ? ` · ${fmtEt(r.last_acceptance_et, false)}` : ""}</span></div></td>
        <td class="c-buyer"><div class="buyer"><span class="buyer__name">${(r.buyers || []).join(" · ") || "—"}</span>
          ${r.n_buyers > (r.buyers || []).length ? html`<span class="buyer__rest">+${r.n_buyers - r.buyers.length} más</span>` : ""}</div></td>
        <td class="r c-usd" data-label="USD limpio L5"><span class="usd" title="${fmtUsdFull(r.clean_usd)}">${fmtUsd(r.clean_usd)}</span></td>
        <td class="c-funds"><span class="si-n">${plural(g.n_managers, "fondo", "fondos")}</span>
          <ul class="si-holders">${hs.slice(0, 4).map((h) => html`<li><a href="#/superinvestors/${d.managers[h.m]?.cik}">${d.managers[h.m]?.display_name}</a>
            <span class="num">${fmtPctEs(h.w)}</span>${actCell(h)}${g.securities.length > 1 ? html`<span class="muted mono">${h.ticker || h.cusip}</span>` : ""}</li>`)}
          ${hs.length > 4 ? html`<li class="muted">+${hs.length - 4} posiciones más</li>` : ""}</ul></td>
        <td class="c-sec"><div class="cell-stack">${secLink(secForm4Url(g.issuer_cik), "Form 4", "sec")}</div></td>
      </tr>`;
    })}</tbody></table>`;
}

function consensusRows(d, s) {
  const n = s.q.trim().toLowerCase();
  const dir = s.order === "asc" ? 1 : -1;
  return (d.consensus || []).filter((r) => (r.n_holders > 0 || r.n_sold_out > 0)
    && (!s.ins || r.radar?.has_l5)
    && (!n || has(r.ticker, n) || has(r.name, n) || has(r.cusip, n)))
    .sort((a, b) => dir * ((a[s.sort] ?? 0) - (b[s.sort] ?? 0)) || (b.n_holders - a.n_holders) || (b.value_usd - a.value_usd) || cmp(a.cusip, b.cusip));
}
let siSeq = 0;
function consensusTable(d, s, shown) {
  const rows = consensusRows(d, s);
  if (!rows.length) return { n: 0, body: html`<div class="empty"><h2>Ninguna acción coincide con los filtros</h2><button class="btn" type="button" data-si-reset>Limpiar filtros</button></div>` };
  const page = rows.slice(0, shown);
  return { n: rows.length, body: html`<table class="table si-cons"><caption class="sr-only">Consenso de Superinvestors por acción</caption><thead><tr>
      <th scope="col" class="c-issuer">Acción</th>${siSortHead("Fondos", "n_holders", s, "r c-n")}
      ${siSortHead("Compras netas Q", "net_buyers", s, "r c-net")}${siSortHead("Valor agregado", "value_usd", s, "r c-usd")}
      ${siSortHead("Peso máx.", "max_weight_pct", s, "r c-w hide-md")}<th scope="col" class="c-ins">Insiders</th><th scope="col" class="c-more"><span class="sr-only">Detalle</span></th></tr></thead>
    <tbody>${page.map((r) => {
      const id = `si${++siSeq}`;
      const label = r.ticker || r.cusip;
      return html`<tr>
        <td class="c-issuer"><div class="issuer"><div class="issuer__top">${siIssuerLink(r.radar, label)}${r.ticker ? "" : html`<span class="tag" title="CUSIP sin ticker resuelto (OpenFIGI): se muestra el nameOfIssuer declarado">CUSIP</span>`}</div>
          <span class="issuer__name" title="${r.name} · ${r.title || ""} · CUSIP ${r.cusip}">${r.name}</span></div></td>
        <td class="r c-n" data-label="Fondos"><span class="num si-n">${fmtInt(r.n_holders)}</span></td>
        <td class="r c-net" data-label="Compras netas Q"><span class="num" title="NEW ${r.n_new} · ADD ${r.n_add} · HOLD ${r.n_hold} · REDUCE ${r.n_reduce} · SOLD OUT ${r.n_sold_out}">
          <span class="act--up">+${r.n_new + r.n_add}</span> / <span class="act--down">−${r.n_reduce + r.n_sold_out}</span></span>
          ${r.n_new ? html`<span class="sub">${plural(r.n_new, "nueva", "nuevas")}</span>` : ""}</td>
        <td class="r c-usd" data-label="Valor agregado"><span class="usd" title="${fmtUsdFull(r.value_usd)}">${fmtUsd(r.value_usd)}</span></td>
        <td class="r c-w hide-md" data-label="Peso máx."><span class="num">${fmtPctEs(r.max_weight_pct)}</span></td>
        <td class="c-ins" data-label="Insiders">${radarBadge(r.radar) || html`<span class="muted">—</span>`}</td>
        <td class="c-more">${disclose(id, "Gestores")}</td>
      </tr>${detailRow(id, 7, html`<ul class="si-holders si-holders--detail">${r.holders.map((h) => html`<li>
          <a href="#/superinvestors/${d.managers[h.m]?.cik}">${d.managers[h.m]?.display_name}</a>
          <span class="num">${h.a === "SOLD_OUT" ? "0 %" : fmtPctEs(h.w)}</span>${actCell(h)}<span class="num muted">${fmtUsd(h.v)}</span></li>`)}</ul>`)}`;
    })}</tbody></table>
    ${rows.length > page.length ? html`<div class="more"><button class="btn" type="button" data-si-more>Mostrar ${fmtInt(Math.min(SI_PAGE, rows.length - page.length))} más · quedan ${fmtInt(rows.length - page.length)}</button></div>` : ""}` };
}

function managersTable(d, s) {
  const n = s.q.trim().toLowerCase();
  const dir = s.order === "asc" ? 1 : -1;
  const val = (m) => (s.sort === "display_name" ? m.display_name : s.sort === "filing_date" ? m.filing_date || "" : m[s.sort] ?? 0);
  const rows = d.managers.filter((m) => (!s.focus || m.focus === s.focus)
    && (!n || has(m.display_name, n) || has(m.known_for, n) || has(m.edgar_name, n)
      || (m.top3 || []).some((t) => has(t.ticker, n) || has(t.name, n))))
    .sort((a, b) => dir * cmp(val(a), val(b)) || cmp(a.display_name, b.display_name));
  if (!rows.length) return html`<div class="empty"><h2>Ningún gestor coincide con los filtros</h2><button class="btn" type="button" data-si-reset>Limpiar filtros</button></div>`;
  return html`<table class="table si-mgr"><caption class="sr-only">Gestores 13F curados</caption><thead><tr>
      ${siSortHead("Gestor", "display_name", s, "c-mgr")}${siSortHead("Cartera 13F", "value_usd", s, "r c-usd")}
      ${siSortHead("Posiciones", "n_positions", s, "r c-n")}<th scope="col" class="c-top">Top 3</th>
      <th scope="col" class="c-act hide-md">Actividad Q</th>${siSortHead("Último 13F", "filing_date", s, "c-date")}
      <th scope="col" class="c-sec"><span class="sr-only">SEC.gov</span></th></tr></thead>
    <tbody>${rows.map((m) => {
      const k = m.counts || {};
      return html`<tr class="row-link" data-href="#/superinvestors/${m.cik}" tabindex="0">
        <td class="c-mgr"><div class="issuer"><div class="issuer__top"><a class="si-mgr__name" href="#/superinvestors/${m.cik}">${m.display_name}</a>
          ${m.value_scale === 1000 ? html`<span class="tag" title="El filer declaró value en miles: se aplicó ×1.000 tras validarlo contra otros 13F (ver ficha)">×1000</span>` : ""}</div>
          <span class="issuer__name">${m.known_for} <span class="muted">· ${m.focus_label}</span></span></div></td>
        <td class="r c-usd" data-label="Cartera 13F"><span class="usd" title="${fmtUsdFull(m.value_usd)}">${fmtUsd(m.value_usd)}</span></td>
        <td class="r c-n" data-label="Posiciones"><span class="num">${fmtInt(m.n_positions)}</span></td>
        <td class="c-top" data-label="Top 3"><span class="si-top">${(m.top3 || []).map((t) => html`<span><b class="mono">${t.ticker || t.cusip}</b> <span class="num muted">${fmtPctEs(t.weight_pct)}</span></span>`)}</span></td>
        <td class="c-act hide-md"><span class="num si-acts" title="Nuevas · aumentos · reducciones · salidas vs. el 13F anterior">
          <span class="act--up">${k.NEW ?? 0}N</span> <span class="act--up">${k.ADD ?? 0}A</span> <span class="act--down">${k.REDUCE ?? 0}R</span> <span class="act--down">${k.SOLD_OUT ?? 0}S</span></span></td>
        <td class="c-date" data-label="Último 13F"><span class="num">${fmtDate(m.filing_date)}</span><span class="sub num">período ${fmtDate(m.period)}</span></td>
        <td class="c-sec">${secLink(m.sec_url, "13F", "sec")}</td>
      </tr>`;
    })}</tbody></table>`;
}

async function renderSuperinvestors(qs, token) {
  view.innerHTML = skeletonPage().s;
  let d;
  try { d = await getSuper(); }
  catch (e) {
    if (!stale(token)) {
      view.innerHTML = html`<div class="empty empty--error"><h2>No se pudo cargar Superinvestors</h2><p>${e?.message || String(e)}</p>
        <button class="btn" type="button" data-retry-si>Reintentar</button></div>`.s;
      view.querySelector("[data-retry-si]")?.addEventListener("click", () => { siCache = null; renderSuperinvestors(qs, ++navToken); });
    }
    return;
  }
  if (stale(token)) return;
  document.title = "Superinvestors (13F) — Insider Intelligence";
  const s = siState(qs);
  const noData = d.status === "no_data";
  const counts = { cross: d.n_crosses ?? (d.crosses || []).length, consensus: (d.consensus || []).length, managers: d.managers.length };
  view.innerHTML = html`<div id="si-root">
    <div class="page-head">
      <span class="eyebrow">Superinvestors · ${fmtInt(d.managers_monitored)} gestores curados · SEC 13F-HR</span>
      <h1>Qué declaran los gestores de alta convicción y dónde coinciden con los insiders</h1>
      <dl class="summary si-kpis">
        <div><dt>Gestores monitoreados</dt><dd>${fmtInt(d.managers_ok)}<small>de ${fmtInt(d.managers_monitored)} con 13F al día</small></dd></div>
        <div><dt>Último trimestre cubierto</dt><dd>${d.latest_period || "—"}<small>${d.latest_period ? `${fmtInt(d.managers_current)} gestores en ese período` : "sin datos"}</small></dd></div>
        <div><dt>Cruces 13F × Form 4 (L5)</dt><dd class="is-clean">${fmtInt(counts.cross)}<small>${d.radar_synced ? "con el Radar activo" : "sin sync del Radar"}</small></dd></div>
        <div><dt>Valor 13F agregado</dt><dd title="${fmtUsdFull(d.total_value_usd)}">${fmtUsd(d.total_value_usd)}<small>${fmtInt(d.n_securities)} acciones declaradas</small></dd></div>
      </dl>
      <p class="si-limit"><b>Limitaciones del 13F:</b> se presenta hasta 45 días después del cierre del trimestre y sólo muestra posiciones largas en valores 13(f) de EE. UU.; sin <i>shorts</i>, efectivo ni bonos.</p>
    </div>
    ${noData ? siNoData() : ""}
    <div class="toolbar si-toolbar">
      <div class="tabs" role="tablist" aria-label="Vistas de Superinvestors">
        ${SI_TABS.map((t) => html`<button class="tab" role="tab" id="si-tab-${t.id}" data-si-tab="${t.id}" aria-selected="${t.id === s.tab}" aria-controls="si-panel"
          tabindex="${t.id === s.tab ? 0 : -1}">${t.label}${t.long ? html`<span class="tab__long">${t.long}</span>` : ""}<span class="tab__n">${fmtInt(counts[t.id])}</span></button>`)}
      </div>
      <form class="filters" id="si-filters" role="search" onsubmit="return false">
        <label class="search"><span class="sr-only">Buscar</span><span class="search__icon" aria-hidden="true">⌕</span>
          <input id="q" type="search" name="q" value="${s.q}" placeholder="Ticker, empresa o gestor" autocomplete="off" spellcheck="false" maxlength="100">
          <span class="kbd" aria-hidden="true">/</span>
          <button class="search__clear" type="button" data-clear-q aria-label="Borrar búsqueda">×</button></label>
        <span class="si-opt" data-for="consensus"><label class="switch"><input type="checkbox" name="ins" ${s.ins ? new Raw("checked") : ""}> Con compras de insiders</label></span>
        <span class="si-opt seg" data-for="managers"><span class="seg__group" role="group" aria-label="Enfoque">
          ${SI_FOCUS.map(([k, l]) => html`<button type="button" data-focus="${k}" aria-pressed="${k === s.focus}">${l}</button>`)}</span></span>
        <span class="filters__end"><span id="si-meta" aria-live="polite"></span></span>
      </form>
      <p class="rule" id="si-rule"></p>
    </div>
    <div id="si-panel" role="tabpanel" aria-labelledby="si-tab-${s.tab}"></div>
    <p class="note">${d.rules ? html`<b>Acciones Q-o-Q:</b> ${d.rules.actions}. <b>Enmiendas:</b> ${d.rules.amendments}. <b>Mapeo:</b> ${d.rules.mapping}${d.cusip_mapping ? ` (${fmtInt(d.cusip_mapping.mapped)} de ${fmtInt(d.cusip_mapping.n_cusips)} CUSIPs con ticker)` : ""}. ` : ""}
      ${d.generated_at_utc ? html`Generado <span class="mono">${d.generated_at_utc.slice(0, 16).replace("T", " ")} UTC</span>. ` : ""}Valores declarados en cada 13F-HR; no es una recomendación de inversión.</p>
  </div>`.s;

  const panel = document.getElementById("si-panel");
  const form = document.getElementById("si-filters");
  const RULES = {
    cross: "Emisores en el último 13F de al menos un gestor curado y con compras limpias L5 (Form 4) en la ventana del Radar activo. Orden: nivel del Radar, cantidad de fondos y USD limpio.",
    consensus: "Una fila por acción (CUSIP) en cartera de al menos un gestor en su último 13F. Compras netas = NEW + ADD vs. REDUCE + SOLD OUT respecto del 13F anterior.",
    managers: "Cartera = suma de posiciones en acciones (sin opciones ni montos PRN) del último 13F-HR, enmiendas aplicadas.",
  };
  let shown = SI_PAGE;
  function draw() {
    form.querySelectorAll(".si-opt").forEach((el) => { el.hidden = el.dataset.for !== s.tab; });
    document.getElementById("si-rule").textContent = RULES[s.tab];
    let n;
    if (s.tab === "cross") {
      panel.innerHTML = crossTable(d, s).s;
      n = (d.crosses || []).length;
    } else if (s.tab === "consensus") {
      const t = consensusTable(d, s, shown);
      panel.innerHTML = t.body.s; n = t.n;
    } else {
      panel.innerHTML = managersTable(d, s).s;
      n = panel.querySelectorAll("tbody tr").length;
    }
    document.getElementById("si-meta").innerHTML = html`<span class="num">${fmtInt(n)}</span> ${s.tab === "managers" ? (n === 1 ? "gestor" : "gestores") : s.tab === "cross" ? (n === 1 ? "emisor" : "emisores") : (n === 1 ? "acción" : "acciones")}`.s;
  }
  function commit() { history.replaceState(null, "", siHash(s)); shown = SI_PAGE; draw(); measure(); }
  const tabs = [...view.querySelectorAll("[data-si-tab]")];
  const selectTab = (b) => {
    s.tab = b.dataset.siTab;
    s.sort = (SI_SORTS[s.tab] || [])[0] || ""; s.order = "desc";
    tabs.forEach((x) => { const on = x === b; x.setAttribute("aria-selected", String(on)); x.tabIndex = on ? 0 : -1; });
    panel.setAttribute("aria-labelledby", b.id);
    commit();
  };
  tabsWire(view.querySelector(".si-toolbar .tabs"), (b) => selectTab(b));
  let debounce;
  form.q.addEventListener("input", () => { clearTimeout(debounce); debounce = setTimeout(() => { s.q = form.q.value; commit(); }, 180); });
  form.q.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (form.q.value) { form.q.value = ""; s.q = ""; commit(); } else form.q.blur();
  });
  form.querySelector("[data-clear-q]").addEventListener("click", () => { form.q.value = ""; s.q = ""; commit(); form.q.focus(); });
  form.ins.addEventListener("change", () => { s.ins = form.ins.checked; commit(); });
  form.querySelectorAll("[data-focus]").forEach((b) => b.addEventListener("click", () => {
    s.focus = b.dataset.focus;
    form.querySelectorAll("[data-focus]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    commit();
  }));
  document.getElementById("si-root").addEventListener("click", (e) => {
    const sb = e.target.closest("[data-si-sort]");
    if (sb) {
      const k = sb.dataset.siSort;
      if (s.sort === k) s.order = s.order === "desc" ? "asc" : "desc"; else { s.sort = k; s.order = k === "display_name" ? "asc" : "desc"; }
      commit(); return;
    }
    if (e.target.closest("[data-si-more]")) { shown += SI_PAGE; draw(); return; }
    if (e.target.closest("[data-si-reset]")) {
      Object.assign(s, { q: "", ins: false, focus: "" });
      form.q.value = ""; form.ins.checked = false;
      form.querySelectorAll("[data-focus]").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.focus === "")));
      commit(); return;
    }
    if (e.target.closest("a, button")) return;
    const tr = e.target.closest("tr[data-href]");
    if (tr && !window.getSelection()?.toString()) location.hash = tr.dataset.href;
  });
  panel.addEventListener("keydown", (e) => {
    const tr = e.target.closest?.("tr[data-href]");
    if (tr && e.key === "Enter" && e.target === tr) location.hash = tr.dataset.href;
  });
  draw();
}

// ---- manager file (#/superinvestors/{cik})
async function renderManager(cik, qs, token) {
  view.innerHTML = skeletonPage().s;
  let d;
  try { d = await source.manager13f(cik); }
  catch (e) {
    if (!stale(token)) {
      view.innerHTML = e instanceof ApiError && e.status === 404
        ? html`${backButton()}<div class="empty"><h2>Gestor sin datos 13F</h2><p>${e.message}</p><a class="btn" href="#/superinvestors?tab=managers">Ver gestores curados</a></div>`.s
        : html`${backButton()}${stateBlock(e)}`.s;
    }
    return;
  }
  if (stale(token)) return;
  document.title = `${d.display_name} (13F) — Insider Intelligence`;
  const f = SI_FILTERS.some(([k]) => k === qs.get("f")) ? qs.get("f") : "all";
  const k = d.counts || {};
  const opt = d.options || {}, prn = d.principal || {};
  const ev = d.quality_events || [];
  view.innerHTML = html`<div id="mgr-root">
    <div class="page-head">
      ${backButton()}
      <span class="eyebrow">Ficha 13F del gestor · ${d.focus_label}</span>
      <div class="page-head__top"><h1>${d.display_name}</h1>${d.value_scale === 1000 ? html`<span class="tag" title="El filer declaró value en miles: ×1.000 aplicado tras validarlo contra otros 13F">×1000</span>` : ""}</div>
      <dl class="facts">
        <div class="fact"><dt>Referencia</dt><dd>${d.known_for}</dd></div>
        <div class="fact"><dt>Nombre en EDGAR</dt><dd>${d.edgar_name_now || d.edgar_name}</dd></div>
        <div class="fact"><dt>CIK</dt><dd>${copyButton(d.cik)}</dd></div>
        <div class="fact"><dt>Período (periodOfReport)</dt><dd class="num">${fmtDate(d.period)}</dd></div>
        <div class="fact"><dt>Presentado</dt><dd class="num">${fmtDate(d.filing_date)}</dd></div>
        <div class="fact"><dt>Comparado con</dt><dd class="num">${fmtDate(d.prev_period)}${d.prev_period && !d.periods_consecutive ? html` <span class="tag" title="El 13F anterior disponible no es el trimestre inmediatamente previo">salto</span>` : ""}</dd></div>
      </dl>
      <div class="links">${secLink(d.sec_url, "13F-HR en SEC.gov")}${secLink(d.sec_filings_url, "Todos los 13F del gestor en EDGAR")}
        ${d.amendments_applied ? html`<span class="muted">${plural(d.amendments_applied, "enmienda 13F-HR/A aplicada", "enmiendas 13F-HR/A aplicadas")}</span>` : ""}</div>
      <dl class="summary si-kpis">
        <div><dt>Cartera 13F declarada</dt><dd title="${fmtUsdFull(d.value_usd)}">${fmtUsd(d.value_usd)}<small>${d.prev_value_usd ? `antes ${fmtUsd(d.prev_value_usd)}` : "acciones, sin opciones"}</small></dd></div>
        <div><dt>Posiciones</dt><dd>${fmtInt(d.n_positions)}<small>${fmtInt(d.n_positions_mapped)} con ticker</small></dd></div>
        <div><dt>Nuevas · aumentos</dt><dd class="is-clean">${fmtInt(k.NEW)} · ${fmtInt(k.ADD)}</dd></div>
        <div><dt>Reducciones · salidas</dt><dd>${fmtInt(k.REDUCE)} · ${fmtInt(k.SOLD_OUT)}</dd></div>
      </dl>
      <p class="si-limit"><b>Rezago regulatorio:</b> el 13F-HR se presenta hasta 45 días después del ${fmtDate(d.period)}; muestra sólo posiciones largas en valores 13(f) de EE. UU.${opt.n_rows ? ` Opciones (${opt.n_rows} filas, ${fmtUsd(opt.value_usd)} nocional declarado) y` : ""}${prn.n_rows ? `${opt.n_rows ? "" : " Montos"} PRN (${prn.n_rows} filas)` : ""}${opt.n_rows || prn.n_rows ? " se cuentan aparte, nunca como acciones." : ""}</p>
    </div>
    ${portfolioBlock(d)}
    <div class="toolbar si-toolbar">
      <div class="filters"><span class="seg"><span class="seg__group" role="group" aria-label="Filtrar por actividad" id="mgr-f">
        ${SI_FILTERS.map(([key, label, a]) => html`<button type="button" data-f="${key}" aria-pressed="${key === f}">${label} <span class="seg__n">${a ? fmtInt(k[a]) : fmtInt(d.holdings.length)}</span></button>`)}</span></span>
        <span class="filters__end"><span id="mgr-meta" aria-live="polite"></span></span></div>
    </div>
    <div id="mgr-panel"></div>
    ${d.filings?.length || ev.length ? html`<details class="more-data"><summary>Filings usados y eventos de calidad (${fmtInt(ev.length)})</summary>
      <ul class="cite-list si-sources">${d.filings.map((p) => html`<li class="cite"><div class="cite__head"><span class="cite__src">período ${p.period}</span></div>
        ${p.sources.map((x) => html`<p class="cite__field">${secLink(x.sec_url, x.accession, "mono sec")} · ${x.form}${x.amendment_type ? ` (${x.amendment_type})` : ""} · presentado ${x.filing_date} · ${x.n_rows ?? "—"} filas · rol: ${x.role}${x.inferred_restatement ? " (reexpresión inferida)" : ""}</p>`)}</li>`)}
        ${ev.map((e) => html`<li class="cite"><div class="cite__head"><span class="reason">${e.code}</span><span class="cite__src">${e.severity}${e.accession ? ` · ${e.accession}` : ""}</span></div><p class="cite__field">${e.detail}</p></li>`)}</ul></details>` : ""}
  </div>`.s;

  const panel = document.getElementById("mgr-panel");
  let filter = f;
  let pfActive = null; // donut / legend item under the pointer or focus (CUSIP)
  function draw() {
    const act = SI_FILTERS.find(([key]) => key === filter)[2];
    const rows = act ? d.holdings.filter((h) => h.action === act) : d.holdings;
    document.getElementById("mgr-meta").innerHTML = html`<span class="num">${fmtInt(rows.length)}</span> ${rows.length === 1 ? "posición" : "posiciones"}`.s;
    if (!rows.length) { panel.innerHTML = html`<div class="empty"><h2>Sin posiciones en este filtro</h2><p>Ninguna posición de ${d.display_name} cumple «${SI_FILTERS.find(([key]) => key === filter)[1].toLowerCase()}» en el 13F del ${fmtDate(d.period)}.</p></div>`.s; return; }
    const maxW = Math.max(...rows.map((h) => h.weight_pct || h.prev_weight_pct || 0), 1);
    panel.innerHTML = html`<table class="table si-hold"><caption class="sr-only">Posiciones 13F de ${d.display_name}</caption><thead><tr>
        <th scope="col" class="c-issuer">Ticker · empresa</th><th scope="col" class="r c-w">Peso</th><th scope="col" class="r c-usd">Valor USD</th>
        <th scope="col" class="r c-sh">Acciones</th><th scope="col" class="r c-chg">Cambio Q-o-Q</th><th scope="col" class="c-ins">Insiders</th></tr></thead>
      <tbody>${rows.map((h) => {
        const w = h.action === "SOLD_OUT" ? h.prev_weight_pct : h.weight_pct;
        return html`<tr data-k="${h.cusip}" class="${h.cusip === pfActive ? "is-hl" : ""}">
          <td class="c-issuer"><div class="issuer"><div class="issuer__top">${siIssuerLink(h.radar, h.ticker || h.cusip)}${h.ticker ? "" : html`<span class="tag" title="CUSIP sin ticker resuelto: nameOfIssuer y CUSIP declarados">CUSIP</span>`}</div>
            <span class="issuer__name" title="${h.name} · ${h.title} · CUSIP ${h.cusip}${h.n_rows > 1 ? ` · ${h.n_rows} filas consolidadas` : ""}">${h.name}</span></div></td>
          <td class="r c-w" data-label="Peso"><span class="num ${h.action === "SOLD_OUT" ? "muted" : ""}" title="${h.action === "SOLD_OUT" ? "Peso en el 13F anterior" : ""}">${fmtPctEs(w)}</span>
            <span class="minibar" aria-hidden="true"><span style="width:${Math.max(1, (100 * (w || 0)) / maxW).toFixed(1)}%"></span></span></td>
          <td class="r c-usd" data-label="Valor USD"><span class="usd" title="${fmtUsdFull(h.value_usd)}">${h.action === "SOLD_OUT" ? "—" : fmtUsd(h.value_usd)}</span></td>
          <td class="r c-sh" data-label="Acciones"><span class="num">${fmtInt(h.shares)}</span>${!isNil(h.prev_shares) ? html`<span class="sub num">antes ${fmtInt(h.prev_shares)}</span>` : ""}</td>
          <td class="r c-chg" data-label="Cambio Q-o-Q">${actCell(h, h.possible_split)}</td>
          <td class="c-ins" data-label="Insiders">${radarBadge(h.radar) || html`<span class="muted">—</span>`}</td>
        </tr>`;
      })}</tbody></table>
      ${rows.some((h) => h.possible_split) ? html`<p class="note">* El cociente de acciones entre trimestres es entero: puede ser un split y no una compra o venta.</p>` : ""}`.s;
  }
  const setFilter = (b) => {
    filter = b.dataset.f;
    view.querySelectorAll("[data-f]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    history.replaceState(null, "", filter === "all" ? `#/superinvestors/${d.cik}` : `#/superinvestors/${d.cik}?f=${filter}`);
    draw();
  };
  document.getElementById("mgr-f").addEventListener("click", (e) => {
    const b = e.target.closest("[data-f]");
    if (b) setFilter(b);
  });
  draw();
  portfolioWire(d, {
    onActive: (k) => {
      pfActive = k;
      panel.querySelectorAll("tr[data-k]").forEach((tr) => tr.classList.toggle("is-hl", tr.dataset.k === k));
    },
    onPick: (k) => { // scroll to the position's row (showing every position first if a filter hides it)
      let tr = panel.querySelector(`tr[data-k="${CSS.escape(k)}"]`);
      if (!tr) { setFilter(view.querySelector('[data-f="all"]')); tr = panel.querySelector(`tr[data-k="${CSS.escape(k)}"]`); }
      if (!tr) return;
      const smooth = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      tr.scrollIntoView({ behavior: smooth ? "smooth" : "auto", block: "center" });
      tr.classList.remove("is-flash"); void tr.offsetWidth; tr.classList.add("is-flash");
    },
  });
}

// ---- manager page: "Composición de cartera" (donut top 8 + Resto) and quarter activity bar.
// Math in web/charts.js (pure, tested under Node); every number comes from managers/{cik}.json.
const ROT_LABEL = { NEW: "Nuevas", ADD: "Aumentos", HOLD: "Sin cambio", REDUCE: "Reducciones" };
const pct1 = (n) => `${Number(n).toFixed(1).replace(".", ",")}${NB}%`;
const pfCenter = (C) => html`<span class="pf__big num">${compactUsd(C.total)}</span><span class="pf__lbl">Valor 13F</span>
  <span class="pf__sub num">Top 10: ${pct1(C.top10Pct)}</span>`;
const pfReadout = (s) => html`<span class="pf__big pf__big--t ${s.rest ? "" : "mono"}">${s.label}</span><span class="pf__sub num">${pct1(s.pctShown)}</span>
  <span class="pf__lbl num">${compactUsd(s.value)}</span>`;
function portfolioBlock(d) {
  const C = composition(d.holdings);
  if (!C.n) return "";
  const R = rotation(d.holdings);
  const arcs = donutArcs(C.segments.map((s) => s.pct));
  const segName = (s) => (s.rest ? `Resto · ${plural(s.n, "posición", "posiciones")}` : s.name);
  const rotParts = R.parts.filter((p) => p.value > 0);
  return html`<section class="pf" aria-labelledby="h-pf">
    <div class="pf__head"><h2 class="h3" id="h-pf">Composición de cartera</h2>
      <span class="section__aside">${plural(C.n, "posición activa", "posiciones activas")} · % del valor 13F declarado</span></div>
    <div class="pf__body">
      <div class="pf__donut">
        <svg viewBox="0 0 200 200" aria-label="Composición: ${C.segments.map((s) => `${s.label} ${pct1(s.pctShown)}`).join(", ")}">
          ${C.segments.map((s, k) => html`<path class="pf__seg pf-c${s.rest ? "0" : s.slot}" d="${arcs[k].d}" data-k="${s.key}" tabindex="0" role="button"
            aria-label="${segName(s)}${s.rest ? "" : ` (${s.label})`}: ${pct1(s.pctShown)}, ${fmtUsd(s.value)}"></path>`)}
        </svg>
        <div class="pf__center" id="pf-center" aria-live="polite">${pfCenter(C)}</div>
      </div>
      <ul class="pf__legend" style="--rows:${Math.ceil(C.segments.length / 2)}" aria-label="Top ${C.top.length}${C.rest ? " + Resto" : ""}">
        ${C.segments.map((s) => html`<li><button type="button" class="pf__item" data-k="${s.key}" ${s.rest ? "disabled" : ""}
          title="${s.rest ? "" : `${s.name} · ir a la fila`}"><span class="sw pf-c${s.rest ? "0" : s.slot}"></span>
          <b class="${s.rest ? "" : "mono"}">${s.label}</b><span class="pf__name">${s.rest ? plural(s.n, "posición", "posiciones") : s.name}</span>
          <span class="num">${pct1(s.pctShown)}</span><span class="num muted pf__usd" title="${fmtUsdFull(s.value)}">${fmtUsd(s.value)}</span></button></li>`)}
      </ul>
      <div class="pf__rot">
        <div class="pf__rothead"><span class="label">Actividad del trimestre</span>
          <span class="muted">% del valor actual${d.prev_period ? ` · vs. 13F del ${fmtDate(d.prev_period)}` : ""}</span></div>
        ${rotParts.length || R.unknown.value ? html`<div class="rotbar" role="img" aria-label="${R.parts.map((p) => `${p.action} ${pct1(p.pct)}`).join(", ")}${R.unknown.n ? `, sin 13F anterior ${pct1(R.unknown.pct)}` : ""}; ${R.soldOut.n} SOLD_OUT">
          ${rotParts.map((p) => html`<span class="rotbar__seg rot-${p.action}" style="flex-grow:${p.pct.toFixed(4)}" title="${p.action} · ${ROT_LABEL[p.action]}: ${pct1(p.pct)} (${plural(p.n, "posición", "posiciones")})"></span>`)}
          ${R.unknown.value ? html`<span class="rotbar__seg rot-unknown" style="flex-grow:${R.unknown.pct.toFixed(4)}" title="Sin 13F anterior para comparar: ${pct1(R.unknown.pct)}"></span>` : ""}</div>` : ""}
        <ul class="rotlegend">
          ${R.parts.map((p) => html`<li><span class="sw rot-${p.action}"></span><b class="mono">${p.action}</b><span class="num">${pct1(p.pct)}</span><small class="muted num">${fmtInt(p.n)}</small></li>`)}
          ${R.unknown.n ? html`<li><span class="sw rot-unknown"></span><b>Sin comparación</b><span class="num">${pct1(R.unknown.pct)}</span><small class="muted num">${fmtInt(R.unknown.n)}</small></li>` : ""}
          <li class="rotlegend__sold"><b class="mono">SOLD_OUT</b><span class="num">${fmtInt(R.soldOut.n)}</span><small class="muted">${R.soldOut.n === 1 ? "posición vendida" : "posiciones vendidas"}${R.soldOut.n ? html` · ${pct1(R.soldOut.prevPct)} del 13F anterior` : ""}</small></li>
        </ul>
      </div>
    </div>
  </section>`;
}
function portfolioWire(d, { onActive, onPick }) {
  const pf = view.querySelector(".pf");
  if (!pf) return;
  const C = composition(d.holdings);
  const byKey = new Map(C.segments.map((s) => [s.key, s]));
  const center = document.getElementById("pf-center");
  let current = null;
  const set = (k) => {
    if (k === current) return;
    current = k;
    const s = k ? byKey.get(k) : null;
    pf.classList.toggle("has-active", Boolean(s));
    pf.querySelectorAll("[data-k]").forEach((el) => el.classList.toggle("is-active", el.dataset.k === k));
    center.innerHTML = (s ? pfReadout(s) : pfCenter(C)).s;
    onActive(s && !s.rest ? k : null);
  };
  const keyOf = (e) => e.target.closest?.("[data-k]")?.dataset.k || null;
  pf.addEventListener("pointerover", (e) => { const k = keyOf(e); if (k) set(k); });
  pf.querySelector(".pf__body").addEventListener("pointerleave", () => set(null));
  pf.addEventListener("focusin", (e) => set(keyOf(e)));
  pf.addEventListener("focusout", (e) => { if (!pf.contains(e.relatedTarget)) set(null); });
  const pick = (e) => {
    const k = keyOf(e);
    if (k && !byKey.get(k)?.rest) onPick(k);
  };
  pf.addEventListener("click", pick);
  pf.addEventListener("keydown", (e) => {
    if ((e.key === "Enter" || e.key === " ") && e.target.matches("path[data-k]")) { e.preventDefault(); pick(e); }
  });
}

// ---- dossier block: "Tenencia institucional (13F curados)"
function holdingsBlock(si, i) {
  if (!si || si.status !== "ok") return "";
  const e = siLookup(siIndex(si), i.issuer_cik, [i.ticker, ...(i.edgar_tickers || [])]);
  const rows = [];
  (e?.rows || []).forEach((r) => r.holders.forEach((h) => { if (h.a !== "SOLD_OUT") rows.push({ ...h, row: r }); }));
  rows.sort((a, b) => b.w - a.w);
  return html`<section class="section" aria-labelledby="h-13f">
    <div class="section__head"><h2 class="h2" id="h-13f">Tenencia institucional (13F curados) <span class="count">${plural(new Set(rows.map((x) => x.m)).size, "fondo", "fondos")}</span></h2>
      <span class="section__aside">último 13F-HR de cada gestor · rezago de hasta 45 días tras el cierre del trimestre</span></div>
    ${rows.length ? html`<table class="table table--static si-dossier"><thead><tr><th scope="col">Gestor</th><th scope="col">Clase</th><th scope="col" class="r">Peso en su cartera</th>
        <th scope="col" class="r">Valor USD</th><th scope="col" class="r">Último trimestre</th><th scope="col" class="r">Período · presentado</th></tr></thead>
      <tbody>${rows.map((x) => {
        const m = si.managers[x.m] || {};
        return html`<tr><td class="full"><a href="#/superinvestors/${m.cik}">${m.display_name}</a><span class="sub">${m.known_for}</span></td>
          <td data-label="Clase"><span class="mono">${x.row.ticker || x.row.cusip}</span> <span class="muted">${x.row.title || ""}</span></td>
          <td class="r" data-label="Peso en su cartera"><span class="num">${fmtPctEs(x.w)}</span></td>
          <td class="r" data-label="Valor USD"><span class="usd" title="${fmtUsdFull(x.v)}">${fmtUsd(x.v)}</span></td>
          <td class="r" data-label="Último trimestre">${actCell(x)}</td>
          <td class="r" data-label="Período · presentado"><span class="num">${fmtDate(m.period)}</span><span class="sub num">${fmtDate(m.filing_date)}</span></td></tr>`;
      })}</tbody></table>`
      : html`<p class="si-empty">Ningún gestor curado declara esta acción en su último 13F-HR (período ${si.latest_period || "—"}). <a href="#/superinvestors?tab=consensus">Ver consenso</a></p>`}
  </section>`;
}

// ------------------------------------------------------------------ global interactions
document.addEventListener("click", async (e) => {
  const tog = e.target.closest("[data-toggle]");
  if (tog) {
    const row = document.getElementById(tog.dataset.toggle);
    if (row) {
      const open = row.hidden;
      row.hidden = !open;
      tog.setAttribute("aria-expanded", String(open));
    }
    return;
  }
  const cp = e.target.closest("[data-copy]");
  if (cp) {
    try { await navigator.clipboard.writeText(cp.dataset.copy); }
    catch (_) { // clipboard API unavailable (http, permissions): select the text instead
      const r = document.createRange(); r.selectNodeContents(cp.firstChild); getSelection().removeAllRanges(); getSelection().addRange(r);
    }
    cp.setAttribute("data-copied", "");
    cp.querySelector(".copy__icon").textContent = "copiado";
    setTimeout(() => { cp.removeAttribute("data-copied"); cp.querySelector(".copy__icon").textContent = "copiar"; }, 1400);
    return;
  }
  if (e.target.closest("[data-back]")) {
    if (inAppNavs > 0) history.back(); else location.hash = "#/radar";
  }
});
document.addEventListener("keydown", (e) => {
  if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey) return;
  const t = e.target;
  if (t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement || t?.isContentEditable) return;
  const q = document.getElementById("q");
  if (q) { e.preventDefault(); q.focus(); q.select(); }
  else { e.preventDefault(); location.hash = "#/radar"; }
});

const themeBtn = document.getElementById("theme-toggle");
const syncThemeLabel = () => themeBtn.setAttribute("aria-label", root.dataset.theme === "dark" ? "Cambiar a tema claro" : "Cambiar a tema oscuro");
themeBtn.addEventListener("click", () => {
  root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
  try { localStorage.setItem("ii-theme", root.dataset.theme); } catch (_) { /* ignore */ }
  syncThemeLabel();
});
syncThemeLabel();

window.addEventListener("hashchange", () => {
  inAppNavs += 1;
  const toRadar = location.hash.startsWith("#/radar");
  route().then(() => { if (!toRadar) { window.scrollTo(0, 0); view.focus({ preventScroll: true }); } });
});
refreshStatus();
setInterval(refreshStatus, 5 * 60 * 1000);
route();
