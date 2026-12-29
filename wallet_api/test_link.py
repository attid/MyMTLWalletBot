import json
import time
from contextlib import nullcontext
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

import link

RID = "z" * 32


@pytest.fixture
def store(monkeypatch):
    state = Mock()
    state.get.return_value = json.dumps(
        {
            "state": "pending",
            "expires": time.time() + 60,
            "owner": 3,
            "available": {"1": {"address": "a"}},
        }
    )
    state.eval.return_value = True
    monkeypatch.setattr(link, "store", state)
    monkeypatch.setattr(link, "transaction", nullcontext)
    return state


def test_expired(store):
    store.get.return_value = json.dumps({"expires": time.time() - 1})
    with pytest.raises(HTTPException) as error:
        link.read(RID)
    assert error.value.status_code == 410


def test_denied(store):
    assert link.bot(link.Bot(rid=RID, owner=3, action="deny")) == {"state": "denied"}
    store.get.return_value = store.eval.call_args.args[-1]
    with pytest.raises(HTTPException) as error:
        link.bot(link.Bot(rid=RID, owner=3, action="approve", ids=["1"]))
    assert error.value.status_code == 409


def test_concurrent_change(store):
    store.eval.return_value = False
    with pytest.raises(HTTPException) as error:
        link.bot(link.Bot(rid=RID, owner=3, action="deny"))
    assert error.value.status_code == 409


@pytest.mark.parametrize("ids", [[], ["1", "1"]])
def test_empty_or_duplicates(store, ids):
    with pytest.raises(HTTPException) as error:
        link.bot(link.Bot(rid=RID, owner=3, action="approve", ids=ids))
    assert error.value.status_code == 422


def test_wallet_changed(store, monkeypatch):
    monkeypatch.setattr(link, "wallets", lambda *_: {"1": {"address": "different"}})
    with pytest.raises(HTTPException) as error:
        link.bot(link.Bot(rid=RID, owner=3, action="approve", ids=["1"]))
    assert error.value.status_code == 403
    store.eval.assert_not_called()


@pytest.mark.parametrize("permitted", [True, False])
@pytest.mark.parametrize("action", ["approve_payment", "approve_swap"])
def test_payment_requires_explicit_eligible_grant(
    store, monkeypatch, permitted, action
):
    record = json.loads(store.get.return_value)
    record["available"]["1"]["payment"] = permitted
    store.get.return_value = json.dumps(record)
    monkeypatch.setattr(link, "wallets", lambda *_: record["available"])
    request = link.Bot(rid=RID, owner=3, action=action, ids=["1"])
    if permitted:
        link.bot(request)
        assert json.loads(store.eval.call_args.args[-1])["payment"] is True
        assert json.loads(store.eval.call_args.args[-1])["swap"] is (
            action == "approve_swap"
        )
    else:
        with pytest.raises(HTTPException) as error:
            link.bot(request)
        assert error.value.status_code == 403
        store.eval.assert_not_called()


@pytest.mark.parametrize(
    "ids,allowed",
    [([], True), (["1"], True), (["2"], False), (["3"], False), (["1", "1"], False)],
)
def test_explicit_backup_subset(store, monkeypatch, ids, allowed):
    record = json.loads(store.get.return_value)
    record["available"] = {
        "1": {"backup": True},
        "2": {"backup": False},
        "3": {"backup": True},
    }
    store.get.return_value = json.dumps(record)
    monkeypatch.setattr(link, "wallets", lambda *_: record["available"])
    request = link.Bot(
        rid=RID, owner=3, action="approve", ids=["1", "2"], backup_ids=ids
    )
    if allowed:
        link.bot(request)
        assert json.loads(store.eval.call_args.args[-1])["backup_ids"] == ids
    else:
        with pytest.raises(HTTPException) as error:
            link.bot(request)
        assert error.value.status_code == 403
        store.eval.assert_not_called()


def test_device_and_count_reserved_only_after_approval(store, monkeypatch):
    record = json.loads(store.get.return_value)
    record["key"] = "public"
    store.get.return_value = json.dumps(record)
    monkeypatch.setattr(link, "wallets", lambda *_: record["available"])
    verifier = Mock()
    monkeypatch.setattr(link, "public", lambda _: verifier)
    body = link.Status(rid=RID, proof="A" * 86)
    assert "device" not in link.status(body)
    link.bot(link.Bot(rid=RID, owner=3, action="approve", ids=["1"]))
    store.get.return_value = store.eval.call_args.args[-1]
    approved = link.status(body)
    assert approved["count"] == 1
    assert len(approved["device"]) == 32
    assert link.status(body) == approved
    verifier.verify.side_effect = link.InvalidSignature()
    with pytest.raises(HTTPException) as error:
        link.status(body)
    assert error.value.status_code == 403


def test_watch_requires_separate_proof_and_consumes_approval(store, monkeypatch):
    record = json.loads(store.get.return_value)
    record["available"]["2"] = {"address": "other"}
    record["key"] = "public"
    store.get.return_value = json.dumps(record)
    monkeypatch.setattr(link, "wallets", lambda *_: record["available"])
    verifier = Mock()
    monkeypatch.setattr(link, "public", lambda _: verifier)
    body = link.Status(rid=RID, proof="A" * 86, watch=True)
    assert "addresses" not in link.status(body)
    link.bot(link.Bot(rid=RID, owner=3, action="approve", ids=["1"]))
    store.get.return_value = store.eval.call_args.args[-1]
    verifier.verify.side_effect = link.InvalidSignature()
    with pytest.raises(HTTPException) as denied:
        link.status(body)
    assert denied.value.status_code == 403
    verifier.verify.side_effect = None
    assert link.status(body) == {"addresses": ["a"]}
    assert (
        verifier.verify.call_args.args[1] == f"mtl-{link.NETWORK}.watch.{RID}".encode()
    )
    store.get.return_value = store.eval.call_args.args[-1]
    with pytest.raises(HTTPException) as replay:
        link.status(body)
    assert replay.value.status_code == 409


def test_local_copy_is_single_use_and_never_a_grant(store, monkeypatch):
    monkeypatch.setattr(link, "MAINNET", True)
    monkeypatch.setattr(link, "operations_enabled", lambda: True)
    verifier = Mock()
    monkeypatch.setattr(link, "public", lambda _: verifier)
    target = {"address": "G" + "A" * 55, "recipient": "A" * 563}
    store.get.return_value = json.dumps(
        {
            "state": "copy",
            "key": "public",
            "target": target,
            "expires": time.time() + 60,
        }
    )
    status = link.Status(rid=RID, proof="A" * 86)
    assert link.status(status) == {"state": "pending"}

    def send(action, ids=None):
        return link.bot(link.Bot(rid=RID, owner=3, action=action, ids=ids or []))

    with pytest.raises(HTTPException):
        send("open")
    assert send("copy_open") == target
    assert send("copy_send", ["A" * 512]) == {"state": "sealed"}
    store.get.return_value = store.eval.call_args.args[-1]
    verifier.verify.side_effect = link.InvalidSignature()
    with pytest.raises(HTTPException):
        link.status(status)
    verifier.verify.side_effect = None
    assert link.status(status) == {"ciphertext": "A" * 512}
    store.get.return_value = store.eval.call_args.args[-1]
    with pytest.raises(HTTPException):
        link.status(status)
