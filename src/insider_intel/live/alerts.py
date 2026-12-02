"""T7 — opt-in, transparent alerts for new primary clusters (Telegram / generic webhook).

Usage:
    python -m insider_intel.live.alerts --serving-dir data/live/serving \
        --state-file data/live/state/sent_alerts.json [--dry-run] [--max-age-hours 36] \
        [--exclude-fpi]

What is alerted (and nothing else):
- only ``tier == "primary_cluster"`` rows of ``clusters.parquet`` (a published, deterministic
  rule: no score, no market price, no performance claim);
- only if the filing that crossed the threshold (``trigger_acceptance_utc``) is at most
  ``--max-age-hours`` old: even with an empty/lost state file an old cluster is never re-sent;
- only once per channel: ``sent_alerts.json`` remembers each cluster by ``cluster_id`` **and** by
  ``issuer_cik:trigger_accession`` (the latter survives a re-segmented episode). A cluster is
  marked as sent for a channel only after that channel answered HTTP 2xx.

Channels (environment variables, all optional; nothing is hard-coded):
- ``TELEGRAM_BOT_TOKEN`` + ``TELEGRAM_CHAT_ID`` -> Telegram Bot API ``sendMessage`` (HTML);
- ``ALERT_WEBHOOK_URL`` (https) -> JSON ``{"text", "content", "alert"}`` (Slack uses ``text``,
  Discord ``content``, Make/Zapier the structured ``alert``);
- ``PUBLIC_APP_URL`` (optional) -> adds a link to the public dossier.
Without any channel (and without ``--dry-run``) it logs ``No alert channels configured; skipping
delivery`` and exits 0. Exit 1 only if a configured channel failed to deliver.
"""

from __future__ import annotations

import argparse
import html
import json
import logging
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import polars as pl

from insider_intel.live import LIVE_ROOT
from insider_intel.live.sync import SERVING_DIRNAME

log = logging.getLogger(__name__)

TIER = "primary_cluster"
DEFAULT_MAX_AGE_HOURS = 36.0
DEFAULT_STATE_FILE = LIVE_ROOT / "state" / "sent_alerts.json"
STATE_VERSION = 1
PRUNE_AFTER_DAYS = 30
MAX_BUYERS = 6
MAX_FILINGS = 8
HTTP_TIMEOUT = httpx.Timeout(15.0)
TELEGRAM_API = "https://api.telegram.org"
SEC_PREFIXES = ("https://www.sec.gov/", "https://data.sec.gov/")
PREMARKET_LABEL = "Pre-market < 09:00 ET"
WINDOW_HEADLINE = {
    PREMARKET_LABEL: "PRE-MARKET (< 09:00 ET)",
    "Intraday": "INTRADÍA (09:00-16:00 ET)",
    "Post-close": "POST-CIERRE (>= 16:00 ET o día no hábil)",
}
DISCLAIMER = ("Montos y cargos declarados en SEC Form 4 (EDGAR). Nivel por regla publicada: sin "
              "scores ni precios de mercado. No es una recomendación de inversión ni una "
              "promesa de rendimiento.")


class AlertConfigError(ValueError):
    """An environment variable is present but unusable (e.g. a non-https webhook)."""


# ----------------------------------------------------------------------------
# Selection
# ----------------------------------------------------------------------------


def trigger_key(c: Mapping[str, Any]) -> str:
    return f"{c['issuer_cik']}:{c['trigger_accession']}"


def _utc(v: Any) -> datetime:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=UTC)
    return datetime.fromisoformat(str(v))


def candidates(serving_dir: Path, *, now: datetime, max_age_hours: float,
               exclude_fpi: bool = False) -> list[dict[str, Any]]:
    """Primary clusters whose triggering filing was accepted within ``max_age_hours``."""
    path = Path(serving_dir) / "clusters.parquet"
    if not path.is_file():
        raise FileNotFoundError(f"{path} not found: run the live sync first")
    df = pl.read_parquet(path).filter(pl.col("tier") == TIER)
    if exclude_fpi:  # unknown FPI status is kept, never guessed (same rule as the API)
        df = df.filter(~pl.col("is_fpi").fill_null(False))
    oldest = now - timedelta(hours=max_age_hours)
    out = [c for c in df.to_dicts()
           if c.get("trigger_acceptance_utc") is not None
           and oldest <= _utc(c["trigger_acceptance_utc"]) <= now + timedelta(hours=1)]
    return sorted(out, key=lambda c: (_utc(c["trigger_acceptance_utc"]), c["cluster_id"]))


# ----------------------------------------------------------------------------
# Formatting
# ----------------------------------------------------------------------------


def _usd(v: float | None) -> str:
    return "—" if v is None else f"${v:,.0f}"


def _sec(url: Any) -> str | None:
    return url if isinstance(url, str) and url.startswith(SEC_PREFIXES) else None


