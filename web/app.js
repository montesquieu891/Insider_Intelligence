// Insider Intelligence — web MVP (vanilla ES module, no build step).
//
// Talks only to the read-only REST API (/health, /api/*), so the static files can be hosted
// elsewhere (set <meta name="api-base">). Every value comes from SEC EDGAR via the API: no
// market prices, no scores. All interpolated text is HTML-escaped by the `html` tag below and
// only https://www.sec.gov / https://data.sec.gov links are rendered as external hrefs.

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
  manifestSets ||= { issuers: new Set(m.issuer_ciks), owners: new Set(m.owner_ciks) };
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
function filterClusters(items, p, windowEnd) { // api/app.py::_cluster_filters (+ _days)
  const min = isNil(p.min_usd) ? null : Number(p.min_usd);
  const since = isNil(p.days) ? null : dayMs(windowEnd) - Number(p.days) * 864e5;
  return items.filter((x) =>
    (min === null || (x.total_usd !== null && x.total_usd >= min))
    && (!isTrue(p.c_level_only) || x.has_c_level === true)
    && (!isTrue(p.exclude_fpi) || x.is_fpi !== true) // unknown FPI status is kept, never guessed
    && (since === null || (!!x.trigger_acceptance_date_et && dayMs(x.trigger_acceptance_date_et) > since))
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
  const [all, h] = await Promise.all([staticJson(file), staticJson("health.json")]);
  const items = tiers ? all.items.filter((x) => tiers.includes(x.tier)) : all.items;
  return pageOf(sortClusters(filterClusters(items, p, h.window.end),
    p.sort || "trigger_acceptance_utc", p.order || "desc"), p);
}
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
];
let navToken = 0;
let inAppNavs = 0;
const stale = (token) => token !== navToken;
async function route() {
  const hash = location.hash || "#/radar";
  const token = ++navToken;
  for (const [re, fn] of routes) {
    const m = hash.match(re);
    if (!m) continue;
    const section = hash.startsWith("#/funnel") ? "funnel" : "radar";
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
  return { tab, q: qs.get("q") || "", clevel: qs.get("clevel") === "1", nofpi: qs.get("nofpi") === "1",
           min: MIN_OPTIONS.some(([v]) => v === min) ? min : 0, sort, order: qs.get("order") === "asc" ? "asc" : "desc" };
}
function radarHash(s) {
  const qs = new URLSearchParams();
  qs.set("tab", s.tab);
  if (s.q) qs.set("q", s.q);
  if (s.clevel) qs.set("clevel", "1");
  if (s.nofpi) qs.set("nofpi", "1");
  if (s.min) qs.set("min", String(s.min));
  if (s.sort !== DEFAULT_SORT) qs.set("sort", s.sort);
  if (s.order !== "desc") qs.set("order", s.order);
  return `#/radar?${qs}`;
}
const sortFor = (tab, s) => (tab.tier === "large_single_buy" && !SINGLE_SORTS.includes(s.sort) ? DEFAULT_SORT : s.sort);
function radarRequest(tab, s, limit, offset) {
  const params = { q: s.q.trim(), c_level_only: s.clevel, exclude_fpi: s.nofpi, sort: sortFor(tab, s), order: s.order, limit, offset };
  if (tab.tier === "large_single_buy") return source.singles({ ...params, min_usd: Math.max(s.min, 100000) });
  return source.clusters({ ...params, tier: tab.tier, min_usd: s.min || undefined });
}
const activeFilters = (s) => Number(!!s.q.trim()) + Number(s.clevel) + Number(s.nofpi) + Number(s.min > 0);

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
      const page = await radarRequest(tab, s, PAGE, items.length);
      if (id !== reqId || stale(token)) return;
      items = items.concat(page.items);
      total = page.total;
      panel.removeAttribute("aria-busy");
      document.getElementById("result-meta").innerHTML = html`<span class="num">${fmtInt(total)}</span> ${total === 1 ? "resultado" : "resultados"}`.s;
      if (!items.length) { panel.innerHTML = emptyRadar(tab, s).s; return; }
      panel.innerHTML = html`${tableShell(items.map((c) => radarRow(c, tab)))}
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
    Object.assign(s, { q: "", clevel: false, nofpi: false, min: 0 });
    form.q.value = ""; form.clevel.checked = false; form.nofpi.checked = false;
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

function radarRow(c, tab) {
  const single = tab.tier === "large_single_buy";
  const identical = !single && c.all_buyers_identical_price;
  return html`<tr class="row-link" data-href="#/company/${c.issuer_cik}" tabindex="0">
    <td class="c-issuer"><div class="issuer"><div class="issuer__top">
      <a class="ticker" href="#/company/${c.issuer_cik}">${c.ticker || "s/ticker"}</a>${issuerTags(c)}</div>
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
  try { [d, titles] = await Promise.all([source.company(cik), reasonTitles()]); }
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

    <section class="section" aria-labelledby="h-tx">
      <div class="section__head"><h2 class="h2" id="h-tx">Transacciones P del emisor</h2>
        <span class="section__aside">montos y precios declarados en cada Form 4</span></div>
      <div class="subtabs" role="tablist" aria-label="Compras limpias o filtradas">
        <button class="tab" role="tab" id="tt-clean" data-ttab="clean" aria-selected="true" aria-controls="tx-panel">Compras Limpias (L5) <span class="tab__n">${fmtInt(d.clean_purchases.length)}</span></button>
        <button class="tab" role="tab" id="tt-noise" data-ttab="noise" aria-selected="false" aria-controls="tx-panel" tabindex="-1">Ruido Filtrado <span class="tab__n">${fmtInt(d.excluded_purchases.length)}</span></button>
      </div>
      <div id="tx-panel" role="tabpanel" aria-labelledby="tt-clean"></div>
    </section>`.s;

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
