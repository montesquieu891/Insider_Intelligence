// Pure chart math for the Superinvestors manager page and the dossier price chart. No DOM, no
// network: importable by the browser (web/app.js) and by Node (tests/test_web_charts.py).
//
// Inputs are the holdings of GET /api/superinvestors/{cik} (== dist/data/managers/{cik}.json),
// unchanged: value_usd (USD, integer as declared x value_scale), weight_pct (rounded to 4
// decimals), action (NEW / ADD / HOLD / REDUCE / SOLD_OUT, null without a previous 13F).

export const TOP_N = 8;
export const ROTATION_ACTIONS = ["NEW", "ADD", "HOLD", "REDUCE"];

/** Active positions, largest first: not SOLD_OUT and value_usd > 0. weight_pct is rounded to 4
 * decimals, so a few tiny positions (e.g. US$ 6.748 of a US$ 63.700 M book) read 0,0000 % but
 * are still held: they count (in "Resto") so the donut adds up to the declared 13F value. */
export function activeHoldings(holdings) {
  return (holdings || [])
    .filter((h) => h && h.action !== "SOLD_OUT" && Number(h.value_usd) > 0)
    .sort((a, b) => Number(b.value_usd) - Number(a.value_usd)
      || String(a.ticker || a.cusip || "").localeCompare(String(b.ticker || b.cusip || "")));
}

/** Largest-remainder rounding: each value to `decimals`, and the rounded values add up exactly to
 * the rounded total (the legend never shows 99,9 % or 100,1 %). */
export function roundToTotal(values, decimals = 1) {
  const k = 10 ** decimals;
  const scaled = values.map((v) => v * k);
  const target = Math.round(scaled.reduce((a, v) => a + v, 0));
  const floors = scaled.map(Math.floor);
  let rest = target - floors.reduce((a, v) => a + v, 0);
  const order = scaled.map((v, i) => [v - floors[i], i]).sort((a, b) => b[0] - a[0] || a[1] - b[1]);
  for (const [, i] of order) { if (rest <= 0) break; floors[i] += 1; rest -= 1; }
  return floors.map((v) => v / k);
}

/** Donut data: top N active positions + one "Resto" segment (only when more than N exist).
 * pct = value / total x 100 on exact USD values; Resto = total minus the top N, so the segments
 * add up to 100 % by construction. top10Pct = share of the 10 largest positions. */
export function composition(holdings, topN = TOP_N) {
  const act = activeHoldings(holdings);
  const total = act.reduce((a, h) => a + Number(h.value_usd), 0);
  const pct = (v) => (total > 0 ? (100 * v) / total : 0);
  const top = act.slice(0, topN).map((h, i) => ({
    key: String(h.cusip || h.ticker || i), slot: i + 1, ticker: h.ticker || null, cusip: h.cusip || null,
    name: h.name || "", label: h.ticker || h.cusip || h.name || "—", value: Number(h.value_usd),
    pct: pct(Number(h.value_usd)), action: h.action ?? null, rest: false,
  }));
  const restItems = act.slice(topN);
  const restValue = total - top.reduce((a, s) => a + s.value, 0);
  const rest = restItems.length ? {
    key: "__rest__", slot: 0, ticker: null, cusip: null, name: "", label: "Resto",
    value: restValue, pct: pct(restValue), n: restItems.length, rest: true,
  } : null;
  const segments = rest ? [...top, rest] : top;
  const shown = roundToTotal(segments.map((s) => s.pct), 1);
  segments.forEach((s, i) => { s.pctShown = shown[i]; });
  const top10Pct = pct(act.slice(0, 10).reduce((a, h) => a + Number(h.value_usd), 0));
  return { total, n: act.length, top, rest, segments, top10Pct };
}

/** Current book split by quarter action (share of current value) + SOLD_OUT count apart.
 * Positions without a previous 13F (action null) go to `unknown`. */
export function rotation(holdings) {
  const act = activeHoldings(holdings);
  const total = act.reduce((a, h) => a + Number(h.value_usd), 0);
  const parts = ROTATION_ACTIONS.map((action) => {
    const rows = act.filter((h) => h.action === action);
    const value = rows.reduce((a, h) => a + Number(h.value_usd), 0);
    return { action, n: rows.length, value, pct: total > 0 ? (100 * value) / total : 0 };
  });
  const unk = act.filter((h) => !ROTATION_ACTIONS.includes(h.action));
  const unknownValue = unk.reduce((a, h) => a + Number(h.value_usd), 0);
  const sold = (holdings || []).filter((h) => h && h.action === "SOLD_OUT");
  return {
    total, parts,
    unknown: { n: unk.length, value: unknownValue, pct: total > 0 ? (100 * unknownValue) / total : 0 },
    soldOut: { n: sold.length, prevPct: sold.reduce((a, h) => a + (Number(h.prev_weight_pct) || 0), 0) },
  };
}

