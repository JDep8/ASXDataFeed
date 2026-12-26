"""Render a read-only operations dashboard from stored service observations."""

from __future__ import annotations

import html
import json
import os
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from shutil import disk_usage
from zoneinfo import ZoneInfo

from .enrichment import SCHEDULE
from .research_backup import DAY, current_backup
from .warehouse import Warehouse

SYDNEY = ZoneInfo("Australia/Sydney")

STYLE = """
:root{color-scheme:dark;--background:#0b1220;--panel:#121d2d;--line:#26354b;
--text:#edf4ff;--dim:#a9b9d0;--accent:#66e2c1;--amber:#ffcc79;--red:#ff9a9e;--blue:#85b9ff}
*{box-sizing:border-box}body{margin:0;background:var(--background);
color:var(--text);font:15px/1.55 "Segoe UI",system-ui,sans-serif}
main{max-width:1200px;margin:auto;padding:34px clamp(16px,4vw,54px) 50px}
header{border-bottom:1px solid var(--line);padding-bottom:24px;display:flex;
justify-content:space-between;align-items:center;gap:20px;flex-wrap:wrap}
h1,h2,h3,p{margin:0}h1{font-size:clamp(34px,6vw,52px);line-height:1.08;letter-spacing:-.055em}
h2{font-size:19px;letter-spacing:-.025em;margin-bottom:12px}h3{font-size:15px}
.subtitle,.detail,time,small{color:var(--dim)}.subtitle{margin-top:6px}
.controls{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
button{border:1px solid #377d71;border-radius:8px;background:#153632;color:#c4fff1;
font:inherit;font-weight:650;padding:9px 14px;cursor:pointer}
button:hover{background:#1d4a43}button:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
.tag{display:inline-flex;align-items:center;gap:7px;border:1px solid var(--line);
border-radius:999px;padding:3px 9px;font-size:12px;font-weight:650;white-space:nowrap}
.tag::before{content:"";width:7px;height:7px;border-radius:50%;background:currentColor}
.ok{color:var(--accent)}.warn{color:var(--amber)}.bad{color:var(--red)}.neutral{color:var(--dim)}
.connection-overview{padding:14px 0;border-bottom:1px solid var(--line)}
.connection-overview h2{margin-bottom:9px}
.connection-lights{display:flex;flex-wrap:wrap;gap:7px}
.connection-light{display:inline-flex;align-items:center;gap:7px;border:1px solid var(--line);
border-radius:8px;padding:6px 9px;font-size:12px;font-weight:700;white-space:nowrap}
.connection-light::before{content:"";width:9px;height:9px;border-radius:50%;background:currentColor;
box-shadow:0 0 9px currentColor}
.connection-light small{font-size:10px;font-weight:500;color:var(--dim)}
.connection-legend{margin-top:7px;font-size:11px;color:var(--dim)}
.overview{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:22px 0}
.metric,.panel{border:1px solid var(--line);background:var(--panel);border-radius:13px}
.metric{padding:16px 17px;min-width:0}.metric:first-child{border-top:2px solid var(--accent)}
.metric dt{color:var(--dim);font-size:13px}.metric dd{margin:4px 0 1px;font-size:clamp(20px,2.6vw,32px);
font-weight:700;letter-spacing:-.045em;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.metric small{display:block;font-size:12px}.layout{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:14px}
.panel{padding:18px 20px;min-width:0}.stack{display:grid;gap:14px;align-content:start}
.list-row{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:10px 0;border-top:1px solid var(--line)}
.list-row>*{min-width:0}.list-row time,.list-row .detail{text-align:right;overflow-wrap:anywhere}
.provider-note{margin:0 0 9px;font-size:12px;overflow-wrap:anywhere}
.quota{padding:11px 0;border-top:1px solid var(--line)}.quota .list-row{border:0;padding:0 0 5px}
progress{display:block;width:100%;height:8px;border:0;border-radius:99px;overflow:hidden;
appearance:none;background:#293950;accent-color:var(--accent)}
progress::-webkit-progress-bar{background:#293950}
progress::-webkit-progress-value{background:var(--accent);border-radius:99px}
progress::-moz-progress-bar{background:var(--accent);border-radius:99px}
.quota .detail{display:block;margin-top:5px;font-size:12px}
.chart{display:grid;gap:8px;margin-top:14px}
.chart-row{display:grid;grid-template-columns:50px minmax(40px,1fr) 56px;gap:9px;align-items:center}
.chart-row .number{text-align:right}.chart-row progress{accent-color:var(--blue)}
.chart-row progress::-webkit-progress-value{background:var(--blue)}
.chart-row progress::-moz-progress-bar{background:var(--blue)}
.queue{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px;margin:0 0 12px}
.queue div{background:#192638;border-radius:8px;padding:7px;text-align:center}
.queue b{display:block;font-size:17px;font-variant-numeric:tabular-nums}.queue small{font-size:11px}
.queue-table{width:100%;border-collapse:collapse;font-size:13px}
.queue-table th,.queue-table td{padding:7px 2px;border-top:1px solid var(--line);text-align:left}
.queue-table td:not(:first-child),.queue-table th:not(:first-child){text-align:right}
.number{font-variant-numeric:tabular-nums}footer{margin-top:18px;font-size:12px;color:var(--dim)}
@media(max-width:760px){.overview{grid-template-columns:repeat(2,minmax(0,1fr))}.layout{grid-template-columns:1fr}}
@media(max-width:380px){.panel{padding:14px}.metric{padding:12px}.controls{gap:8px}}
"""

