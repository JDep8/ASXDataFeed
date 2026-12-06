"""Build and validate the reproducible external DailyBars API pack."""

from __future__ import annotations

import json
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "dist" / "DailyBars-Technical-API-Pack.zip"
MEMBERS = (
    "docs/API.md",
    "docs/API-FIELDS.md",
    "docs/API-USE-CASES.md",
    "postman/README.external.md",
    "postman/DailyBars.external.postman_collection.json",
    "postman/DailyBars.external.postman_environment.json",
)
INTERNAL_REFERENCES = re.compile(
    r"\b(?:eodhd|quova|marketindex|norgate|investogain)\b"
    r"|delisted australia|data_sources_checklist|australian-market-design",
    re.IGNORECASE,
)
ACCESS_HEADERS = {
    "CF-Access-Client-Id": "{{cfAccessClientId}}",
    "CF-Access-Client-Secret": "{{cfAccessClientSecret}}",
}


def build_pack() -> None:
    """Allow only client documentation and Postman files with blank secret values."""
    files = {}
    for name in MEMBERS:
        data = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
        if INTERNAL_REFERENCES.search(data.decode("utf-8")):
            raise ValueError(f"Internal reference in external pack member {name}")
        if name.endswith(".json"):
            parsed = json.loads(data)
            if name.endswith("environment.json"):
                secrets = {
                    row["key"]: row["value"]
                    for row in parsed["values"]
                    if row["type"] == "secret"
                }
                if secrets != {"cfAccessClientId": "", "cfAccessClientSecret": ""}:
                    raise ValueError(
                        "Only blank Cloudflare secret values belong in the export"
                    )
            elif name.endswith("collection.json"):
                if parsed.get("auth") != {"type": "noauth"}:
                    raise ValueError(
                        "The collection must use explicit Cloudflare headers"
                    )
                for item in parsed["item"]:
                    request = item["request"]
                    headers = {
                        header["key"]: header["value"] for header in request["header"]
                    }
                    if headers != ACCESS_HEADERS or request.get("auth"):
                        raise ValueError(f"Unexpected authentication on {item['name']}")
        files[name] = data

    PACK.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(PACK, "w") as archive:
        for name, data in files.items():
            entry = ZipInfo(name)
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(PACK) as archive:
        if archive.testzip() or archive.namelist() != list(MEMBERS):
            raise ValueError("The external pack failed ZIP verification")


if __name__ == "__main__":
    build_pack()
    print(PACK)
