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