JOB_NAMES = {
    "history": "Price history",
    "adjustments": "Adjusted prices",
    "dividends": "Past dividends",
    "quova": "Upcoming dividends",
    "listing": "Listings",
    "splits": "Splits",
    "delayed_quote": "Delayed quotes",
    "market": "Whole-market refresh",
}

RESEARCH_SOURCES = (
    ("OpenFIGI", ("figi",), None, 90 * 86400),
    ("GLEIF", ("gleif",), None, 90 * 86400),
    ("SEC EDGAR", ("sec",), "SEC_CONTACT_EMAIL", 30 * 86400),
    ("ClinicalTrials.gov", ("trials",), None, 7 * 86400),
    ("GDELT news", ("news",), None, 7 * 86400),
    ("ABS", ("abs",), None, 7 * 86400),
    ("RBA", ("rba",), None, 2 * 86400),
    ("World Bank commodities", ("commodities",), None, 7 * 86400),
    ("ATO transparency", ("ato",), None, 30 * 86400),
    ("CER emissions", ("emissions",), None, 90 * 86400),
)


def _timestamp(value: float) -> str:
    if not value:
        return "Awaiting first run"
    return datetime.fromtimestamp(value, SYDNEY).strftime("%d %b %Y · %H:%M %Z")


def _tag(label: str, tone: str) -> str:
    return f'<span class="tag {tone}">{html.escape(label)}</span>'


def _connection_light(label: str, state: str, tone: str, detail: str = "") -> str:
    return (
        f'<span class="connection-light {tone}" title="{html.escape(detail, quote=True)}">'
        f"{html.escape(label)}<small>{html.escape(state)}</small></span>"
    )


def _metric(label: str, value: str, detail: str) -> str:
    return (
        f'<div class="metric"><dt>{html.escape(label)}</dt>'
        f"<dd>{html.escape(value)}</dd><small>{html.escape(detail)}</small></div>"
    )


def _line(label: str, value: str) -> str:
    return (
        f'<div class="list-row"><span>{html.escape(label)}</span>'
        f'<span class="detail">{html.escape(value)}</span></div>'
    )


def _due(timestamp):
    return (
        _timestamp(timestamp) if timestamp > time.time() else "Due on next worker run"
    )


def _status_row(label, state, tone, lines):
    return (
        f'<div class="list-row"><h3>{html.escape(label)}</h3>{_tag(state, tone)}</div>'
        + '<p class="detail provider-note">'
        + "<br>".join(html.escape(line) for line in lines)
        + "</p>"
    )


