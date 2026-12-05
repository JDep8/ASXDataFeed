"""Load and validate local service configuration without logging secrets."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(path: Path = Path(".env")) -> None:
    """Load a minimal .env file without overriding process environment values."""
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True, slots=True)
class Settings:
    """Typed runtime settings loaded from the process environment and local file."""

    api_token: str
    database_path: Path
    provider: str
    symbols: tuple[str, ...]
    host: str
    port: int
    log_level: str
    eodhd_api_token: str | None
    eodhd_base_url: str
    cloudflare_access_issuer: str = ""
    cloudflare_access_audience: str = ""
    quova_api_key: str = ""
    quova_monthly_credits: int = 2000
    managed_ingestion: bool = False
    cloudflare_dashboard_audience: str = ""
    asx_reference_automation: bool = False

    @classmethod
    def from_env(cls, *, load_dotenv: bool = True) -> Settings:
        if load_dotenv:
            _load_dotenv()
        symbols = tuple(
            symbol.strip().upper()
            for symbol in os.getenv("ASX_SYMBOLS", "BHP.AU,CBA.AU,CSL.AU").split(",")
            if symbol.strip()
        )
        provider = os.getenv("ASX_PROVIDER", "simulated").lower()
        if provider not in {"simulated", "eodhd"}:
            raise ValueError("ASX_PROVIDER must be 'simulated' or 'eodhd'")
        return cls(
            api_token=os.getenv("ASX_API_TOKEN", ""),
            database_path=Path(os.getenv("ASX_DATABASE_PATH", "data/asx_data_feed.db")),
            provider=provider,
            symbols=symbols,
            host=os.getenv("ASX_HOST", "127.0.0.1"),
            port=int(os.getenv("ASX_PORT", "8000")),
            log_level=os.getenv("ASX_LOG_LEVEL", "INFO").upper(),
            quova_api_key=os.getenv("QUOVA_API_KEY", ""),
            quova_monthly_credits=int(os.getenv("QUOVA_MONTHLY_CREDITS", "2000")),
            managed_ingestion=os.getenv("ASX_MANAGED_INGESTION", "false").lower()
            == "true",
            asx_reference_automation=os.getenv(
                "ASX_REFERENCE_AUTOMATION", "false"
            ).lower()
            == "true",
            cloudflare_access_issuer=os.getenv(
                "ASX_CLOUDFLARE_ACCESS_ISSUER", ""
            ).rstrip("/"),
            cloudflare_dashboard_audience=os.getenv(
                "ASX_CLOUDFLARE_DASHBOARD_AUDIENCE", ""
            ),
            cloudflare_access_audience=os.getenv("ASX_CLOUDFLARE_ACCESS_AUDIENCE", ""),
            eodhd_api_token=os.getenv("EODHD_API_TOKEN") or None,
            eodhd_base_url=os.getenv("EODHD_BASE_URL", "https://eodhd.com/api").rstrip(
                "/"
            ),
        )

    def validate_api(self) -> None:
        if len(self.api_token) < 24:
            raise ValueError("ASX_API_TOKEN must be set to at least 24 characters")

        if (self.cloudflare_access_issuer or self.cloudflare_access_audience) and not (
            re.fullmatch(
                r"https://[a-z0-9-]+\.cloudflareaccess\.com",
                self.cloudflare_access_issuer,
            )
            and re.fullmatch(r"[a-f0-9]{64}", self.cloudflare_access_audience)
        ):
            raise ValueError(
                "Configure a Cloudflare Access team issuer and application AUD tag"
            )

        if self.cloudflare_dashboard_audience and (
            not self.cloudflare_access_issuer
            or not re.fullmatch(r"[a-f0-9]{64}", self.cloudflare_dashboard_audience)
            or self.cloudflare_dashboard_audience == self.cloudflare_access_audience
        ):
            raise ValueError(
                "Configure a distinct Cloudflare Access application AUD for the dashboard"
            )

    def validate_provider(self) -> None:
        if self.provider == "eodhd" and not self.eodhd_api_token:
            raise ValueError("EODHD_API_TOKEN is required when ASX_PROVIDER=eodhd")
