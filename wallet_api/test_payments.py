import time
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from stellar_sdk import (
    Account,
    Asset,
    Keypair,
    Network,
    TransactionBuilder,
    TransactionEnvelope,
)

import payments

KEY = Keypair.random()
SOURCE = KEY.public_key
TO = Keypair.random().public_key
TOKEN = Asset("DEMO", TO)


def envelope(case="valid"):
    builder = TransactionBuilder(
        Account(SOURCE, 7), payments.NETWORK, 200 if case == "fee" else 100
    )
    builder.add_time_bounds(0, int(time.time()) + (-1 if case == "expired" else 120))
    builder.append_payment_op(
        SOURCE if case == "self" else TO,
        Asset.native() if case == "native" else TOKEN,
        "1",
        source=SOURCE if case == "op-source" else None,
    )
    if case == "multi":
        builder.append_payment_op(TO, TOKEN, "1")
    builder.add_text_memo("a\nb" if case == "memo" else "DEMO")
    tx = builder.build()
    if case == "signed":
        tx.sign(KEY)
    return tx


@pytest.mark.parametrize(
    "case",
    [
        "fee",
        "expired",
        "self",
        "native",
        "multi",
        "op-source",
        "memo",
        "signed",
        "wrong-source",
        "trailing",
        "malformed",
    ],
)
def test_denied(case):
    raw = envelope(case).to_xdr()
    if case == "trailing":
        raw += "AAAA"
    if case == "malformed":
        raw = "invalid"
    with pytest.raises(HTTPException) as error:
        payments.canonical(raw, (TO if case == "wrong-source" else SOURCE,))
    assert error.value.status_code == 422
    if case == "native":
        assert error.value.detail == "free_xlm"


def test_network():
    tx = payments.canonical(envelope().to_xdr(), (SOURCE,))
    tx.sign(KEY)
    signature = tx.signatures[0].signature
    KEY.verify(tx.hash(), signature)
    public = TransactionEnvelope.from_xdr(
        tx.to_xdr(), Network.PUBLIC_NETWORK_PASSPHRASE
    )
    from stellar_sdk.exceptions import BadSignatureError

    with pytest.raises(BadSignatureError):
        KEY.verify(public.hash(), signature)


@pytest.mark.parametrize(
    "case", ["valid", "sequence", "issuer", "unauthorized", "liabilities", "offline"]
)
def test_ledger(case, monkeypatch):
    response = Mock()
    response.json.return_value = {
        "account_id": SOURCE,
        "sequence": "9" if case == "sequence" else "7",
        "balances": [
            {
                "asset_code": "DEMO",
                "asset_issuer": SOURCE if case == "issuer" else TO,
                "balance": "2",
                "selling_liabilities": "2" if case == "liabilities" else "0",
                "is_authorized": case != "unauthorized",
            }
        ],
    }
    if case == "offline":
        response.raise_for_status.side_effect = payments.httpx.ConnectError("offline")
    monkeypatch.setattr(payments.httpx, "get", Mock(return_value=response))
    if case == "valid":
        payments.check_ledger(envelope(), SOURCE)
    else:
        with pytest.raises(HTTPException) as error:
            payments.check_ledger(envelope(), SOURCE)
        assert error.value.status_code == {"sequence": 409, "offline": 503}.get(
            case, 403
        )


def test_signer_isolation(tmp_path, monkeypatch):
    from registry import signer_addresses

    other = Keypair.random()
    monkeypatch.setenv("TESTNET_SIGNER", SOURCE + "," + other.public_key)
    sources = signer_addresses()
    (tmp_path / "seed").write_text(KEY.secret)
    assert payments.load_signer(SOURCE, (SOURCE,), tmp_path).public_key == SOURCE
    with pytest.raises(HTTPException) as missing:
        payments.load_signer(SOURCE, sources, tmp_path)
    assert missing.value.status_code == 503
    (tmp_path / SOURCE).write_text(other.secret)
    with pytest.raises(HTTPException) as mismatch:
        payments.load_signer(SOURCE, sources, tmp_path)
    assert mismatch.value.status_code == 403
    for key in (KEY, other):
        (tmp_path / key.public_key).write_text(key.secret)
        assert (
            payments.load_signer(key.public_key, sources, tmp_path).public_key
            == key.public_key
        )
    monkeypatch.setenv("TESTNET_SIGNER", SOURCE + "," + SOURCE)
    with pytest.raises(ValueError):
        signer_addresses()


