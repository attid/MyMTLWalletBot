"""Mainnet is opt-in and restricted to device grants, even over mTLS."""

from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app
import link
import registry
import sessions
import web_origin


@pytest.fixture
def mainnet(monkeypatch):
    origin = "https://app.eurmtl.me"
    for module in (app, web_origin):
        monkeypatch.setattr(module, "ORIGIN", origin)
        monkeypatch.setattr(module, "RP_ID", "app.eurmtl.me")
        monkeypatch.setattr(module, "HOST", "app.eurmtl.me")
    for module in (link, registry, sessions):
        monkeypatch.setattr(module, "MAINNET", True)
        monkeypatch.setattr(module, "NETWORK", "mainnet")
    monkeypatch.setenv("WALLET_MAINNET_READONLY", "1")
    monkeypatch.setenv("WALLET_LINKING", "1")
    monkeypatch.setattr(app.ssl, "create_default_context", Mock())
    return origin


def test_mainnet_rejects_test_mode_and_signers(mainnet, monkeypatch):
    with pytest.raises(ValueError):
        app.create_app("testnet")
    monkeypatch.setenv("TESTNET_SIGNER", "configured")
    with pytest.raises(ValueError):
        app.create_app("mainnet")
    monkeypatch.delenv("TESTNET_SIGNER")
    monkeypatch.delenv("WALLET_MAINNET_READONLY")
    with pytest.raises(ValueError):
        app.create_app("mainnet")


def test_mainnet_public_routes(mainnet):
    api = app.create_app("mainnet")
    client = TestClient(api, base_url=mainnet)
    assert client.get("/v1/capabilities").json() == {
        "network": "mainnet",
        "origin": mainnet,
        "rpId": "app.eurmtl.me",
        "linking": True,
        "signing": False,
    }
    paths = {route.path for route in api.routes}
    assert {
        "/v1/link/start",
        "/v1/session/finish",
        "/v1/wallets",
        "/v1/devices/finish",
    } <= paths
    assert not any(
        path.startswith(("/v1/sign/", "/v1/backups/", "/v1/inbox/")) for path in paths
    )
    assert (
        client.post(
            "/v1/link/start",
            json={},
            headers={"Origin": mainnet, "X-MTL-Client": "testnet"},
        ).status_code
        == 403
    )


@pytest.mark.parametrize(
    "action",
    [
        "approve_swap",
        "approve_payment",
        "approve_inbox",
        "request_status",
        "cancel_request",
    ],
)
def test_mainnet_mtls_rejects_extra_rights(mainnet, action):
    with pytest.raises(HTTPException) as error:
        link.bot(link.Bot(action=action, owner=123, rid="r" * 32, ids=["1"]))
    assert error.value.status_code == 403


def test_mainnet_disables_private_features(mainnet):
    cur = Mock()
    cur.fetchall.return_value = [(1, "G" + "A" * 55, 0, 10), (2, "G" + "B" * 55, 1, 0)]
    for wallet in registry.wallets(cur, 123).values():
        assert not any(wallet[right] for right in ("inbox", "payment", "backup"))
    assert sessions.capabilities("G" + "A" * 55, 0, 10, "inbox", 1) == ["view"]
    assert sessions.capabilities("G" + "B" * 55, 1, 0, "pay_swap", 1) == ["view"]


def test_separate_start_limits(mainnet, monkeypatch):
    from collections import Counter

    counts = Counter()

    def incr(key):
        counts[key] += 1
        return counts[key]

    monkeypatch.setattr(link, "store", Mock(incr=incr))
    monkeypatch.setattr(link.time, "time", lambda: 123)
    for _ in range(10):
        link.limit_start("2001:db8::1")
    with pytest.raises(HTTPException) as denied:
        link.limit_start("2001:db8::2")
    assert denied.value.status_code == 429
    link.limit_start("192.0.2.1")
    assert counts["rate:2"] == 11


def test_mainnet_operations_require_explicit_config_and_grant(mainnet, monkeypatch):
    from stellar_sdk import Keypair

    address = Keypair.random().public_key
    assert registry.signer_addresses() == ()
    monkeypatch.setenv("WALLET_MAINNET_READONLY", "0")
    assert registry.signer_addresses() is None
    for pin in (0, 1, 2, 10):
        assert sessions.capabilities(address, 0, pin, "inbox", 0) == ["view", "inbox"]
    paths = {route.path for route in app.create_app("mainnet").routes}
    assert {"/v1/sign/confirm", "/v1/inbox/reply"} <= paths
    assert not any("/backups/" in p for p in paths)
    assert sessions.capabilities(address, 1, 0, "pay_swap", 0) == [
        "view",
        "payment",
        "swap",
    ]
    for free, pin, permission in [
        (1, 0, "view"),
        (0, 0, "payment"),
        (1, 1, "payment"),
        (0, 10, "pay_swap"),
    ]:
        assert sessions.capabilities(address, free, pin, permission, 1) == ["view"]
    assert sessions.capabilities(address, 0, 10, "inbox", 1) == ["view", "inbox"]


@pytest.mark.parametrize("permission", ["payment", "pay_swap", "inbox"])
def test_mixed_rights_reject_ineligible_wallet(mainnet, monkeypatch, permission):
    from contextlib import nullcontext

    monkeypatch.setenv("WALLET_MAINNET_READONLY", "0")
    wallets = {"1": {"payment": False, "inbox": False}}
    monkeypatch.setattr(
        link,
        "read",
        lambda _: ("", {"state": "pending", "owner": 123, "available": wallets}),
    )
    monkeypatch.setattr(link, "transaction", nullcontext)
    monkeypatch.setattr(link, "wallets", lambda *_: wallets)
    with pytest.raises(HTTPException) as denied:
        link.bot(
            link.Bot(
                action="approve",
                owner=123,
                rid="a" * 32,
                ids=["1"],
                permissions={"1": permission},
            )
        )
    assert denied.value.status_code == 403


def test_mainnet_selection_uses_live_wallet_type_and_limit(mainnet, monkeypatch):
    from stellar_sdk import Keypair

    monkeypatch.setenv("WALLET_MAINNET_READONLY", "0")
    cur = Mock()
    rows = [
        (i, Keypair.random().public_key, free, pin)
        for i, (free, pin) in enumerate([(1, 0), (1, 0), (0, 1), (0, 2), (0, 10)])
    ]
    cur.fetchall.return_value = rows
    wallets = registry.wallets(cur, 123)
    assert [key for key, row in wallets.items() if row["payment"]] == ["0", "1"]
    assert [key for key, row in wallets.items() if row["inbox"]] == ["2", "3", "4"]
    assert not any(row["backup"] for row in wallets.values())
    cur.fetchall.return_value = rows + [
        (i, Keypair.random().public_key, 1, 0) for i in (6, 7)
    ]
    assert not any(row["payment"] for row in registry.wallets(cur, 123).values())