def _provider(store, key, label, max_age):
    checked, data = store.cached("provider_status", key)
    success = data.get("last_success") or (checked if data.get("ok") else 0)
    if key == "quova" and not success:
        with store.database.connect() as conn:
            success = conn.execute(
                "SELECT max(checked_at) FROM sync_cache WHERE kind IN ('quova','quova_history')"
            ).fetchone()[0]
    lines = []
    if data.get("paused"):
        state, tone = "Paused", "warn"
        lines.append(data["error"])
        if data.get("probe_error"):
            lines.append(data["probe_error"])
        lines.append("Data requests suspended until account access returns.")
        next_check = "Next free account check: " + _due(data["next_probe"])
    else:
        if data.get("recovering"):
            state, tone = "Resuming", "warn"
            lines.append("Account restored. Waiting for the first data check.")
        elif not checked:
            state, tone = "Awaiting check", "neutral"
        elif not data.get("ok"):
            state, tone = "Failed", "bad"
            lines.append(data.get("error") or "Last check failed")
        elif time.time() - checked > max_age:
            state, tone = "Overdue", "warn"
        else:
            state, tone = "Connected", "ok"
        if key == "quova":
            with store.database.connect() as conn:
                retry = conn.execute("""SELECT min(next_at) FROM sync_jobs WHERE kind='quova'
                                    AND state IN ('pending','failed')""").fetchone()[0]
            due = checked + 86400 if checked else 0
            next_check = "Next refresh due: " + _due(
                min(due, retry) if retry is not None else due
            )
        else:
            # EODHD is checked at worker startup. The timer uses OnUnitActiveSec,
            # so the prior run's completion would overstate the next check time.
            next_check = "Next check (estimate): " + _due(
                checked + 300 if checked else 0
            )
    lines.extend(["Last success: " + _timestamp(success), next_check])
    return _status_row(label, state, tone, lines), _connection_light(
        label, state, tone, " | ".join(lines)
    )


def _research_health(store: Warehouse) -> tuple[str, str]:
    """Return detailed rows and glanceable lights from stored checks only."""
    rows, lights = [], []
    with store.database.connect() as conn:
        for label, kinds, required_key, max_age in RESEARCH_SOURCES:
            if required_key and not os.getenv(required_key):
                rows.append(_line(label, "Not configured"))
                lights.append(
                    _connection_light(
                        label, "Not configured", "warn", f"Missing {required_key}"
                    )
                )
                continue
            name = kinds[0]
            kind = "research:" + name
            symbol, interval = SCHEDULE.get(name, (None, None))
            checked = (
                conn.execute(
                    "SELECT max(checked_at) FROM sync_cache WHERE kind=? AND (? IS NULL OR symbol=?)",
                    (kind, symbol, symbol),
                ).fetchone()[0]
                or 0
            )
            jobs = conn.execute(
                """SELECT symbol,state,error,next_at FROM sync_jobs
                   WHERE kind=? AND state!='done' ORDER BY next_at""",
                (kind,),
            ).fetchall()
            failures = [job for job in jobs if job["state"] == "failed"]
            active = next(
                (j for j in jobs if symbol is None or j["symbol"] == symbol), None
            )
            lines = []
            backup = (
                current_backup(store, name, symbol, checked)
                if active and active["state"] in ("failed", "running")
                else None
            )
            if backup:
                if name == "abs":
                    summary = f"CPI through {backup['data'][0]['TIME_PERIOD']}"
                else:
                    n = len(backup["data"])
                    summary = (
                        f"{symbol} - {n} {'match' if n == 1 else 'matches'} in 30 days"
                    )
                saved = datetime.fromisoformat(backup["checked_at"]).timestamp()
                lines.append(f"Backup from {backup['provider']} - {summary}")
                lines.append("Backup checked: " + _timestamp(saved))
                if backup.get("renewal_due"):
                    lines.append(
                        "Showing the previous CPI readings while renewal is due."
                    )
                else:
                    lines.append("Backup renewal due if needed: " + _due(saved + DAY))
            if failures:
                # One sample's backup cannot cover independent ticker failures.
                label_state, tone = f"{len(failures)} failed", "bad"
                failure = failures[0]
                if backup and failures == [active]:
                    label_state, tone = f"{backup['provider']} backup", "warn"
                source = label if failure["symbol"] == "AU" else failure["symbol"]
                lines.append(f"{source} - {failure['error'] or 'Request failed'}")
                lines.append("Next retry: " + _due(failure["next_at"]))
            elif backup:
                label_state, tone = f"{backup['provider']} backup", "warn"
            elif checked and time.time() - checked <= max_age:
                label_state, tone = "Connected", "ok"
            elif checked:
                label_state, tone = "Overdue", "warn"
            else:
                label_state, tone = "Not checked", "neutral"
            target = f" ({symbol})" if symbol and symbol != "AU" else ""
            source_name = f"{label} " if backup else ""
            lines.append(f"Last {source_name}success{target}: " + _timestamp(checked))
            if active and active["state"] != "failed":
                lines.append(
                    "Refresh in progress"
                    if active["state"] == "running"
                    else "Next refresh: " + _due(active["next_at"])
                )
            elif interval and not active:
                lines.append("Next refresh: " + _due(checked + interval))
            elif not interval and not jobs:
                lines.append("Refreshes on demand")
            lights.append(
                _connection_light(label, label_state, tone, " | ".join(lines))
            )
            rows.append(_status_row(label, label_state, tone, lines))
    lights.append(
        _connection_light(
            "Shorted", "Not integrated", "neutral", "Not an active connection"
        )
    )
    imports = store.database.connect
    with imports() as conn:
        imported = conn.execute(
            "SELECT count(*) FROM sync_cache WHERE kind LIKE 'import:%'"
        ).fetchone()[0]
    import_state, import_tone = ("Loaded", "ok") if imported else ("No data", "warn")
    lights.append(
        _connection_light(
            "Fund imports", import_state, import_tone, f"{imported} imported sections"
        )
    )
    rows.append(_line("Shorted", "Not integrated"))
    rows.append(
        _line(
            "Manual company and fund imports", "Loaded" if imported else "Awaiting data"
        )
    )
    return "".join(rows), "".join(lights)