def filing_links(c: Mapping[str, Any]) -> list[tuple[str, str]]:
    """(accession, SEC index URL) of every Form 4 of the cluster, trigger first."""
    pairs = []
    for acc, url in zip(c.get("accessions") or [], c.get("sec_urls") or [], strict=False):
        u = _sec(url)
        if u:
            pairs.append((acc, u[:-4] + "-index.htm" if u.endswith(".txt") else u))
    trig = c.get("trigger_accession")
    return sorted(pairs, key=lambda p: (p[0] != trig, p[0]))


def _buyer_line(b: Mapping[str, Any]) -> tuple[str, str, bool, float | None]:
    names = " / ".join(b.get("owner_names") or []) or "—"
    role = " · ".join(b.get("officer_titles") or []) or ", ".join(b.get("roles") or []) or "—"
    return names, role, bool(b.get("has_c_level")), b.get("usd")


def dossier_url(c: Mapping[str, Any], public_url: str | None) -> str | None:
    return f"{public_url}/#/company/{c['issuer_cik']}" if public_url else None


def _facts(c: Mapping[str, Any]) -> dict[str, str]:
    label = c.get("entry_window_label") or ""
    et = str(c.get("trigger_acceptance_et") or "")
    return {
        "window": WINDOW_HEADLINE.get(label, label.upper() or "—"),
        "et": f"{et[:10]} {et[11:19]} ET" if len(et) >= 19 else "—",
        "ticker": c.get("ticker") or "s/ticker",
        "name": c.get("edgar_name") or c.get("issuer_name") or "—",
        "fpi": " [FPI]" if c.get("is_fpi") else "",
        "exchange": " · ".join(c.get("edgar_exchanges") or []) or "—",
        "units": f"{c.get('n_units_ge_10k')} (de {c.get('n_units')})",
        "usd": _usd(c.get("total_usd")),
        "dates": f"{c.get('first_tx_date')} -> {c.get('last_tx_date')}",
        "rule": (c.get("tier_rule") or "").replace(">=", "≥").replace("<=", "≤"),
    }


def format_text(c: Mapping[str, Any], public_url: str | None = None) -> str:
    f = _facts(c)
    lines = [
        "INSIDER INTELLIGENCE · CLUSTER PRIMARIO",
        f"{f['window']} · aceptado {f['et']}",
        f"{f['ticker']} · {f['name']}{f['fpi']}",
        f"Bolsa: {f['exchange']}",
        f"Unidades económicas >= $10k: {f['units']} · Volumen USD declarado: {f['usd']}",
        f"Compras: {f['dates']}",
        "Compradores:",
    ]
    buyers = list(c.get("buyers") or [])
    for b in buyers[:MAX_BUYERS]:
        names, role, clevel, usd = _buyer_line(b)
        lines.append(f"  - {names} — {role}{' [C-level]' if clevel else ''} — {_usd(usd)}")
    if len(buyers) > MAX_BUYERS:
        lines.append(f"  - +{len(buyers) - MAX_BUYERS} más")
    lines.append(f"Regla: {f['rule']}")
    links = filing_links(c)
    lines.append("Form 4 en SEC.gov:")
    lines += [f"  {u}" for _, u in links[:MAX_FILINGS]]
    if len(links) > MAX_FILINGS:
        lines.append(f"  +{len(links) - MAX_FILINGS} filings más")
    d = dossier_url(c, public_url)
    if d:
        lines.append(f"Dossier: {d}")
    lines.append(DISCLAIMER)
    return "\n".join(lines)


def format_telegram_html(c: Mapping[str, Any], public_url: str | None = None) -> str:
    f = {k: html.escape(v, quote=False) for k, v in _facts(c).items()}
    e = lambda s: html.escape(str(s), quote=False)  # noqa: E731
    lines = [
        "<b>INSIDER INTELLIGENCE · CLUSTER PRIMARIO</b>",
        f"<b>{f['window']}</b> · aceptado <code>{f['et']}</code>",
        f"<b>{f['ticker']}</b> · {f['name']}{f['fpi']}",
        f"Bolsa: {f['exchange']}",
        f"Unidades económicas ≥ $10k: <b>{f['units']}</b> · Volumen USD declarado: "
        f"<b>{f['usd']}</b>",
        f"Compras: {f['dates']}",
        "Compradores:",
    ]
    buyers = list(c.get("buyers") or [])
    for b in buyers[:MAX_BUYERS]:
        names, role, clevel, usd = _buyer_line(b)
        lines.append(f"• {e(names)} — {e(role)}{' <b>[C-level]</b>' if clevel else ''} — "
                     f"{e(_usd(usd))}")
    if len(buyers) > MAX_BUYERS:
        lines.append(f"• +{len(buyers) - MAX_BUYERS} más")
    lines.append(f"<i>Regla: {f['rule']}</i>")
    links = filing_links(c)
    lines.append("Form 4 en SEC.gov: " + " · ".join(
        f'<a href="{html.escape(u, quote=True)}">{e(acc)}</a>' for acc, u in links[:MAX_FILINGS]))
    d = dossier_url(c, public_url)
    if d:
        lines.append(f'<a href="{html.escape(d, quote=True)}">Dossier del emisor</a>')
    lines.append(f"<i>{e(DISCLAIMER)}</i>")
    return "\n".join(lines)


