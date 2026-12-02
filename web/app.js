// Insider Intelligence — T6 web MVP (vanilla ES module, no build step).
//
// Talks only to the read-only REST API (/health, /api/*), so the static files can be hosted
// elsewhere (set <meta name="api-base">). Every value comes from SEC EDGAR via the API: no
// market prices, no scores. All interpolated text is HTML-escaped by the `html` tag below and
// only https://www.sec.gov / https://data.sec.gov links are rendered as external hrefs.

const API_BASE = (document.querySelector('meta[name="api-base"]')?.content || "").replace(/\/$/, "");
const view = document.getElementById("view");
const statusbar = document.getElementById("statusbar");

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
const fmtInt = (n) => (n === null || n === undefined ? "—" : nfInt.format(n));
const fmtUsdFull = (n) => (n === null || n === undefined ? "—" : nfUsd0.format(n));
function fmtUsd(n) {
  if (n === null || n === undefined) return "—";
  const a = Math.abs(n);
  if (a >= 1e9) return `$${(n / 1e9).toFixed(2)}B`;
  if (a >= 1e6) return `$${(n / 1e6).toFixed(2)}M`;
  return nfUsd0.format(n);
}
const fmtShares = (s) => (s === null || s === undefined || s === "" ? "—" : nfShares.format(Number(s)));
function fmtPrice(s) {
  if (s === null || s === undefined || s === "") return "—";
  const [i, d = ""] = String(s).split(".");
  return `$${nfInt.format(Number(i))}.${d.padEnd(2, "0")}`; // declared decimals kept literally
}
const fmtPct = (n) => (n === null || n === undefined ? "—" : `${n.toFixed(1)} %`);
// The API returns ET wall-clock ISO strings ("2026-12-01T08:30:00-05:00"): no tz math needed.
const fmtEt = (iso, secs = true) => (iso ? `${iso.slice(0, 10)} ${iso.slice(11, secs ? 19 : 16)} ET` : "—");
const fmtDate = (d) => (d ? String(d).slice(0, 10) : "—");
const uniq = (xs) => [...new Set((xs || []).filter(Boolean))];

const WINDOW_CLASS = { "Pre-market < 09:00 ET": "pre", Intraday: "intra", "Post-close": "post" };
const windowPill = (label) => html`<span class="win win--${WINDOW_CLASS[label] || "post"}">${label || "—"}</span>`;

const TIER_LABEL = {
  primary_cluster: "Cluster primario",
  watch_cluster_2: "En observación",
  large_single_buy: "Compra grande",
  flagged_identical_price: "Precio idéntico",
};
const tierPill = (t) => html`<span class="tier tier--${t}">${TIER_LABEL[t] || t}</span>`;

// exclusion_reasons -> short literal badge (full rule label in the tooltip, from the API)
const REASON_LABEL = {
  not_acquisition: "no adquisición",
  price_missing_or_non_positive: "precio ≤ 0",
  shares_missing_or_non_positive: "acciones ≤ 0",
  filing_lag_out_of_range: "lag fuera de rango",
  missing_acceptance_datetime: "sin acceptance",
  bdc_or_fund: "fondo / BDC",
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

// ------------------------------------------------------------------ API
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
  const r = await fetch(url, { headers: { Accept: "application/json" } });
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail || detail; } catch (_) { /* non-JSON error */ }
    throw new ApiError(r.status, typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return r.json();
}

// Funnel payload carries the published rules (tier text, reason labels): cache it per sync.
let funnelCache = null;
async function getFunnel(force = false) {
  if (!funnelCache || force) funnelCache = api("/api/stats/funnel").catch((e) => { funnelCache = null; throw e; });
  return funnelCache;
}
async function reasonTitles() {
  try { return Object.fromEntries(Object.entries((await getFunnel()).rules.exclusion_reasons).map(([k, v]) => [k, `[${v.step}] ${v.label}`])); }
  catch (_) { return {}; }
}

// ------------------------------------------------------------------ shared fragments
function stateBlock(err) {
  if (err instanceof ApiError && err.status === 503) {
    return html`<div class="state"><h2>Todavía no hay datos sincronizados</h2>
      <p>Ejecutá el monitor incremental para poblar <span class="mono">data/live/serving/</span>:</p>
      <code>python -m insider_intel.live.sync --days 14 --intraday</code></div>`;
  }
  if (err instanceof ApiError && err.status === 404) {
    return html`<div class="state"><h2>Sin compras P en la ventana sincronizada</h2>
      <p class="muted">${err.message}</p><p><a href="#/radar">← Volver al radar</a></p></div>`;
  }
  return html`<div class="state state--error"><h2>No se pudo cargar</h2><p>${err?.message || String(err)}</p></div>`;
}
const loading = (rows = 6) => html`<div class="table-wrap" aria-busy="true">${Array.from({ length: rows }, () =>
  html`<div style="padding:12px 14px;border-bottom:1px solid var(--line)"><div class="skeleton"></div></div>`)}</div>`;

function issuerBadges(x) {
  const flags = x.universe_flags || [];
  return html`<span class="badges">
    ${x.is_fpi ? html`<span class="badge badge--fpi" title="Foreign Private Issuer: presenta 20-F / 6-K en EDGAR">FPI</span>` : ""}
    ${flags.includes("not_major_us_exchange") ? html`<span class="badge badge--otc" title="Sin cotización vigente en una bolsa nacional mayor de EE. UU. (según EDGAR)">OTC/No-Mayor</span>` : ""}
    ${x.has_c_level ? html`<span class="badge badge--clevel" title="${(x.c_level_titles || []).join(" · ")}">C-Level</span>` : ""}
    ${x.is_spac_sic || flags.includes("spac_sic_6770") ? html`<span class="badge badge--regime" title="SIC 6770 (blank check)">SPAC</span>` : ""}
    ${x.is_fund_or_bdc_edgar || flags.includes("fund_or_bdc_edgar") ? html`<span class="badge badge--regime" title="Fondo / BDC según EDGAR">BDC/Fondo</span>` : ""}
    ${flags.includes("submissions_unavailable") ? html`<span class="badge badge--muted" title="No se pudo leer submissions JSON del emisor">sin metadatos</span>` : ""}
  </span>`;
}

