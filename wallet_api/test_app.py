import pytest
from fastapi.testclient import TestClient

from app import ORIGIN, app, create_app

client = TestClient(app, base_url=ORIGIN)


@pytest.mark.parametrize("value", ["", "public", "mainnet", "TESTNET"])
def test_fail_closed(value):
    with pytest.raises(ValueError):
        create_app(value)


def test_public_contract():
    assert client.get("/v1/health").json() == {"network": "testnet", "status": "ok"}
    assert client.get("/v1/capabilities").json() == {
        "network": "testnet",
        "linking": False,
        "signing": False,
    }


@pytest.mark.parametrize(
    "path", ["/docs", "/openapi.json", "/v1/wallets", "/v1/sign/prepare"]
)
def test_no_other_routes(path):
    response = client.get(path)
    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"


def test_no_writes_or_foreign_origin():
    assert client.post("/v1/sign/confirm").status_code == 405
    for header in ("Origin", "Host"):
        response = client.get("/v1/health", headers={header: "untrusted.invalid"})
        assert response.status_code == 403
        assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize(
    "origin,rp",
    [
        ("http://wallet.example", None),
        ("https://wallet.example/", None),
        ("https://wallet.example?override", None),
        ("https://user@wallet.example", None),
        ("https://wallet.example", "example"),
        ("https://wallet.example", "localhost"),
        ("https://wallet.example:443", None),
        ("https://wallet.example:70000", None),
    ],
)
def test_invalid_deployment(origin, rp):
    from web_origin import validate

    with pytest.raises(ValueError):
        validate(origin, rp)


def test_custom_deployment(monkeypatch):
    import app as gateway
    from web_origin import validate

    origin, rp = validate("https://testnet.example:8443")
    monkeypatch.setattr(gateway, "ORIGIN", origin)
    monkeypatch.setattr(gateway, "HOST", "testnet.example:8443")
    monkeypatch.setattr(gateway, "RP_ID", rp)
    monkeypatch.setenv("WALLET_LINKING", "1")
    from unittest.mock import Mock

    monkeypatch.setattr(gateway.ssl, "create_default_context", Mock())
    custom = TestClient(create_app("testnet"), base_url=origin)
    caps = custom.get("/v1/capabilities").json()
    assert caps["origin"] == origin and caps["rpId"] == "testnet.example"
    assert custom.get("/v1/health", headers={"Origin": ORIGIN}).status_code == 403
    assert (
        custom.get("/v1/health", headers={"Host": "localhost:8443"}).status_code == 403
    )
