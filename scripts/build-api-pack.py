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


def build_pack() -> None:
    """Allow only client documentation and Postman files with blank secret values."""
    files = {}
    for name in MEMBERS:
        data = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
        if INTERNAL_REFERENCES.search(data.decode("utf-8")):
            raise ValueError(f"Internal reference in external pack member {name}")
        if name.endswith(".json"):
            parsed = json.loads(data)
            if name.endswith("environment.json") and any(
                row["value"] for row in parsed["values"] if row["type"] == "secret"
            ):
                raise ValueError("The exported Postman environment has a secret value")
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
