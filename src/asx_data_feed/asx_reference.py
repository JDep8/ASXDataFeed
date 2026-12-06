"""Read published ASX reference records used by the managed worker."""

import io
import re
from datetime import date, datetime
from html import unescape
from urllib.parse import urlencode

import httpx
from openpyxl import load_workbook

from .providers.eodhd import ProviderError

ASX = "https://www.asx.com.au"
CODE_CHANGES = (
    ASX + "/markets/market-resources/asx-codes-and-descriptors/asx-code-changes"
)
REMOVALS = ASX + "/asx/1/delisted-companies"
LIC_REPORTS = (
    ASX + "/issuers/investment-products/asx-investment-products-monthly-report"
)
CODE = re.compile(r"[A-Z0-9]{3,6}")


def notices(symbol: str, year: int, pattern: str) -> list[dict]:
    """Retrieve candidate notice links for review before a listing change is applied."""
    query = urlencode(
        {
            "by": "asxCode",
            "asxCode": symbol.removesuffix(".AU"),
            "timeframe": "Y",
            "year": year,
        }
    )
    page = get(f"{ASX}/asx/v2/statistics/announcements.do?{query}").text
    candidates = []
    for path, title in re.findall(
        r'href="(/asx/v2/statistics/displayAnnouncement\.do\?[^"]+)"\s*>\s*([^<]+)',
        page,
        re.IGNORECASE,
    ):
        title = unescape(title).strip()
        if re.search(pattern, title, re.IGNORECASE):
            candidates.append({"title": title, "source": ASX + unescape(path)})
    return candidates


def get(url):
    """Retrieve an authorised public reference input with a bounded timeout."""
    try:
        response = httpx.get(url, timeout=12, follow_redirects=True)
        response.raise_for_status()
        return response
    except httpx.HTTPError as exc:
        raise ProviderError("ASX reference data request failed") from exc


def code_changes(html):
    """Parse dated code and name changes from the published yearly tables."""
    years = re.findall(r'data-cmp-hook-tabs="tab">\s*(20\d\d)\s*</li>', html)
    tables = re.findall(r"<table\b[^>]*>(.*?)</table>", html, re.DOTALL | re.IGNORECASE)
    if not years or len(years) != len(tables):
        raise ProviderError("ASX code-change table layout changed")
    result = []
    for year, table in zip(years, tables, strict=True):
        for row in re.findall(
            r"<tr\b[^>]*>(.*?)</tr>", table, re.DOTALL | re.IGNORECASE
        ):
            cells = [
                unescape(re.sub(r"<[^>]+>", " ", item)).strip()
                for item in re.findall(
                    r"<td\b[^>]*>(.*?)</td>", row, re.DOTALL | re.IGNORECASE
                )
            ]
            if len(cells) != 5:
                continue
            day, old, old_name, new, new_name = cells
            if not CODE.fullmatch(old) or not CODE.fullmatch(new):
                continue
            parts = day.replace("-", " ").split()
            if len(parts) != 2:
                continue
            try:
                effective = datetime.strptime(
                    f"{year} {parts[0]} {parts[1][:3]}", "%Y %d %b"
                ).date()
            except ValueError:
                continue
            if effective > date.today():
                continue
            result.append(
                {
                    "kind": "rename" if old != new else "name_change",
                    "symbol": old + ".AU",
                    "successor": new + ".AU",
                    "effective_date": effective.isoformat(),
                    "old_name": old_name,
                    "new_name": new_name,
                    "source": CODE_CHANGES,
                }
            )
    if not result:
        raise ProviderError("ASX code-change tables were empty")
    return result


def removals(rows):
    """Normalise explicit listing removals with their effective dates."""
    if not isinstance(rows, list) or not rows:
        raise ProviderError("ASX removal list was unavailable")
    return [
        {
            "kind": "delisting",
            "symbol": row["code"] + ".AU",
            "effective_date": date.fromisoformat(row["delisting_date"]).isoformat(),
            "old_name": row["name_full"],
            "reason": row["reason_delisted"],
            "source": REMOVALS,
        }
        for row in rows
        if CODE.fullmatch(row.get("code", ""))
    ]


def latest_lic_workbook(html):
    """Find the newest dated workbook from the report directory."""
    matches = re.findall(
        r'href="(/content/dam/asx/issuers/asx-investment-products-reports/'
        r'(20\d\d)/excel/asx-investment-products-([a-z]+)-\2[^"/]*\.xlsx)"',
        html,
        re.IGNORECASE,
    )
    reports = []
    for path, year, month in matches:
        try:
            period = datetime.strptime(f"{year} {month[:3]}", "%Y %b").date()
        except ValueError:
            continue
        if period <= date.today():
            reports.append((period, ASX + path))
    if not reports:
        raise ProviderError("ASX LIC workbook link was missing")
    return max(reports)


def lic_symbols(content):
    """Read company shares from the LIC and LIT worksheet."""
    workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    try:
        result = {
            code + ".AU"
            for code, kind, *_ in workbook["Spotlight LIC List"].values
            if isinstance(code, str) and CODE.fullmatch(code) and kind == "Shares"
        }
    finally:
        workbook.close()
    if len(result) < 10:
        raise ProviderError("ASX LIC workbook contained too few classifications")
    return result
