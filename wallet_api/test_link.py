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