function ownerLinks(owners) {
  return html`${(owners || []).map((o, i) => html`${i ? html`<br>` : ""}${o.owner_cik
    ? html`<a href="#/insider/${cik10(o.owner_cik)}">${o.owner_name || o.owner_cik}</a>`
    : html`<span>${o.owner_name || "—"}</span>`}`)}`;
}
const ownerRoles = (owners) => html`${(owners || []).map((o, i) => html`${i ? html`<br>` : ""}<span>${o.officer_title || (o.roles || []).join(", ") || "—"}</span>`)}`;

function footnoteCell(text) {
  if (!text) return html`<span class="muted">—</span>`;
  return html`<details class="fn"><summary>footnote</summary><blockquote>${text}</blockquote></details>`;
}
function reasonBadges(reasons, titles) {
  return html`<span class="badges">${(reasons || []).map((r) =>
    html`<span class="badge badge--reason" title="${titles[r] || r}">${REASON_LABEL[r] || r}</span>`)}</span>`;
}
function evidenceCell(ev) {
  if (!ev?.length) return "";
  return html`<details class="fn"><summary>evidencia literal (${ev.length})</summary>
    <ul class="evidence">${ev.map((e) => html`<li>${e}</li>`)}</ul></details>`;
}

// ------------------------------------------------------------------ status bar
async function refreshStatus() {
  try {
    const [h, f] = await Promise.all([api("/health"), getFunnel(true).catch(() => null)]);
    if (h.status === "no_data") {
      statusbar.innerHTML = html`<span class="statusbar__item"><span class="dot dot--off"></span>Sin datos: ejecutá <span class="mono">python -m insider_intel.live.sync</span></span>`.s;
      return;
    }
    const w = h.window;
    const atom = h.intraday_atom || {};
    statusbar.innerHTML = html`
      <span class="statusbar__item" title="Antigüedad: ${h.age_hours} h">
        <span class="dot ${h.status === "stale" ? "dot--stale" : ""}"></span>
        <span class="statusbar__label">Último sync</span><b>${fmtEt(h.last_sync_et, false)}</b>
        ${h.status === "stale" ? html`<span class="badge badge--otc">desactualizado</span>` : ""}
      </span>
      <span class="statusbar__item"><span class="statusbar__label">Ventana</span>
        <b>${w.days} días</b><span class="muted">${w.start} → ${w.end}</span></span>
      <span class="statusbar__item"><span class="statusbar__label">Form 4 inspeccionados</span><b>${fmtInt(h.filings_inspected)}</b></span>
      <span class="statusbar__item"><span class="statusbar__label">Ruido filtrado</span>
        <b>${fmtPct(f?.headline?.noise_filtered_pct)}</b>
        <span class="muted">${f ? `${fmtInt(f.headline.p_rows_filtered)} de ${fmtInt(f.headline.p_rows_raw)} compras P` : ""}</span></span>
      <span class="statusbar__item opt-sm"><span class="statusbar__label">Intradía</span>
        <b>${atom.enabled ? (atom.status === "ok" ? `${fmtInt(atom.in_window_accessions)} filings Atom` : atom.status) : "off"}</b></span>`.s;
  } catch (e) {
    statusbar.innerHTML = html`<span class="statusbar__item"><span class="dot dot--off"></span>API no disponible: ${e.message}</span>`.s;
  }
}