def webhook_payload(c: Mapping[str, Any], text: str, public_url: str | None) -> dict[str, Any]:
    return {
        "text": text,
        "content": text if len(text) <= 1900 else text[:1897] + "...",
        "alert": {
            "kind": TIER, "cluster_id": c["cluster_id"], "issuer_cik": c["issuer_cik"],
            "ticker": c.get("ticker"), "issuer_name": c.get("edgar_name") or c.get("issuer_name"),
            "is_fpi": c.get("is_fpi"), "exchanges": c.get("edgar_exchanges") or [],
            "pre_market": c.get("entry_window_label") == PREMARKET_LABEL,
            "entry_window_label": c.get("entry_window_label"),
            "trigger_acceptance_et": c.get("trigger_acceptance_et"),
            "trigger_accession": c.get("trigger_accession"),
            "n_units_ge_10k": c.get("n_units_ge_10k"), "n_units": c.get("n_units"),
            "total_usd_declared": c.get("total_usd"),
            "buyers": [{"names": b.get("owner_names") or [],
                        "officer_titles": b.get("officer_titles") or [],
                        "has_c_level": bool(b.get("has_c_level")), "usd": b.get("usd")}
                       for b in c.get("buyers") or []],
            "tier_rule": c.get("tier_rule"),
            "sec_form4_urls": [u for _, u in filing_links(c)],
            "dossier_url": dossier_url(c, public_url),
        },
    }


# ----------------------------------------------------------------------------
# State (dedupe)
# ----------------------------------------------------------------------------


@dataclass
class State:
    path: Path
    alerts: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> State:
        path = Path(path)
        if not path.is_file():
            return cls(path)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            # A corrupted state must not cause a burst: the freshness window still applies.
            log.warning("unreadable state file %s (%s): starting empty", path, exc)
            return cls(path)
        return cls(path, dict(raw.get("alerts") or {}))

    def delivered(self, c: Mapping[str, Any], channel: str) -> bool:
        tk = trigger_key(c)
        return any(channel in (e.get("channels") or {})
                   for k, e in self.alerts.items()
                   if k == c["cluster_id"] or e.get("trigger_key") == tk)

    def seen(self, c: Mapping[str, Any]) -> bool:
        tk = trigger_key(c)
        return any(k == c["cluster_id"] or e.get("trigger_key") == tk
                   for k, e in self.alerts.items())

    def mark(self, c: Mapping[str, Any], channel: str, now: datetime) -> None:
        e = self.alerts.setdefault(c["cluster_id"], {
            "trigger_key": trigger_key(c), "issuer_cik": c["issuer_cik"],
            "ticker": c.get("ticker"),
            "trigger_acceptance_utc": _utc(c["trigger_acceptance_utc"]).isoformat(),
            "channels": {}})
        e["channels"][channel] = now.isoformat()

    def prune(self, now: datetime) -> None:
        cutoff = now - timedelta(days=PRUNE_AFTER_DAYS)
        self.alerts = {k: e for k, e in self.alerts.items()
                       if _utc(e.get("trigger_acceptance_utc") or now) >= cutoff}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps({"version": STATE_VERSION, "alerts": self.alerts},
                                  indent=1, sort_keys=True, ensure_ascii=False) + "\n",
                       encoding="utf-8")
        os.replace(tmp, self.path)


# ----------------------------------------------------------------------------
# Channels
# ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Channels:
    telegram_token: str | None = None
    telegram_chat_id: str | None = None
    webhook_url: str | None = None
    public_url: str | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Channels:
        get = lambda k: (env.get(k) or "").strip() or None  # noqa: E731
        token, chat, hook, public = (get("TELEGRAM_BOT_TOKEN"), get("TELEGRAM_CHAT_ID"),
                                     get("ALERT_WEBHOOK_URL"), get("PUBLIC_APP_URL"))
        if bool(token) != bool(chat):
            log.warning("Telegram needs both TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID; "
                        "Telegram disabled")
            token = chat = None
        if hook and not hook.startswith("https://"):
            raise AlertConfigError("ALERT_WEBHOOK_URL must be an https:// URL")
        if public and not public.startswith(("https://", "http://localhost",
                                             "http://127.0.0.1")):
            raise AlertConfigError("PUBLIC_APP_URL must be an https:// URL")
        return cls(token, chat, hook, public.rstrip("/") if public else None)

    @property
    def names(self) -> list[str]:
        return [n for n, on in (("telegram", self.telegram_token), ("webhook", self.webhook_url))
                if on]


