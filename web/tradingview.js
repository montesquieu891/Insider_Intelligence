// Official TradingView "Advanced Chart" embed for the issuer dossier (#/company/{cik}).
//
// The only module of the SPA that talks to a third party, and only after the visitor presses
// "Ver gráfico de precio": the browser then loads the official script from s3.tradingview.com,
// which renders an iframe from www.tradingview-widget.com. Nothing of it enters the audited EDGAR
// data, the API or dist/data/. The symbol is validated first (web/charts.js: validTicker /
// tvSymbol) and passed as JSON config, never as markup. tests/test_web_charts.py pins the host
// allowlist of this file.

export const TV_SCRIPT = "https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js";
export const TV_SITE = "https://www.tradingview.com";

/** "NYSE:BRK.B" -> https://www.tradingview.com/symbols/NYSE-BRK.B/ (symbol already validated). */
export const tvChartUrl = (symbol) => `${TV_SITE}/symbols/${encodeURIComponent(symbol.replace(":", "-"))}/`;

/** Widget configuration: daily candles over 12 months, range buttons, volume, New York time, no
 * side toolbar / symbol search / calendar; colours follow the app theme. */
export function tvConfig(symbol, theme, colors = {}) {
  return {
    autosize: true, symbol, interval: "D", range: "12M", timezone: "America/New_York",
    theme: theme === "light" ? "light" : "dark", style: "1", locale: "es",
    withdateranges: true, hide_side_toolbar: true, hide_top_toolbar: false, hide_volume: false,
    allow_symbol_change: false, save_image: false, calendar: false, details: false, hotlist: false,
    backgroundColor: colors.background || (theme === "light" ? "#faf9f6" : "#121416"),
    gridColor: colors.grid || (theme === "light" ? "rgba(22, 22, 20, 0.06)" : "rgba(255, 255, 255, 0.06)"),
    support_host: TV_SITE,
  };
}

/** Mounts the widget in `host` (emptied first). Returns an unmount function that removes the
 * script and the iframe it created. */
export function mountTradingView(host, symbol, theme, colors) {
  host.replaceChildren();
  const box = document.createElement("div");
  box.className = "tradingview-widget-container";
  const slot = document.createElement("div");
  slot.className = "tradingview-widget-container__widget";
  const script = document.createElement("script");
  script.type = "text/javascript";
  script.src = TV_SCRIPT;
  script.async = true;
  script.textContent = JSON.stringify(tvConfig(symbol, theme, colors));
  box.append(slot, script);
  host.append(box);
  return () => host.replaceChildren();
}
