import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

import diagnostics as diag


def test_private_data_never_logged(caplog):
    api = FastAPI()
    diag.install(api, "wallet-api")
    secret = "private-canary"

    @api.post("/start")
    def start():
        diag.event("link.created", rid=secret)
        raise ValueError(secret)

    with caplog.at_level(logging.DEBUG, logger="wallet"):
        client = TestClient(api, raise_server_exceptions=False)
        assert (
            client.post(
                "/start?code=" + secret,
                json={"password": secret},
                headers={"cookie": secret, "x-wallet-trace": secret},
            ).status_code
            == 500
        )
        assert client.get("/" + secret).status_code == 404
    logs = caplog.text
    assert secret not in logs
    assert "request.start" in logs and "link.created" in logs
    assert "ValueError" in logs and "route=/start status=500" in logs
    assert "route=unknown status=404" in logs


def test_internal_trace(caplog):
    api = FastAPI()
    diag.install(api, "device")
    with caplog.at_level(logging.WARNING, logger="wallet"):
        TestClient(api).get("/", headers={"x-wallet-trace": "1234567890abcdef"})
    assert "trace=1234567890abcdef" in caplog.text
    assert "request.start" not in caplog.text


def test_relay_trace_and_redis_redaction(caplog, monkeypatch):
    api = FastAPI()
    diag.install(api, "wallet-api")
    internal = FastAPI()
    diag.install(internal, "device")

    @internal.get("/internal")
    def read():
        return {"trace": diag.trace.get()}

    @api.get("/public")
    def relay():
        return (
            TestClient(internal)
            .get("/internal", headers={"x-wallet-trace": diag.trace.get()})
            .json()
        )

    with caplog.at_level(logging.DEBUG, logger="wallet"):
        result = TestClient(api).get("/public").json()
        assert len(result["trace"]) == 16
        assert caplog.text.count("trace=" + result["trace"]) >= 4
        monkeypatch.setattr(
            diag.redis.Redis, "execute_command", lambda *args, **kwargs: "private-value"
        )
        assert diag.Redis().get("private-key") == "private-value"
        assert "redis=GET" in caplog.text and "private-" not in caplog.text
