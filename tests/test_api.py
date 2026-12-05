from datetime import date

from fastapi.testclient import TestClient

from asx_data_feed.api import create_app
from asx_data_feed.config import Settings
from asx_data_feed.db import Database
from asx_data_feed.providers.simulated import SimulatedProvider

TOKEN = "test-token-that-is-long-enough-for-validation"


def _settings(path):
    return Settings(
        api_token=TOKEN,
        database_path=path,
        provider="simulated",
        symbols=("BHP.AU",),
        host="127.0.0.1",
        port=8000,
        log_level="INFO",
        eodhd_api_token=None,
        eodhd_base_url="https://eodhd.com/api",
    )


def test_authenticated_read_only_api(tmp_path):
    settings = _settings(tmp_path / "test.db")
    database = Database(settings.database_path)
    database.initialize()
    database.upsert_bars(
        SimulatedProvider().fetch_eod("BHP.AU", date(2014, 1, 1), date(2025, 1, 3))
    )
    client = TestClient(create_app(settings))
    assert client.get("/health").status_code == 200
    assert client.get("/v1/symbols").status_code == 401
    headers = {"Authorization": f"Bearer {TOKEN}"}
    symbols = client.get("/v1/symbols", headers=headers)
    assert symbols.status_code == 200
    assert symbols.json()["items"][0]["symbol"] == "BHP.AU"
    latest = client.get("/v1/prices/BHP.AU/latest", headers=headers)
    assert latest.status_code == 200
    assert latest.json()["trading_date"] == "2025-01-03"
    returns = client.get("/v1/returns/BHP.AU", headers=headers)
    assert returns.status_code == 200
    assert [item["years"] for item in returns.json()["periods"]] == [3, 5, 10]
    payload = returns.json()
    assert all(item["available"] for item in payload["periods"])
    assert payload["latest_quote"] == latest.json()
    assert payload["latest_close"] == latest.json()["close"]
    assert payload["latest_price_ingested_at"] == latest.json()["ingested_at"]
    assert payload["symbol_updated_at"] == latest.json()["ingested_at"]
    assert payload["latest_price_age_days"] == (date.today() - date(2025, 1, 3)).days
    assert payload["exchange"] == "AU"
    assert payload["active"] is True
    assert "history" not in payload
    dividends = payload["dividends"]
    assert dividends["past"]
    assert all(item["amount_per_share"] > 0 for item in dividends["past"])
    expected = dividends["expected"]
    assert expected["source"] == "simulated"
    assert expected["items"]
    assert all(
        date.today().isoformat() < item["date"] <= expected["through"]
        for item in expected["items"]
    )

    with_history = client.get(
        "/v1/returns/bhp.au", params={"start": "2025-01-02"}, headers=headers
    ).json()
    assert with_history["periods"] == payload["periods"]
    assert with_history["history"]["count"] == 2
    assert [bar["trading_date"] for bar in with_history["history"]["items"]] == [
        "2025-01-02",
        "2025-01-03",
    ]
    assert with_history["history"]["items"][-1] == latest.json()

    empty_history = client.get(
        "/v1/returns/BHP.AU", params={"start": "2025-01-04"}, headers=headers
    ).json()
    assert empty_history["latest_quote"] == latest.json()
    assert empty_history["history"]["items"] == []
    for invalid in ("bad-date", "9999-01-01"):
        assert (
            client.get(
                "/v1/returns/BHP.AU", params={"start": invalid}, headers=headers
            ).status_code
            == 422
        )
    assert client.post("/v1/symbols", headers=headers).status_code == 405


def test_history_validation_and_not_found(tmp_path):
    client = TestClient(create_app(_settings(tmp_path / "empty.db")))
    headers = {"Authorization": f"Bearer {TOKEN}"}
    assert client.get("/v1/prices/NOPE.AU/latest", headers=headers).status_code == 404
    response = client.get(
        "/v1/prices/BHP.AU/history?start=2025-01-02&end=2025-01-01", headers=headers
    )
    assert response.status_code == 422


def test_cloudflare_access_uses_signed_application_identity(tmp_path, monkeypatch):
    from dataclasses import replace
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    issuer = "https://dailybars-test.cloudflareaccess.com"
    audience = "a" * 64
    dashboard_audience = "b" * 64
    settings = replace(
        _settings(tmp_path / "access.db"),
        cloudflare_access_issuer=issuer,
        cloudflare_access_audience=audience,
        cloudflare_dashboard_audience=dashboard_audience,
    )
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(
        jwt.PyJWKClient,
        "get_signing_key_from_jwt",
        lambda self, token: SimpleNamespace(key=private_key.public_key()),
    )
    expires = datetime.now(UTC) + timedelta(minutes=1)
    claims = {"iss": issuer, "aud": [audience], "exp": expires}
    client = TestClient(create_app(settings))
    endpoint = "/v1/symbols"

    def request(payload, signing_key=private_key):
        assertion = jwt.encode(payload, signing_key, algorithm="RS256")
        return client.get(endpoint, headers={"Cf-Access-Jwt-Assertion": assertion})

    assert request(claims).status_code == 200
    assert request({**claims, "aud": ["other-app"]}).status_code == 401
    assert (
        request({**claims, "iss": "https://other.cloudflareaccess.com"}).status_code
        == 401
    )
    assert request({**claims, "exp": expires - timedelta(minutes=2)}).status_code == 401
    assert (
        request(
            claims, rsa.generate_private_key(public_exponent=65537, key_size=2048)
        ).status_code
        == 401
    )
    assert (
        client.get(endpoint, headers={"Cf-Access-Client-Id": "unverified"}).status_code
        == 401
    )
    assert (
        client.get(endpoint, headers={"Authorization": f"Bearer {TOKEN}"}).status_code
        == 200
    )

    def request_dashboard(payload):
        assertion = jwt.encode(payload, private_key, algorithm="RS256")
        return client.get("/dashboard", headers={"Cf-Access-Jwt-Assertion": assertion})

    browser_claims = {
        **claims,
        "aud": [dashboard_audience],
        "email": "operator@example.com",
    }
    assert request_dashboard(browser_claims).status_code == 200
    assert request_dashboard({**browser_claims, "email": ""}).status_code == 404
    assert request_dashboard({**browser_claims, "aud": [audience]}).status_code == 404
    assert request(browser_claims).status_code == 401
    assert client.get("/dashboard").status_code == 404
