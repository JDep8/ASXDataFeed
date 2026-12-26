"""Shared public datasets. Entity candidates retain the publisher's name and identifier."""

import csv
import io
import re
from datetime import datetime
from http import HTTPStatus
from zipfile import BadZipFile
from zoneinfo import ZoneInfo

import httpx
from openpyxl import load_workbook

from .providers.eodhd import ProviderError

URLS = {
    "abs": "https://data.api.abs.gov.au/rest/data/CPI/1.10001.10.50.Q?format=csv&lastNObservations=8",
    "rba": "https://www.rba.gov.au/statistics/tables/xls/f02d.xlsx",
    "commodities": "https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/related/CMO-Historical-Data-Monthly.xlsx",
    "ato": "https://data.gov.au/data/api/3/action/package_show?id=corporate-transparency",
    "emissions": "https://cer.gov.au/document/greenhouse-and-energy-information-registered-corporation-2024-25-0",
}


def http_reason(status):
    phrase = (
        HTTPStatus(status).phrase
        if status in HTTPStatus._value2member_map_
        else "Upstream error"
    )
    return f"HTTP {status} - {phrase}"


def _abs_website_notice(response):
    """Extract only a well-formed, future Sydney restoration estimate from ABS."""
    match = re.search(
        r"ABS website is expected to be back online from\s+"
        r"(\d{1,2}(?::\d{2})?[ap]m) (\d{1,2} [A-Za-z]+ \d{4}) (AE[DS]T)\b",
        response.text[:65536],
        re.IGNORECASE,
    )
    if not match:
        return ""
    clock, day, zone = match.groups()
    fmt = "%d %B %Y %I:%M%p" if ":" in clock else "%d %B %Y %I%p"
    try:
        expected = datetime.strptime(f"{day} {clock}", fmt).replace(
            tzinfo=ZoneInfo("Australia/Sydney")
        )
    except ValueError:
        return ""
    if expected.tzname() != zone.upper() or expected <= datetime.now(expected.tzinfo):
        return ""
    return expected.strftime(
        ". ABS expects its website back from %d %b %Y at %H:%M %Z."
    )


def get(url):
    """Fetch a public resource with TLS verification, redirects, and a timeout."""
    response = httpx.get(url, timeout=30, follow_redirects=True)
    response.raise_for_status()
    return response


def fetch(name):
    """Download and normalize one named public dataset into API-ready fields."""
    url = URLS[name]
    try:
        response = get(url)
        if name in ("abs", "emissions"):
            try:
                decoded = response.content.decode("utf-8-sig")
            except UnicodeDecodeError:
                decoded = response.content.decode("cp1252")
            rows = list(csv.DictReader(io.StringIO(decoded)))
            if (
                not rows
                or ("TIME_PERIOD" if name == "abs" else "Organisation name")
                not in rows[0]
            ):
                raise ProviderError("Unrecognised public CSV")
            if name == "emissions":
                return url, {"period": "2024-25", "entities": rows}
            return url, rows
        if name == "ato":
            resources = response.json()["result"]["resources"]
            item = max(
                (
                    r
                    for r in resources
                    if r["url"].startswith("https://data.gov.au/")
                    and re.match(r"20\d\d-\d\d Report of Entity", r["name"])
                ),
                key=lambda r: r["name"],
            )
            url = item["url"]
            response = get(url)
        workbook = load_workbook(
            io.BytesIO(response.content), read_only=True, data_only=True
        )
        try:
            if name == "ato":
                rows = iter(workbook["Income tax details"].values)
                columns = next(rows)
                if columns[:2] != ("Name", "ABN"):
                    raise ProviderError("Unrecognised ATO layout")
                return url, {
                    "period": item["name"][:7],
                    "entities": [dict(zip(columns, r)) for r in rows if r[0]],
                }
            sheet = "Data" if name == "rba" else "Monthly Prices"
            rows = list(workbook[sheet].values)
            labels = rows[1 if name == "rba" else 4]
            units = rows[5]
            observations = [
                r
                for r in rows[11 if name == "rba" else 6 :]
                if r[0] and any(isinstance(v, (int, float)) for v in r[1:])
            ]
            if not observations:
                raise ProviderError("Empty public workbook")
            return url, {
                "series": list(labels[1:]),
                "units": list(units[1:]),
                "observations": [
                    {"period": str(r[0])[:10], "values": list(r[1:])}
                    for r in observations[-12:]
                ],
            }
        finally:
            workbook.close()
    except httpx.HTTPStatusError as exc:
        reason = http_reason(exc.response.status_code)
        if name == "abs" and exc.response.status_code == 503:
            reason += _abs_website_notice(exc.response)
        raise ProviderError(reason) from None
    except (httpx.HTTPError, BadZipFile, StopIteration) as exc:
        raise ProviderError(
            f"Public dataset unavailable ({type(exc).__name__})"
        ) from None


def entity_candidates(section, names):
    """Match normalized names while retaining candidate-only identity status."""

    def normalize(value):
        return re.sub(r"\bLTD\.?$", "LIMITED", str(value).upper().strip())

    data = section.get("data")
    if not data:
        return section
    keys = {normalize(n) for n in names if n}
    matches = [
        row
        for row in data["entities"]
        if normalize(row.get("Name") or row.get("Organisation name")) in keys
    ]
    return {
        **section,
        "data": {
            "period": data["period"],
            "name_match_candidates": matches,
            "identity_verified": False,
        },
    }