// ---- SVG geometry (angles in degrees, 0 = 12 o'clock, clockwise)
const rad = (deg) => ((deg - 90) * Math.PI) / 180;
const pt = (cx, cy, r, deg) => [cx + r * Math.cos(rad(deg)), cy + r * Math.sin(rad(deg))];
const f = (n) => Number(n.toFixed(3));

/** Annular sector path between two angles (end - start < 360). */
export function arcPath(cx, cy, r, r0, start, end) {
  const large = end - start > 180 ? 1 : 0;
  const [x1, y1] = pt(cx, cy, r, start), [x2, y2] = pt(cx, cy, r, end);
  const [x3, y3] = pt(cx, cy, r0, end), [x4, y4] = pt(cx, cy, r0, start);
  return `M${f(x1)} ${f(y1)}A${r} ${r} 0 ${large} 1 ${f(x2)} ${f(y2)}`
    + `L${f(x3)} ${f(y3)}A${r0} ${r0} 0 ${large} 0 ${f(x4)} ${f(y4)}Z`;
}

/** One arc per percentage (summing to 100), with a surface gap of `gapDeg` between neighbours.
 * A segment narrower than twice the gap keeps a hairline instead of vanishing; a single segment
 * is a full ring (two half arcs: an SVG arc cannot start and end on the same point). */
export function donutArcs(pcts, { cx = 100, cy = 100, r = 96, r0 = 64, gapDeg = 1.2 } = {}) {
  const total = pcts.reduce((a, v) => a + v, 0) || 1;
  const out = [];
  let acc = 0;
  for (const p of pcts) {
    const start = (360 * acc) / total, span = (360 * p) / total;
    acc += p;
    const end = start + span;
    if (pcts.length === 1 || span >= 359.999) {
      out.push({ start: 0, end: 360, mid: 180,
        d: `${arcPath(cx, cy, r, r0, 0, 180)}${arcPath(cx, cy, r, r0, 180, 360)}` });
      continue;
    }
    const g = Math.min(gapDeg / 2, Math.max(0, span / 2 - 0.15));
    out.push({ start, end, mid: start + span / 2, d: arcPath(cx, cy, r, r0, start + g, end - g) });
  }
  return out;
}

// ---- formatting (es-AR: decimal comma)
/** "$267,3B" / "$950,2M" / "$12,4K": one decimal, decimal comma, for the donut centre. */
export function compactUsd(n) {
  if (n === null || n === undefined || Number.isNaN(Number(n))) return "—";
  const v = Number(n), a = Math.abs(v), s = v < 0 ? "−" : "";
  const [d, u] = a >= 1e12 ? [1e12, "T"] : a >= 1e9 ? [1e9, "B"] : a >= 1e6 ? [1e6, "M"] : a >= 1e3 ? [1e3, "K"] : [1, ""];
  return `${s}$${(a / d).toFixed(u ? 1 : 0).replace(".", ",")}${u}`;
}

// ---- TradingView symbol (validated here; the embed itself lives in web/tradingview.js)
export const TICKER_RE = /^[A-Z0-9.-]{1,10}$/;

/** Strict ticker check before anything reaches the widget: 1-10 of A-Z 0-9 . - with at least one
 * letter or digit. Anything else (markup, quotes, spaces, lowercase script, empty) is rejected. */
export function validTicker(t) {
  if (typeof t !== "string") return null;
  const s = t.trim();
  return TICKER_RE.test(s) && /[A-Z0-9]/.test(s) ? s : null;
}

// EDGAR exchange name -> TradingView prefix. Only Nasdaq is unambiguous: EDGAR's "NYSE" also covers
// NYSE American and NYSE Arca (e.g. EONR trades as AMEX:EONR), so those symbols go bare and
// TradingView resolves the venue itself.
const TV_EXCHANGE = { NASDAQ: "NASDAQ" };

/** TradingView symbol for one EDGAR ticker and its own exchange (edgar_tickers[i] /
 * edgar_exchanges[i]). EDGAR writes share classes with "-" (BRK-B), TradingView with "."
 * (BRK.B). The prefix comes only from the fixed map above, never from the data as such. */
export function tvSymbol(ticker, exchange = "") {
  const t = validTicker(ticker);
  if (!t) return null;
  const sym = t.replace(/-/g, ".");
  const ex = TV_EXCHANGE[String(exchange || "").trim().toUpperCase()];
  return ex ? `${ex}:${sym}` : sym;
}

/** First valid symbol of an issuer: its primary ticker first, then the other EDGAR tickers, each
 * paired with the exchange EDGAR lists at the same position. null = no chart block. */
export function issuerSymbol(issuer) {
  const tickers = issuer?.edgar_tickers || [], exchanges = issuer?.edgar_exchanges || [];
  const exOf = (t) => exchanges[tickers.indexOf(t)] || "";
  const order = [issuer?.ticker, ...tickers].filter((t, k, a) => t && a.indexOf(t) === k);
  for (const t of order) {
    const sym = tvSymbol(t, exOf(t));
    if (sym) return sym;
  }
  return null;
}