// ------------------------------------------------------------------ router
const routes = [
  [/^#\/radar(?:\?(.*))?$/, (m, t) => renderRadar(new URLSearchParams(m[1] || ""), t)],
  [/^#\/company\/(\d{1,10})$/, (m, t) => renderCompany(cik10(m[1]), t)],
  [/^#\/insider\/(\d{1,10})$/, (m, t) => renderInsider(cik10(m[1]), t)],
  [/^#\/funnel$/, (m, t) => renderFunnel(m, t)],
];
let navToken = 0;
async function route() {
  const hash = location.hash || "#/radar";
  const token = ++navToken;
  for (const [re, fn] of routes) {
    const m = hash.match(re);
    if (m) {
      const section = hash.startsWith("#/funnel") ? "funnel" : "radar";
      document.querySelectorAll("[data-nav]").forEach((a) => {
        if (a.dataset.nav === section) a.setAttribute("aria-current", "page");
        else a.removeAttribute("aria-current");
      });
      await fn(m, token);
      return;
    }
  }
  location.replace("#/radar");
}
const stale = (token) => token !== navToken;

// ------------------------------------------------------------------ view: Market Radar
const TABS = [
  { id: "primary", label: "Clusters Primarios", tier: "primary_cluster" },
  { id: "watch", label: "En Observación", tier: "watch_cluster_2" },
  { id: "large", label: "Compras Grandes", tier: "large_single_buy" },
  { id: "identical", label: "Precio Idéntico (Auditado)", tier: "flagged_identical_price", audit: true },
];
const MIN_OPTIONS = [[0, "Todos"], [50000, "$50k"], [100000, "$100k"], [500000, "$500k"], [1000000, "$1M"]];
const PAGE = 100;

function radarState(qs) {
  const tab = TABS.find((t) => t.id === qs.get("tab")) ? qs.get("tab") : "primary";
  const min = Number(qs.get("min") || 0);
  return { tab, q: qs.get("q") || "", clevel: qs.get("clevel") === "1", nofpi: qs.get("nofpi") === "1",
           min: MIN_OPTIONS.some(([v]) => v === min) ? min : 0 };
}
function radarHash(s) {
  const qs = new URLSearchParams();
  qs.set("tab", s.tab);
  if (s.q) qs.set("q", s.q);
  if (s.clevel) qs.set("clevel", "1");
  if (s.nofpi) qs.set("nofpi", "1");
  if (s.min) qs.set("min", String(s.min));
  return `#/radar?${qs}`;
}
function radarRequest(tab, s, limit, offset) {
  const params = { q: s.q.trim(), c_level_only: s.clevel, exclude_fpi: s.nofpi, limit, offset };
  if (tab.tier === "large_single_buy") return api("/api/radar/singles", { ...params, min_usd: Math.max(s.min, 100000) });
  return api("/api/radar/clusters", { ...params, tier: tab.tier, min_usd: s.min || undefined });
}

async function renderRadar(qs, token) {
  const s = radarState(qs);
  let rules = {};
  view.innerHTML = html`
    <div class="page-head">
      <span class="page-head__eyebrow">Market Radar · compras P de insiders en SEC Form 4</span>
      <h1>Compras discrecionales de insiders, filtradas y trazables</h1>
      <p class="muted small">Cada nivel es una regla publicada sobre compras limpias (L5 + acción ordinaria + lag ≤ 15 días + versión vigente).
        La hora es la <b>ACCEPTANCE-DATETIME</b> de EDGAR en hora de Nueva York: el instante en que el filing se hizo público.</p>
    </div>
    <div class="tabs" role="tablist" aria-label="Niveles de señal">
      ${TABS.map((t) => html`<button class="tab ${t.audit ? "tab--audit" : ""}" role="tab" id="tab-${t.id}" data-tab="${t.id}"
        aria-selected="${t.id === s.tab}" aria-controls="radar-panel" tabindex="${t.id === s.tab ? 0 : -1}">${t.label}<span class="count" data-count="${t.id}">·</span></button>`)}
    </div>
    <p class="rule-note" id="rule-note"></p>
    <form class="filters" id="filters" role="search" onsubmit="return false">
      <label class="search"><span class="visually-hidden">Buscar por ticker, empresa o CIK</span>
        <input type="search" name="q" value="${s.q}" placeholder="Ticker, empresa o CIK" autocomplete="off" maxlength="100"></label>
      <label class="toggle"><input type="checkbox" name="clevel" ${s.clevel ? new Raw("checked") : ""}> Solo C-level</label>
      <label class="toggle"><input type="checkbox" name="nofpi" ${s.nofpi ? new Raw("checked") : ""}> Ocultar FPIs</label>
      <span><span class="seg__label">Monto mínimo</span><span class="seg" role="group" aria-label="Monto mínimo">
        ${MIN_OPTIONS.map(([v, l]) => html`<button type="button" data-min="${v}" aria-pressed="${v === s.min}">${l}</button>`)}
      </span></span>
      <span class="result-meta" id="result-meta"></span>
    </form>
    <div id="radar-panel" role="tabpanel" aria-labelledby="tab-${s.tab}">${loading()}</div>`.s;

  const panel = document.getElementById("radar-panel");
  const form = document.getElementById("filters");
  const tabBar = view.querySelector(".tabs");
  const activeTab = tabBar.querySelector('[aria-selected="true"]');
  if (activeTab) tabBar.scrollLeft = activeTab.offsetLeft - tabBar.offsetLeft - 16; // narrow screens
  getFunnel().then((f) => { rules = f.rules.tiers; showRule(); }).catch(() => {});
  function showRule() {
    const tab = TABS.find((t) => t.id === s.tab);
    const extra = tab.tier === "flagged_identical_price"
      ? " Se muestran aparte para auditoría: el precio idéntico entre todos los compradores es típico de planes u ofertas, no de compras independientes." : "";
    document.getElementById("rule-note").innerHTML = rules[tab.tier]
      ? html`<b>Regla:</b> ${rules[tab.tier]}.${extra}`.s : "";
  }

  let offset = 0;
  let items = [];
  let reqId = 0;
  async function load(append = false) {
    const id = ++reqId;
    const tab = TABS.find((t) => t.id === s.tab);
    if (!append) { offset = 0; items = []; panel.innerHTML = loading().s; }
    try {
      const page = await radarRequest(tab, s, PAGE, offset);
      if (id !== reqId || stale(token)) return;
      items = items.concat(page.items);
      offset = items.length;
      panel.innerHTML = radarTable(items, tab, page.total).s;
      document.getElementById("result-meta").textContent = `${fmtInt(page.total)} resultado${page.total === 1 ? "" : "s"}`;
    } catch (e) {
      if (id !== reqId || stale(token)) return;
      panel.innerHTML = stateBlock(e).s;
    }
    loadCounts();
  }
  async function loadCounts() {
    const totals = await Promise.all(TABS.map((t) => radarRequest(t, s, 1, 0).then((p) => p.total).catch(() => null)));
    if (stale(token)) return;
    TABS.forEach((t, i) => {
      const el = view.querySelector(`[data-count="${t.id}"]`);
      if (el) el.textContent = totals[i] === null ? "–" : fmtInt(totals[i]);
    });
  }
  function commit() { history.replaceState(null, "", radarHash(s)); load(); }

  let debounce;
  form.q.addEventListener("input", () => { clearTimeout(debounce); debounce = setTimeout(() => { s.q = form.q.value; commit(); }, 250); });
  form.clevel.addEventListener("change", () => { s.clevel = form.clevel.checked; commit(); });
  form.nofpi.addEventListener("change", () => { s.nofpi = form.nofpi.checked; commit(); });
  form.querySelectorAll("[data-min]").forEach((b) => b.addEventListener("click", () => {
    s.min = Number(b.dataset.min);
    form.querySelectorAll("[data-min]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    commit();
  }));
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
      const next = tabs[(i + d + tabs.length) % tabs.length];
      next.focus(); selectTab(next);
    });
  });
  panel.addEventListener("click", (e) => {
    if (e.target.closest("#more")) { load(true); return; }
    if (e.target.closest("a, button, summary")) return;
    const tr = e.target.closest("tr[data-href]");
    if (tr) location.hash = tr.dataset.href;
  });
  panel.addEventListener("keydown", (e) => {
    const tr = e.target.closest?.("tr[data-href]");
    if (tr && e.key === "Enter" && e.target === tr) location.hash = tr.dataset.href;
  });
  await load();
}

function buyersList(c, max = 3) {
  const bs = c.buyers || [];
  return html`<ul class="buyers">${bs.slice(0, max).map((b) => {
    const names = b.owner_names || [];
    const ciks = b.owner_ciks || [];
    const linked = names.length === ciks.length;
    const role = (b.officer_titles || []).join(" · ") || (b.roles || []).join(", ");
    return html`<li>${names.map((n, i) => html`${i ? " + " : ""}${linked ? html`<a href="#/insider/${cik10(ciks[i])}">${n}</a>` : n}`)}
      <span class="role">${role ? `${role} · ` : ""}<span class="num">${fmtUsd(b.usd)}</span></span></li>`;
  })}${bs.length > max ? html`<li class="muted small">+${bs.length - max} más</li>` : ""}</ul>`;
}

function radarTable(items, tab, total) {
  if (!items.length) {
    return html`<div class="table-wrap"><div class="empty">Ningún ${(TIER_LABEL[tab.tier] || "").toLowerCase()} con estos filtros en la ventana sincronizada.</div></div>`;
  }
  const single = tab.tier === "large_single_buy";
  return html`<div class="table-wrap"><table>
    <thead><tr>
      <th scope="col">Emisor</th>
      <th scope="col">Publicación (ET)</th>
      <th scope="col" class="num">${single ? "Unidades" : "Unidades ≥ $10k"}</th>
      <th scope="col" class="num">Volumen declarado</th>
      <th scope="col">Compradores · cargos</th>
      <th scope="col" class="opt-md">Fechas de compra</th>
      <th scope="col" class="opt-sm">Filing</th>
    </tr></thead>
    <tbody>${items.map((c) => html`<tr class="row-link" data-href="#/company/${c.issuer_cik}" tabindex="0">
      <td><div class="issuer"><div class="issuer__top"><a class="ticker" href="#/company/${c.issuer_cik}">${c.ticker || "s/ticker"}</a>${issuerBadges(c)}</div>
        <span class="issuer__name">${c.edgar_name || c.issuer_name}</span></div></td>
      <td><div class="when">${windowPill(c.entry_window_label)}<time datetime="${c.trigger_acceptance_et}">${fmtEt(c.trigger_acceptance_et)}</time></div></td>
      <td class="num">${single ? fmtInt(c.n_units) : fmtInt(c.n_units_ge_10k)}<span class="sub">${fmtInt(c.n_units)} total · ${fmtInt(c.n_filings)} filing${c.n_filings === 1 ? "" : "s"}</span></td>
      <td class="num"><span class="usd" title="${fmtUsdFull(c.total_usd)}">${fmtUsd(c.total_usd)}</span>${!single && c.all_buyers_identical_price ? html`<span class="sub">precio idéntico</span>` : ""}</td>
      <td>${buyersList(c)}</td>
      <td class="opt-md num">${fmtDate(c.first_tx_date)}${c.tx_date_span_days ? html`<span class="sub">→ ${fmtDate(c.last_tx_date)}</span>` : ""}</td>
      <td class="opt-sm">${secLink(c.trigger_sec_url, "SEC")}</td>
    </tr>`)}</tbody></table></div>
    ${items.length < total ? html`<div class="more"><button class="btn" id="more" type="button">Cargar más (${fmtInt(total - items.length)} restantes)</button></div>` : ""}`;
}

// ------------------------------------------------------------------ view: Company dossier
async function renderCompany(cik, token) {
  view.innerHTML = loading(8).s;
  let d, titles;
  try { [d, titles] = await Promise.all([api(`/api/companies/${cik}`), reasonTitles()]); }
  catch (e) { if (!stale(token)) view.innerHTML = stateBlock(e).s; return; }
  if (stale(token)) return;
  const i = d.issuer;
  const name = i.edgar_name || i.issuer_name;
  document.title = `${i.ticker || name} — Insider Intelligence`;
  const tiers = [["primary_cluster", i.n_primary_cluster], ["watch_cluster_2", i.n_watch_cluster_2],
    ["large_single_buy", i.n_large_single_buy], ["flagged_identical_price", i.n_flagged_identical_price]];
  const sortedClusters = [...d.clusters].sort((a, b) => String(b.trigger_acceptance_utc).localeCompare(String(a.trigger_acceptance_utc)));
  view.innerHTML = html`
    <p class="small"><a href="#/radar">← Market Radar</a></p>
    <div class="page-head">
      <span class="page-head__eyebrow">Dossier del emisor</span>
      <div class="issuer__top"><h1>${name}</h1>${issuerBadges(i)}</div>
      <div class="meta-line">
        <span><span class="k">Ticker</span><b class="ticker">${uniq([i.ticker, ...(i.edgar_tickers || [])]).join(" · ") || "—"}</b></span>
        <span><span class="k">Bolsa</span>${uniq(i.edgar_exchanges).join(" · ") || "—"}</span>
        <span><span class="k">Industria (SIC)</span>${i.sic ? `${i.sic} — ${i.sic_description || ""}` : "—"}</span>
        <span><span class="k">CIK</span><span class="mono">${i.issuer_cik}</span></span>
        ${i.entity_type ? html`<span><span class="k">Tipo</span>${i.entity_type}</span>` : ""}
      </div>
      <div class="links">
        ${secLink(d.sec_links.edgar_company_form4, "Form 4 del emisor en EDGAR")}
        ${secLink(d.sec_links.submissions_json, "submissions JSON")}
        <span class="muted">Metadatos: ${i.submissions_source || "—"}</span>
      </div>
    </div>
    <dl class="kpis section" style="margin-top:18px">
      <div><dt>Compras P en ventana</dt><dd>${fmtInt(i.n_p_rows)}</dd></div>
      <div><dt>Limpias (L5)</dt><dd class="clean">${fmtInt(i.n_clean_rows)}</dd></div>
      <div><dt>Ruido filtrado</dt><dd class="noise">${fmtInt(i.n_excluded_rows)}</dd></div>
      <div><dt>USD limpio declarado</dt><dd title="${fmtUsdFull(i.clean_usd)}">${fmtUsd(i.clean_usd)}</dd></div>
      <div><dt>Último filing</dt><dd style="font-size:0.95rem">${fmtEt(i.last_acceptance_et, false)}</dd></div>
    </dl>

    <section class="section" aria-labelledby="h-clusters">
      <div class="section__head"><h2 id="h-clusters">Clusters y compras detectadas</h2>
        <span class="badges">${tiers.filter(([, n]) => n).map(([t, n]) => html`${tierPill(t)}<span class="small muted" style="margin:0 8px 0 4px">${n}</span>`)}</span></div>
      ${sortedClusters.length ? sortedClusters.map(clusterBlock) : html`<p class="muted small">Ninguna ventana de 7 días de este emisor alcanza un nivel publicado.</p>`}
    </section>

    <section class="section" aria-labelledby="h-tx">
      <div class="section__head"><h2 id="h-tx">Transacciones P del emisor</h2></div>
      <div class="tabs" role="tablist" aria-label="Compras limpias o filtradas">
        <button class="tab" role="tab" data-ttab="clean" aria-selected="true">Compras Limpias (L5)<span class="count">${fmtInt(d.clean_purchases.length)}</span></button>
        <button class="tab" role="tab" data-ttab="noise" aria-selected="false">Ruido Filtrado<span class="count">${fmtInt(d.excluded_purchases.length)}</span></button>
      </div>
      <div id="tx-panel" role="tabpanel" style="margin-top:12px"></div>
    </section>`.s;
  const panel = document.getElementById("tx-panel");
  const show = (which) => {
    view.querySelectorAll("[data-ttab]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.ttab === which)));
    panel.innerHTML = (which === "clean" ? cleanTable(d.clean_purchases) : noiseTable(d.excluded_purchases, titles)).s;
  };
  view.querySelectorAll("[data-ttab]").forEach((b) => b.addEventListener("click", () => show(b.dataset.ttab)));
  show("clean");
}

function clusterBlock(c) {
  return html`<article class="cluster">
    <div class="cluster__head">
      ${tierPill(c.tier)}
      <span><span class="k">Compras</span> <span class="num">${fmtDate(c.first_tx_date)}${c.tx_date_span_days ? ` → ${fmtDate(c.last_tx_date)}` : ""}</span></span>
      <span>${windowPill(c.entry_window_label)} <time class="num">${fmtEt(c.trigger_acceptance_et)}</time></span>
      <span><span class="k">Unidades ≥ $10k</span> <b class="num">${fmtInt(c.n_units_ge_10k)}</b><span class="muted"> / ${fmtInt(c.n_units)}</span></span>
      <span><span class="k">Total</span> <b class="num" title="${fmtUsdFull(c.total_usd)}">${fmtUsd(c.total_usd)}</b></span>
      ${c.all_buyers_identical_price && c.n_units > 1 ? html`<span class="badge badge--regime">precio idéntico</span>` : ""}
      <span style="margin-left:auto">${secLink(c.trigger_sec_url, "filing disparador")}</span>
    </div>
    <div class="table-wrap"><table>
      <thead><tr><th>Unidad económica</th><th>Cargo / rol</th><th class="num">USD</th><th class="num opt-sm">Filas</th>
        <th class="num opt-sm">Precios declarados</th><th class="opt-md">Fechas</th><th>Filings</th></tr></thead>
      <tbody>${(c.buyers || []).map((b) => {
        const names = b.owner_names || [], ciks = b.owner_ciks || [];
        const linked = names.length === ciks.length;
        return html`<tr>
          <td>${names.map((n, k) => html`${k ? html`<br>` : ""}${linked ? html`<a href="#/insider/${cik10(ciks[k])}">${n}</a>` : n}`)}
            ${b.is_joint_filing ? html` <span class="badge badge--muted" title="Varios reportantes en un mismo Form 4: cuentan como una unidad">joint</span>` : ""}
            ${b.has_shared_vehicle_duplicate ? html` <span class="badge badge--muted" title="El mismo vehículo indirecto reportado por otro insider: se cuenta una vez">vehículo compartido</span>` : ""}</td>
          <td>${(b.officer_titles || []).join(" · ") || (b.roles || []).join(", ") || "—"}${b.has_c_level ? html` <span class="badge badge--clevel">C-Level</span>` : ""}</td>
          <td class="num">${fmtUsdFull(b.usd)}</td>
          <td class="num opt-sm">${fmtInt(b.n_rows)}</td>
          <td class="num opt-sm">${(b.prices || []).map(fmtPrice).join(" · ")}</td>
          <td class="opt-md num">${fmtDate(b.first_tx_date)}${b.last_tx_date !== b.first_tx_date ? ` → ${fmtDate(b.last_tx_date)}` : ""}</td>
          <td>${(b.accessions || []).map((a, k) => html`${k ? html`<br>` : ""}${secLink(secIndex(c, a), a, "mono")}`)}</td>
        </tr>`;
      })}</tbody></table></div>
    <div class="cluster__rule">Regla: ${c.tier_rule}</div>
  </article>`;
}
function secIndex(c, acc) { // full-submission .txt -> human-readable filing index page
  const i = (c.accessions || []).indexOf(acc);
  const u = i >= 0 && c.sec_urls ? c.sec_urls[i] : null;
  return u ? u.replace(/\.txt$/, "-index.htm") : null;
}

function cleanTable(rows) {
  if (!rows.length) return html`<div class="table-wrap"><div class="empty">Sin compras limpias en la ventana.</div></div>`;
  return html`<div class="table-wrap"><table>
    <thead><tr><th>Fecha compra</th><th>Aceptación (ET)</th><th class="num opt-sm">Lag</th><th>Ejecutivo</th><th class="opt-sm">Cargo</th>
      <th class="num">Acciones</th><th class="num">Precio</th><th class="num">Monto USD</th><th class="opt-md">D/I</th><th>Footnote</th><th>Form 4</th></tr></thead>
    <tbody>${rows.map((x) => html`<tr>
      <td class="num">${fmtDate(x.transaction_date)}${x.cluster_tier ? html`<span class="sub">${TIER_LABEL[x.cluster_tier]}</span>` : ""}</td>
      <td class="num">${fmtEt(x.acceptance_datetime_et)}</td>
      <td class="num opt-sm">${x.effective_lag_days ?? "—"} d</td>
      <td>${ownerLinks(x.owners)}</td>
      <td class="opt-sm">${ownerRoles(x.owners)}</td>
      <td class="num">${fmtShares(x.shares)}</td>
      <td class="num">${fmtPrice(x.price_per_share)}</td>
      <td class="num usd">${fmtUsdFull(x.value_usd)}</td>
      <td class="opt-md" title="${x.nature_of_ownership || ""}">${x.direct_or_indirect === "I" ? "Indirecta" : x.direct_or_indirect === "D" ? "Directa" : x.direct_or_indirect || "—"}</td>
      <td>${footnoteCell(x.footnote_excerpt)}</td>
      <td>${secLink(x.sec_index_url || x.sec_url, "SEC.gov")}</td>
    </tr>`)}</tbody></table></div>`;
}

function noiseTable(rows, titles) {
  if (!rows.length) return html`<div class="table-wrap"><div class="empty">Ninguna compra P descartada en la ventana.</div></div>`;
  return html`<div class="table-wrap"><table>
    <thead><tr><th>Fecha compra</th><th>Aceptación (ET)</th><th>Ejecutivo</th><th class="num">Acciones</th><th class="num">Precio</th>
      <th class="num">Monto USD</th><th>Motivos de exclusión</th><th>Form 4</th></tr></thead>
    <tbody>${rows.map((x) => html`<tr>
      <td class="num">${fmtDate(x.transaction_date)}</td>
      <td class="num">${fmtEt(x.acceptance_datetime_et)}</td>
      <td>${ownerLinks(x.owners)}<span class="sub">${(x.owners || []).map((o) => o.officer_title || (o.roles || []).join(", ")).filter(Boolean).join(" · ")}</span></td>
      <td class="num">${fmtShares(x.shares)}</td>
      <td class="num">${fmtPrice(x.price_per_share)}</td>
      <td class="num">${fmtUsdFull(x.value_usd)}</td>
      <td>${reasonBadges(x.exclusion_reasons, titles)}${evidenceCell(x.exclusion_evidence)}</td>
      <td>${secLink(x.sec_index_url || x.sec_url, "SEC.gov")}</td>
    </tr>`)}</tbody></table></div>`;
}

// ------------------------------------------------------------------ view: Insider profile
async function renderInsider(cik, token) {
  view.innerHTML = loading(8).s;
  let d, titles;
  try { [d, titles] = await Promise.all([api(`/api/insiders/${cik}`), reasonTitles()]); }
  catch (e) { if (!stale(token)) view.innerHTML = stateBlock(e).s; return; }
  if (stale(token)) return;
  const p = d.insider;
  document.title = `${p.owner_name} — Insider Intelligence`;
  const all = [...d.clean_purchases.map((x) => ({ ...x, _clean: true })), ...d.excluded_purchases.map((x) => ({ ...x, _clean: false }))]
    .sort((a, b) => String(b.acceptance_datetime_utc).localeCompare(String(a.acceptance_datetime_utc)));
  view.innerHTML = html`
    <p class="small"><a href="#/radar">← Market Radar</a></p>
    <div class="page-head">
      <span class="page-head__eyebrow">Perfil del insider (reporting owner)</span>
      <div class="issuer__top"><h1>${p.owner_name}</h1>${p.is_c_level ? html`<span class="badge badge--clevel">C-Level</span>` : ""}</div>
      <div class="meta-line">
        <span><span class="k">CIK</span><span class="mono">${p.owner_cik}</span></span>
        <span><span class="k">Roles</span>${(p.roles || []).join(", ") || "—"}</span>
        <span><span class="k">Cargos declarados</span>${(p.officer_titles || []).join(" · ") || "—"}</span>
      </div>
      <div class="links">${secLink(d.sec_links.edgar_owner_filings, "Filings del reportante en EDGAR")}</div>
    </div>
    <dl class="kpis" style="margin-top:18px">
      <div><dt>Compras P en ventana</dt><dd>${fmtInt(p.n_p_rows)}</dd></div>
      <div><dt>Limpias (L5)</dt><dd class="clean">${fmtInt(p.n_clean_rows)}</dd></div>
      <div><dt>Filtradas</dt><dd class="noise">${fmtInt(p.n_excluded_rows)}</dd></div>
      <div><dt>USD limpio declarado</dt><dd title="${fmtUsdFull(p.clean_usd)}">${fmtUsd(p.clean_usd)}</dd></div>
    </dl>
    <section class="section" aria-labelledby="h-cos">
      <div class="section__head"><h2 id="h-cos">Empresas donde operó</h2></div>
      <div class="links">${(p.issuer_ciks || []).map((c, k) => html`<a href="#/company/${c}"><b class="ticker">${p.tickers?.[k] || "s/ticker"}</b> ${p.issuer_names?.[k] || c}</a>`)}</div>
      ${p.exclusion_reason_counts?.length ? html`<p class="small muted" style="margin-top:10px">Motivos de exclusión: ${p.exclusion_reason_counts.join(" · ")}</p>` : ""}
    </section>
    <section class="section" aria-labelledby="h-itx">
      <div class="section__head"><h2 id="h-itx">Todas sus transacciones P</h2></div>
      <div class="table-wrap"><table>
        <thead><tr><th>Estado</th><th>Empresa</th><th>Fecha compra</th><th>Aceptación (ET)</th><th class="num">Acciones</th>
          <th class="num">Precio</th><th class="num">Monto USD</th><th class="opt-md">D/I</th><th>Detalle</th><th>Form 4</th></tr></thead>
        <tbody>${all.map((x) => html`<tr>
          <td>${x._clean ? html`<span class="badge badge--clean">limpia</span>${x.cluster_tier ? html`<span class="sub">${TIER_LABEL[x.cluster_tier]}</span>` : ""}`
            : reasonBadges(x.exclusion_reasons, titles)}</td>
          <td><a href="#/company/${x.issuer_cik}"><b class="ticker">${x.ticker || "s/ticker"}</b></a><span class="sub">${x.issuer_name}</span></td>
          <td class="num">${fmtDate(x.transaction_date)}</td>
          <td class="num">${fmtEt(x.acceptance_datetime_et)}</td>
          <td class="num">${fmtShares(x.shares)}</td>
          <td class="num">${fmtPrice(x.price_per_share)}</td>
          <td class="num">${fmtUsdFull(x.value_usd)}</td>
          <td class="opt-md">${x.direct_or_indirect === "I" ? "Indirecta" : x.direct_or_indirect === "D" ? "Directa" : "—"}</td>
          <td>${x._clean ? footnoteCell(x.footnote_excerpt) : evidenceCell(x.exclusion_evidence)}</td>
          <td>${secLink(x.sec_index_url || x.sec_url, "SEC.gov")}</td>
        </tr>`)}</tbody></table></div>
    </section>`.s;
}

// ------------------------------------------------------------------ view: Funnel & methodology
function bars(rows, max, cls = "") {
  return html`<div class="bars">${rows.map((r) => html`<div class="bar">
    <div class="bar__label">${r.label}${r.note ? html`<small>${r.note}</small>` : ""}</div>
    <div class="bar__track" role="img" aria-label="${r.label}: ${fmtInt(r.value)}"><div class="bar__fill ${r.cls || cls}" style="width:${max ? Math.max(0.3, (100 * r.value) / max).toFixed(2) : 0}%"></div></div>
    <div class="bar__value">${fmtInt(r.value)}${r.unit ? html`<small>${r.unit}</small>` : ""}</div></div>`)}</div>`;
}

async function renderFunnel(_m, token) {
  view.innerHTML = loading(10).s;
  let f;
  try { f = await getFunnel(); } catch (e) { if (!stale(token)) view.innerHTML = stateBlock(e).s; return; }
  if (stale(token)) return;
  document.title = "Embudo y metodología — Insider Intelligence";
  const sec = f.sections;
  const by = (name, step) => (sec[name] || []).find((r) => r.step === step) || {};
  const hl = f.headline;
  const nClusters = ["primary_cluster", "watch_cluster_2", "flagged_identical_price"].reduce((a, t) => a + (hl.clusters[t] || 0), 0);
  const main = [
    { label: "Form 4 / 4/A inspeccionados", value: hl.form4_inspected, unit: "filings" },
    { label: "Con compras P no-derivadas", value: hl.form4_with_p, unit: "filings" },
    { label: "Filas P crudas (L0)", value: hl.p_rows_raw, unit: "filas" },
    { label: "Compras limpias", note: "L5 + ordinaria + lag ≤ 15 d + vigente", value: hl.p_rows_clean, unit: "filas", cls: "bar__fill--clean" },
    { label: "Clusters (≥ 2 unidades ≥ $10k)", note: `${fmtInt(hl.clusters.primary_cluster)} primarios · ${fmtInt(hl.clusters.watch_cluster_2)} en observación · ${fmtInt(hl.clusters.flagged_identical_price)} precio idéntico`, value: nClusters, unit: "episodios", cls: "bar__fill--accent" },
  ];
  const steps = (sec.p_rows || []).map((r) => ({ label: r.label, value: r.n_rows, unit: `${fmtInt(r.n_issuers)} emisores`, cls: r.step === "current" ? "bar__fill--clean" : "" }));
  const reasons = (sec.exclusion_reason || []).filter((r) => r.n_rows > 0).sort((a, b) => b.n_rows - a.n_rows)
    .map((r) => ({ label: REASON_LABEL[r.step] || r.step, note: r.label, value: r.n_rows, unit: `${fmtInt(r.n_filings)} filings`, cls: "bar__fill--noise" }));
  const filings = (sec.filings || []).map((r) => ({ label: r.label, value: r.n_filings || 0 }));
  const tiers = (sec.clusters || []).map((r) => ({ label: TIER_LABEL[r.step] || r.label, value: r.n_rows, note: TIER_LABEL[r.step] ? r.label : "" }));

  view.innerHTML = html`
    <div class="page-head">
      <span class="page-head__eyebrow">Embudo de transparencia · ventana ${f.window.start} → ${f.window.end} (${f.window.days} días)</span>
      <h1>De ${fmtInt(hl.form4_inspected)} Form 4 a ${fmtInt(hl.p_rows_clean)} compras limpias</h1>
      <p class="muted small">${fmtPct(hl.noise_filtered_pct)} de las compras P declaradas no pasan las reglas publicadas. Cada descarte conserva sus motivos y la evidencia literal del Form 4.</p>
    </div>
    <section class="section" aria-labelledby="h-main"><div class="section__head"><h2 id="h-main">Embudo del sync actual</h2></div>
      ${bars(main, Math.max(...main.map((r) => r.value || 0)))}
      <p class="small muted" style="margin-top:8px">Las barras comparan magnitudes de unidades distintas (filings, filas, episodios) sobre la misma escala lineal.</p></section>
    <div class="grid-2 section">
      <section aria-labelledby="h-steps"><div class="section__head"><h2 id="h-steps">Filas P por nivel (acumulativo)</h2></div>
        ${bars(steps, steps[0]?.value || 0)}</section>
      <section aria-labelledby="h-reasons"><div class="section__head"><h2 id="h-reasons">Ruido filtrado por motivo</h2>
        <span class="small muted">una fila puede tener varios motivos</span></div>
        ${reasons.length ? bars(reasons, reasons[0].value) : html`<p class="muted small">Sin descartes.</p>`}</section>
    </div>
    <div class="grid-2 section">
      <section aria-labelledby="h-tiers"><div class="section__head"><h2 id="h-tiers">Niveles publicados</h2></div>
        ${bars(tiers, Math.max(...tiers.map((r) => r.value || 0), 1), "bar__fill--accent")}</section>
      <section aria-labelledby="h-files"><div class="section__head"><h2 id="h-files">Descubrimiento y descarga</h2></div>
        ${bars(filings, Math.max(...filings.map((r) => r.value), 1))}</section>
    </div>
    <section class="section" aria-labelledby="h-method">
      <div class="section__head"><h2 id="h-method">Nota metodológica</h2></div>
      <div class="prose note">
        <p><strong>Qué hace esta herramienta.</strong> Lee los Form 4 / 4/A publicados en EDGAR (índices diarios + feed intradía),
          los parsea con el parser congelado del estudio y descarta el ruido estructural de las compras código P: planes 10b5-1
          (footnote o casilla), planes automáticos (DRIP, ESPP, 16a-3(g)), colocaciones y ofertas públicas, fondos/BDC,
          reportantes que sólo son 10% owners, acciones fraccionarias, filings tardíos y versiones reemplazadas por un 4/A.
          Después agrupa compras de distintos insiders del mismo emisor en ventanas de 7 días y las clasifica con reglas fijas.</p>
        <p><strong>El reloj.</strong> La hora mostrada es la <em>ACCEPTANCE-DATETIME</em> del filing en hora de Nueva York:
          el instante en que la información se hizo pública. Un filing aceptado antes de las 09:00 ET de un día hábil
          (<em>Pre-market</em>) llega antes de la apertura de esa misma sesión.</p>
        <p><strong>Qué encontró el estudio 2016–2022</strong> (in-sample, protocolo pre-registrado, sin precios posteriores a 2022):
          en los clusters primarios, el componente más robusto fue el <em>salto de apertura</em> posterior a la publicación
          (del cierre previo a la apertura de la sesión de entrada). Ese tramo ocurre antes de que se pueda operar sobre el filing,
          así que no es capturable. Ninguno de los 4 alfas primarios a 20 y 60 sesiones fue distinto de cero tras corregir por
          multiplicidad (Holm, FWER 5 %), y el período 2023–2026 sigue cerrado como holdout fuera de muestra.</p>
        <p><strong>Qué no hace.</strong> No promete alfa a 20–60 días, no emite recomendaciones de inversión, no calcula scores
          y no usa precios de mercado: los montos son los declarados en cada Form 4, y cada fila enlaza a su filing oficial en SEC.gov.</p>
        ${f.not_applied?.length ? html`<p class="small muted">No aplicado en esta capa: ${f.not_applied.join(" · ")}</p>` : ""}
      </div>
    </section>
    <section class="section" aria-labelledby="h-rules">
      <div class="section__head"><h2 id="h-rules">Reglas de los niveles</h2></div>
      <ul class="rules-list">${Object.entries(f.rules.tiers).map(([t, rule]) => html`<li>${tierPill(t)}<span class="muted">${rule}</span></li>`)}</ul>
    </section>`.s;
}

// ------------------------------------------------------------------ boot
document.getElementById("theme-toggle").addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("ii-theme", next); } catch (_) { /* ignore */ }
});
window.addEventListener("hashchange", () => {
  document.title = "Insider Intelligence — Radar de compras de insiders (SEC Form 4)";
  route().then(() => { if (!location.hash.startsWith("#/radar")) window.scrollTo(0, 0); });
});
refreshStatus();
setInterval(refreshStatus, 5 * 60 * 1000);
route();
