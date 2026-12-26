import json
import time
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from stellar_sdk import Keypair, Network, TransactionEnvelope

import dispatch
import inbox


@pytest.fixture
def payment():
    k = Keypair.random()
    body = inbox.Payment(
        owner=1,
        source=k.public_key,
        destination=Keypair.random().public_key,
        amount="0.125",
    )
    tx = inbox.build(body, 123)
    item = {
        "source": k.public_key,
        "network": "testnet",
        "purpose": "payment",
        "txHash": tx.hash_hex(),
        "unsignedXdr": tx.to_xdr(),
        "state": "pending",
        "expires": tx.transaction.preconditions.time_bounds.max_time,
        "slot": "slot",
    }
    return k, body, tx, item


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "destination",
        "amount",
        "wrong-key",
        "public",
        "extra",
        "unsigned",
        "trailing",
        "invalid",
    ],
)
def test_exact_envelope(payment, case):
    k, body, tx, item = payment
    if case == "destination":
        body.destination = Keypair.random().public_key
        tx = inbox.build(body, 123)
    if case == "amount":
        body.amount = "2"
        tx = inbox.build(body, 123)
    if case == "public":
        tx = TransactionEnvelope.from_xdr(
            tx.to_xdr(), Network.PUBLIC_NETWORK_PASSPHRASE
        )
    if case != "unsigned":
        tx.sign(Keypair.random() if case == "wrong-key" else k)
    if case == "extra":
        tx.sign(Keypair.random())
    raw = tx.to_xdr()
    if case == "valid":
        inbox.verify(item, raw)
        return
    with pytest.raises(HTTPException) as error:
        inbox.verify(
            item,
            "bad"
            if case == "invalid"
            else raw + ("AAAA" if case == "trailing" else ""),
        )
    assert error.value.status_code == 422


@pytest.mark.parametrize("case", ["expired", "cancelled", "queued", "race"])
def test_refuse_stale(payment, case):
    _, _, _, item = payment
    store = Mock()
    store.eval.return_value = 0
    if case == "expired":
        item["expires"] = int(time.time()) - 1
    elif case != "race":
        item["state"] = case
    with pytest.raises(HTTPException) as error:
        inbox.transition(store, "key", json.dumps(item), item, "signed")
    assert error.value.status_code == (410 if case == "expired" else 409)
    assert store.eval.call_count == int(case == "race")


@pytest.mark.parametrize(
    "case", ["sent", "unknown", "rejected", "expired", "mismatch", "duplicate"]
)
def test_dispatch_once(payment, monkeypatch, case):
    k, _, tx, item = payment
    tx.sign(k)
    item["state"] = "queued"
    if case == "expired":
        item["expires"] = 0
    store = Mock()
    store.get.return_value = json.dumps(item)
    store.eval.return_value = case != "duplicate"
    post = Mock()
    monkeypatch.setattr(dispatch.httpx, "post", post)
    post.return_value.status_code = 400 if case == "rejected" else 200
    post.return_value.json.return_value = {
        "successful": True,
        "hash": "wrong" if case == "mismatch" else item["txHash"],
    }
    if case == "unknown":
        post.side_effect = dispatch.httpx.ReadTimeout("timeout")
    dispatch.deliver(store, "key", tx.to_xdr())
    if case == "duplicate":
        post.assert_not_called()
        store.set.assert_not_called()
        return
    saved = store.set.call_args.args[1]
    assert json.loads(saved)["state"] == {
        "expired": "rejected",
        "mismatch": "unknown",
    }.get(case, case)
    store.get.return_value = saved
    dispatch.deliver(store, "key", tx.to_xdr())
    assert post.call_count == int(case != "expired")
