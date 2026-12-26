import base64
import hashlib
import json
from contextlib import nullcontext
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from fastapi import FastAPI
from fastapi.testclient import TestClient

import sessions

DEVICE = "a" * 32
SECRET = "x" * 43
SESSION = "session:" + hashlib.sha256(SECRET.encode()).hexdigest()


def encode(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


@pytest.fixture
def fixture(monkeypatch):
    key = ec.generate_private_key(ec.SECP256R1())
    public = encode(
        key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
    )
    entries = {SESSION: json.dumps([DEVICE, 123, 1])}
    store = Mock()
    store.get = entries.get
    store.set = lambda k, v, ex: entries.update({k: v})
    store.getdel = lambda k: entries.pop(k, None)
    store.ttl.return_value = 800
    store.incr.return_value = 1
    cur = Mock()
    cur.fetchone.return_value = (123, 1, public, "YQ", "YQ", 0)
    cur.fetchall.return_value = []
    monkeypatch.setattr(sessions, "transaction", lambda: nullcontext(cur))
    app = FastAPI()
    sessions.install(app, store)
    client = TestClient(app, base_url="https://localhost:8443")
    client.cookies.set(sessions.COOKIE, SECRET)

    def sign(action, nonce):
        message = f"mtl-testnet.{action}.{DEVICE}.{nonce}".encode()
        r, s = decode_dss_signature(key.sign(message, ec.ECDSA(hashes.SHA256())))
        return encode(r.to_bytes(32) + s.to_bytes(32))

    return client, entries, cur, sign


def test_expired_cookie(fixture):
    client, entries, _, _ = fixture
    entries.clear()
    assert (
        client.post("/v1/session/challenge", json={"action": "wallets"}).status_code
        == 401
    )
    assert client.get("/v1/wallets").status_code == 401


@pytest.mark.parametrize(
    "failure", ["wrong-purpose", "wrong-signature", "revoked", "epoch", "replay"]
)
def test_one_time_device_proof(fixture, failure):
    client, _, cur, sign = fixture
    action = "logout" if failure == "wrong-purpose" else "wallets"
    nonce = client.post("/v1/session/challenge", json={"action": action}).json()[
        "nonce"
    ]
    headers = {
        "X-MTL-Nonce": nonce,
        "X-MTL-Proof": sign("login" if failure == "wrong-signature" else action, nonce),
    }
    if failure == "revoked":
        cur.fetchone.return_value = None
    if failure == "epoch":
        cur.fetchone.return_value = (123, 2, "", "", "", 0)
    if failure == "replay":
        assert client.get("/v1/wallets", headers=headers).status_code == 200
    assert client.get("/v1/wallets", headers=headers).status_code == (
        401 if failure in ["epoch", "revoked"] else 403
    )


def test_invalid_assertion_consumes_login(fixture):
    client, _, _, sign = fixture
    challenge = client.post("/v1/session/start", json={"device": DEVICE}).json()[
        "challenge"
    ]
    data = {
        "device": DEVICE,
        "challenge": challenge,
        "proof": sign("login", challenge),
        "credential": {},
    }
    assert client.post("/v1/session/finish", json=data).status_code == 403
    assert client.post("/v1/session/finish", json=data).status_code == 410


@pytest.mark.parametrize(
    "case", ["revoked", "wrong-address", "no-grant", "wrong-purpose", "changed-reply"]
)
def test_inbox_reply_needs_live_grant_and_bound_proof(fixture, monkeypatch, case):
    import inbox

    client, entries, cur, sign = fixture
    monkeypatch.setattr(inbox, "transaction", lambda: nullcontext(cur))
    rid = "z" * 32
    entries[inbox.prefix(123) + rid] = json.dumps({"wallet": 7, "source": "expected"})
    cur.fetchall.return_value = (
        []
        if case == "no-grant"
        else [(7, "other" if case == "wrong-address" else "expected")]
    )
    if case == "revoked":
        cur.fetchone.side_effect = [(1,), None]
    action = "inbox" if case == "wrong-purpose" else "reply"
    nonce = client.post("/v1/session/challenge", json={"action": action}).json()[
        "nonce"
    ]
    digest = hashlib.sha256(b"original").hexdigest()
    headers = {
        "X-MTL-Nonce": nonce,
        "X-MTL-Proof": sign(action, f"{nonce}.{rid}.{digest}"),
    }
    verify = Mock()
    monkeypatch.setattr(inbox, "verify", verify)
    reply = client.post(
        "/v1/inbox/reply",
        headers=headers,
        json={
            "requestId": rid,
            "signedXdr": "tampered" if case == "changed-reply" else "original",
        },
    )
    assert reply.status_code == (401 if case == "revoked" else 403)
    verify.assert_not_called()
