from contextlib import nullcontext
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import containers


@pytest.mark.parametrize("mode", ["local", "remote", "revoked", "changed", "expired"])
def test_container_authorization(monkeypatch, mode):
    app = FastAPI()
    entries = {}
    store = Mock()
    store.set = lambda k, v, ex: entries.update({k: v})
    store.getdel = lambda k: entries.pop(k, None)
    cur = Mock()
    cur.fetchone.return_value = None if mode == "expired" else ("encrypted", mode)
    monkeypatch.setattr(containers, "transaction", lambda: nullcontext(cur))
    monkeypatch.setattr(containers, "owner_epoch", Mock())
    monkeypatch.setattr(
        containers,
        "identity",
        Mock(
            return_value=(42, 2 if mode == "revoked" else 1, "public", "cred", "key", 1)
        ),
    )
    monkeypatch.setattr(
        containers,
        "access",
        Mock(side_effect=[[1, "G", 1], [1, "G", 2 if mode == "changed" else 1]]),
    )
    verify = Mock()
    monkeypatch.setattr(containers, "verify_user", verify)
    containers.install(
        app,
        store,
        lambda req: ("session", ("device", 42, 1)),
        lambda *args: ("session", "device", 42),
    )
    client = TestClient(app)
    params = {
        "action": "fetch",
        "grant": "a" * 64,
        "digest": "b" * 64,
        "recipient": "c" * 563,
    }
    challenge = client.post("/v1/container/options", json=params).json()["challenge"]

    def finish():
        return client.post(
            "/v1/container/finish", json={"challenge": challenge, "credential": {}}
        )

    r = finish()
    assert finish().status_code == 410
    if mode in ("changed", "revoked"):
        assert r.status_code == 403
        return
    verify.assert_called_once()
    if mode == "expired":
        assert r.status_code == 404
        return
    assert r.json() == {"ciphertext": "encrypted", "mode": mode}
    assert ("delete from wallet_containers" in str(cur.execute.call_args)) == (
        mode == "local"
    )