@pytest.mark.parametrize("device,source", [("desktop", SOURCE), ("mobile", TO)])
def test_grant_cannot_follow_another_device_or_source(device, source):
    import hashlib

    cur = Mock()
    cur.fetchall.return_value = [(7, 1)]
    grant = hashlib.sha256(f"mobile:7:{SOURCE}".encode()).hexdigest()
    assert payments.access(cur, "mobile", 123, SOURCE, grant) == [7, 1]
    with pytest.raises(HTTPException) as error:
        payments.access(cur, device, 123, source, grant)
    assert error.value.status_code == 403


def test_shared_policy_checks_non_payment_before_endpoint_format():
    builder = TransactionBuilder(Account(SOURCE, 7), payments.NETWORK, 100)
    builder.add_time_bounds(0, int(time.time()) + 120)
    builder.append_path_payment_strict_send_op(
        destination=TO,
        send_asset=Asset.native(),
        send_amount="1",
        dest_asset=TOKEN,
        dest_min="1",
        path=[],
    )
    with pytest.raises(HTTPException) as error:
        payments.canonical(builder.build().to_xdr(), (SOURCE,))
    assert error.value.status_code == 422
    assert error.value.detail == "free_policy"


@pytest.mark.parametrize("receive", [True, False])
@pytest.mark.parametrize("case", ["ok", "foreign", "native", "override", "same", "fee"])
def test_swap_contract(receive, case):
    builder = TransactionBuilder(
        Account(SOURCE, 7), payments.NETWORK, 200 if case == "fee" else 100
    )
    builder.add_time_bounds(0, int(time.time()) + 100)
    add = (
        builder.append_path_payment_strict_receive_op
        if receive
        else builder.append_path_payment_strict_send_op
    )
    add(
        TO if case == "foreign" else SOURCE,
        Asset.native() if case == "native" else TOKEN,
        "1",
        TOKEN if case in ("same", "native") else Asset.native(),
        "0.4",
        [],
        source=TO if case == "override" else None,
    )
    raw = builder.build().to_xdr()
    if case == "ok":
        assert payments.canonical(raw, (SOURCE,)).to_xdr() == raw
    else:
        with pytest.raises(HTTPException) as error:
            payments.canonical(raw, (SOURCE,))
        assert error.value.status_code == 422
        if case == "native":
            assert error.value.detail == "free_policy"


@pytest.mark.parametrize(
    "operation", ["order", "native_order", "native_cancel", "trust"]
)
def test_market_operations(operation):
    builder = TransactionBuilder(Account(SOURCE, 7), payments.NETWORK, 100)
    builder.add_time_bounds(0, int(time.time()) + 100)
    own = Asset("OWN", SOURCE)
    if operation == "trust":
        builder.append_change_trust_op(TOKEN, "100")
    elif operation == "order":
        builder.append_manage_sell_offer_op(own, Asset.native(), "1", "0.5")
    else:
        cancel = operation == "native_cancel"
        builder.append_manage_sell_offer_op(
            Asset.native(), TOKEN, "0" if cancel else "1", "1", 42 if cancel else 0
        )
    raw = builder.build().to_xdr()
    if operation == "native_order":
        with pytest.raises(HTTPException) as error:
            payments.canonical(raw, (SOURCE,))
        assert error.value.detail == "free_policy"
    else:
        assert payments.canonical(raw, (SOURCE,)).to_xdr() == raw


@pytest.mark.parametrize("offer_id", [0, 42])
def test_extra_reserve_only_for_new_order(offer_id, monkeypatch):
    builder = TransactionBuilder(Account(SOURCE, 7), payments.NETWORK, 100)
    builder.add_time_bounds(0, int(time.time()) + 100)
    tx = builder.append_manage_sell_offer_op(
        TOKEN, Asset.native(), "1", "1", offer_id
    ).build()
    account = Mock()
    account.json.return_value = {
        "account_id": SOURCE,
        "sequence": "7",
        "subentry_count": 1,
        "num_sponsoring": 0,
        "num_sponsored": 0,
        "balances": [
            {"asset_type": "native", "balance": "2", "selling_liabilities": "0"}
        ],
    }
    ledger = Mock()
    ledger.json.return_value = {
        "_embedded": {"records": [{"base_reserve_in_stroops": 5000000}]}
    }
    get = Mock(side_effect=[account, ledger])
    monkeypatch.setattr(payments.httpx, "get", get)
    if offer_id:
        payments.check_ledger(tx, SOURCE)
        assert get.call_count == 1
    else:
        with pytest.raises(HTTPException) as error:
            payments.check_ledger(tx, SOURCE)
        assert error.value.detail == "free_reserve"