def _quota(label: str, used: int, limit: int, cycle: str, period: str) -> str:
    ratio = min(used, limit)
    return (
        f'<div class="quota"><div class="list-row"><h3>{label}</h3>'
        f'<span class="number">{used:,} / {limit:,}</span></div>'
        f'<progress aria-label="{label} credits used" value="{ratio}" max="{limit}"></progress>'
        f'<span class="detail">{cycle} · {html.escape(period)}</span></div>'
    )


def render_dashboard(
    store: Warehouse | None, database: Path, *, quova_limit: int = 2000
) -> str:
    """Build dashboard HTML without contacting external data services."""
    now = datetime.now(SYDNEY)
    free = disk_usage(database.resolve().parent).free / 1024**3
    sections = ""
    connection_lights = _connection_light(
        "API", "Online", "ok", "Dashboard request is being served"
    )
    metrics = _metric("Operating mode", "Unmanaged", "API is responding")
    if store:
        refreshed, session = store.cached("latest_session", "AU")
        worker_time, _ = store.cached("worker", "local")
        backup_time, _ = store.cached("backup", "local")
        with store.database.connect() as conn:
            jobs = conn.execute(
                "SELECT kind,state,count(*) AS n FROM sync_jobs GROUP BY kind,state"
            ).fetchall()
            quotas = {
                item["provider"]: item
                for item in conn.execute(
                    """SELECT q.* FROM request_quota q WHERE q.period =
                       (SELECT max(period) FROM request_quota WHERE provider=q.provider)"""
                )
            }
            count = conn.execute("SELECT count(*) FROM eod_prices").fetchone()[0]
            recent = [
                json.loads(row["payload"])
                for row in conn.execute(
                    """SELECT payload FROM sync_cache WHERE kind='session'
                       AND json_extract(payload,'$.bars') > 0 ORDER BY symbol DESC LIMIT 7"""
                )
            ]
        states = ("pending", "running", "failed", "done")
        totals = Counter()
        by_kind: dict[str, Counter] = {}
        for job in jobs:
            totals[job["state"]] += job["n"]
            by_kind.setdefault(job["kind"], Counter())[job["state"]] = job["n"]
        metrics = (
            _metric(
                "Latest ASX close",
                session.get("date", "Awaiting data"),
                f"{session.get('bars', 0):,} symbols in last full session",
            )
            + _metric(
                "Stored daily bars", f"{count:,}", "Across all cached symbols and dates"
            )
            + _metric(
                "Background work",
                str(totals["pending"] + totals["running"]),
                "Pending or running",
            )
            + _metric("Free storage", f"{free:.1f} GiB", "On the database drive")
        )
        provider_html = ""
        for key, label, max_age in (
            ("eodhd", "EODHD", 1200),
            ("quova", "Quova", 26 * 3600),
        ):
            row, light = _provider(store, key, label, max_age)
            provider_html += row
            connection_lights += light
        source_rows, source_lights = _research_health(store)
        connection_lights += source_lights
        operation_html = (
            _line("Last full market refresh", _timestamp(refreshed))
            + _line("Last worker completion", _timestamp(worker_time))
            + _line("Last integrity-checked backup", _timestamp(backup_time))
        )
        max_bars = max((row["bars"] for row in recent), default=1)
        chart = []
        for session_row in recent:
            day = datetime.fromisoformat(session_row["date"]).strftime("%d %b")
            bars = session_row["bars"]
            chart.append(
                f'<div class="chart-row"><time datetime="{html.escape(session_row["date"])}">{day}</time>'
                f'<progress value="{bars}" max="{max_bars}" aria-label="{day}: {bars:,} bars"></progress>'
                f'<span class="number">{bars:,}</span></div>'
            )
        quota_html = ""
        for name, label, limit, cycle in (
            ("eodhd", "EODHD", 100_000, "Daily · resets at 00:00 UTC"),
            (
                "quova",
                "Quova",
                quova_limit,
                "Local monthly allowance including trial requests",
            ),
        ):
            item = quotas.get(name)
            if item:
                quota_html += _quota(
                    label, item["calls"], max(1, limit), cycle, item["period"]
                )
            else:
                quota_html += _line(label, "Awaiting usage data")
        observed, usage = store.cached("quova_usage", "account")
        if observed and isinstance(usage.get("remaining"), int):
            quota_html += _line(
                "Quova balance",
                f"{usage['remaining']:,} left at {_timestamp(observed)}",
            )
        queue = "".join(
            f"<div><b>{totals[state]:,}</b><small>{label}</small></div>"
            for state, label in zip(states, ("Pending", "Running", "Failed", "Done"))
        )
        rows = "".join(
            f"<tr><td>{html.escape(JOB_NAMES.get(kind, kind))}</td>"
            + "".join(f'<td class="number">{values[state]:,}</td>' for state in states)
            + "</tr>"
            for kind, values in sorted(by_kind.items())
        )
        job_table = (
            '<table class="queue-table"><thead><tr><th scope="col">Job</th>'
            '<th scope="col">Pending</th><th scope="col">Running</th>'
            '<th scope="col">Failed</th><th scope="col">Done</th></tr></thead>'
            f"<tbody>{rows}</tbody></table>"
            if rows
            else '<p class="detail">No jobs recorded yet.</p>'
        )
        sections = (
            '<div class="layout"><div class="stack">'
            f'<section class="panel"><h2>Provider health</h2>{provider_html}{operation_html}</section>'
            f'<section class="panel"><h2>Research sources</h2><p class="detail provider-note">Times are in Sydney. The worker runs about every five minutes and picks up checks once due.</p>{source_rows}</section>'
            '<section class="panel"><h2>Recent ASX sessions</h2>'
            '<p class="detail">Daily bars saved in each full market refresh</p>'
            f'<div class="chart">{"".join(chart) or "Awaiting first session"}</div></section>'
            '</div><div class="stack">'
            f'<section class="panel"><h2>API credits</h2>{quota_html}</section>'
            f'<section class="panel"><h2>Background queue</h2><p class="detail">Counts reflect the last result for each job. Earlier failures remain until those jobs run successfully.</p><div class="queue">{queue}</div>{job_table}</section>'
            "</div></div>"
        )
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>DailyBars Dashboard</title><style>{STYLE}</style></head><body><main>"
        '<header><div><h1>DailyBars</h1><p class="subtitle">ASX data operations</p></div>'
        f'<div class="controls">{_tag("API online", "ok")}'
        '<form method="get"><button>Refresh dashboard</button></form></div></header>'
        f'<section class="connection-overview"><h2>Connections at a glance</h2>'
        f'<div class="connection-lights">{connection_lights}</div>'
        '<p class="connection-legend">Recorded checks · Green = connected · Amber = backup active or check needed · Red = unresolved failure. See Research sources for details.</p></section>'
        f'<dl class="overview">{metrics}</dl>{sections}'
        f"<footer>DailyBars · Sydney time · Viewed {_timestamp(now.timestamp())}</footer>"
        "</main></body></html>"
    )