def _post(client: httpx.Client, channel: str, url: str, payload: dict[str, Any]) -> bool:
    # Never log the URL: the Telegram one embeds the bot token, a webhook URL is a secret too.
    try:
        r = client.post(url, json=payload)
    except httpx.HTTPError as exc:
        log.error("%s delivery failed: %s", channel, type(exc).__name__)
        return False
    if 200 <= r.status_code < 300:
        return True
    log.error("%s delivery failed: HTTP %s", channel, r.status_code)
    return False


def send(client: httpx.Client, ch: Channels, channel: str, c: Mapping[str, Any]) -> bool:
    if channel == "telegram":
        return _post(client, channel, f"{TELEGRAM_API}/bot{ch.telegram_token}/sendMessage", {
            "chat_id": ch.telegram_chat_id, "text": format_telegram_html(c, ch.public_url),
            "parse_mode": "HTML", "disable_web_page_preview": True})
    text = format_text(c, ch.public_url)
    return _post(client, channel, str(ch.webhook_url), webhook_payload(c, text, ch.public_url))


# ----------------------------------------------------------------------------
# Run
# ----------------------------------------------------------------------------


@dataclass
class RunResult:
    candidates: int = 0
    pending: int = 0
    delivered: int = 0
    failed: int = 0
    dry_run_messages: list[str] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return 1 if self.failed else 0


def run(serving_dir: Path, state_file: Path, *, dry_run: bool = False,
        max_age_hours: float = DEFAULT_MAX_AGE_HOURS, exclude_fpi: bool = False,
        env: Mapping[str, str] | None = None, client: httpx.Client | None = None,
        now: datetime | None = None) -> RunResult:
    if max_age_hours <= 0:
        raise ValueError("max_age_hours must be > 0")
    now = now or datetime.now(UTC)
    ch = Channels.from_env(os.environ if env is None else env)
    state = State.load(state_file)
    cands = candidates(serving_dir, now=now, max_age_hours=max_age_hours,
                       exclude_fpi=exclude_fpi)
    res = RunResult(candidates=len(cands))
    channels = ch.names
    if dry_run:
        pending = [c for c in cands
                   if (not channels and not state.seen(c))
                   or any(not state.delivered(c, n) for n in channels)]
        res.pending = len(pending)
        res.dry_run_messages = [format_text(c, ch.public_url) for c in pending]
        log.info("dry-run: %d fresh primary clusters, %d would be sent (state not modified)",
                 len(cands), len(pending))
        return res
    if not channels:
        log.info("No alert channels configured; skipping delivery")
        return res
    own = client is None
    client = client or httpx.Client(timeout=HTTP_TIMEOUT)
    try:
        for c in cands:
            todo = [n for n in channels if not state.delivered(c, n)]
            res.pending += bool(todo)
            for n in todo:
                if send(client, ch, n, c):
                    state.mark(c, n, now)
                    state.save()  # persist each success: a crash never re-sends it
                    res.delivered += 1
                    log.info("alert sent via %s: %s %s", n, c.get("ticker"), c["cluster_id"])
                else:
                    res.failed += 1
    finally:
        if own:
            client.close()
    state.prune(now)
    if res.delivered or state.path.is_file():
        state.save()
    log.info("alerts: %d fresh primary clusters, %d pending, %d delivered, %d failed",
             res.candidates, res.pending, res.delivered, res.failed)
    return res


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m insider_intel.live.alerts",
                                description="T7 opt-in alerts for new primary clusters.")
    p.add_argument("--serving-dir", type=Path, default=LIVE_ROOT / SERVING_DIRNAME)
    p.add_argument("--state-file", type=Path, default=DEFAULT_STATE_FILE)
    p.add_argument("--dry-run", action="store_true",
                   help="print the messages that would be sent; never touch the state file")
    p.add_argument("--max-age-hours", type=float, default=DEFAULT_MAX_AGE_HOURS,
                   help="only clusters whose trigger filing is at most this old "
                        "(default %(default)s)")
    p.add_argument("--exclude-fpi", action="store_true",
                   help="skip Foreign Private Issuers (unknown FPI status is kept)")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines include the URL
    try:
        res = run(args.serving_dir, args.state_file, dry_run=args.dry_run,
                  max_age_hours=args.max_age_hours, exclude_fpi=args.exclude_fpi)
    except (AlertConfigError, FileNotFoundError, ValueError) as exc:
        log.error("%s", exc)
        return 2
    for msg in res.dry_run_messages:
        print(msg, end="\n\n")
    return res.exit_code


if __name__ == "__main__":
    sys.exit(main())
