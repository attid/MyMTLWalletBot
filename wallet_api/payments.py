"""Single canonical Testnet payment or self-swap. Only the device listener mounts the demo key."""

import base64
import hashlib
import json
import secrets
import time
import unicodedata
from decimal import Decimal
from pathlib import Path

import httpx
from fastapi import HTTPException, Request
from free_wallet_rules import FREE_WALLET_LIMIT
from pydantic import BaseModel, ConfigDict, Field
from stellar_sdk import (
    Account,
    Asset,
    Keypair,
    Network,
    TextMemo,
    TransactionBuilder,
)
from stellar_sdk.exceptions import SdkError
from stellar_sdk.operation import (
    ChangeTrust,
    ManageSellOffer,
    PathPaymentStrictReceive,
    PathPaymentStrictSend,
    Payment,
)
from stellar_xdr import FreeWalletPolicyError, check_xdr
from xdrlib3 import Error as XDRError

from registry import owner_epoch, transaction
from sessions import identity, prove, verify_user

NETWORK = Network.TESTNET_NETWORK_PASSPHRASE


class Prepare(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unsignedXdr: str = Field(max_length=2048)
    grantId: str = Field(pattern=r"^[a-f0-9]{64}$")


class Ticket(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requestId: str = Field(pattern=r"^[A-Za-z0-9_-]{32}$")


class Confirm(Ticket):
    proof: str = Field(pattern=r"^[A-Za-z0-9_-]{86}$")
    credential: dict


def canonical(raw, sources):
    try:
        envelope = check_xdr(
            raw,
            NETWORK,
            for_free_account=True,
            sign_as_source=True,
            allow_manage_sell_offer=True,
        )
        tx = envelope.transaction
        source = tx.source.account_id
        (op,) = tx.operations
        end = tx.preconditions.time_bounds.max_time
        if source not in sources or not time.time() < end <= time.time() + 300:
            raise ValueError
        builder = TransactionBuilder(Account(source, tx.sequence - 1), NETWORK, 100)
        builder.add_time_bounds(0, end)
        if isinstance(op, Payment):
            if (
                op.asset.issuer == source
                or Decimal(op.amount) <= 0
                or op.destination.account_id == source
            ):
                raise ValueError
            builder.append_payment_op(op.destination.account_id, op.asset, op.amount)
        elif isinstance(op, (PathPaymentStrictSend, PathPaymentStrictReceive)):
            if op.destination.account_id != source or op.send_asset == op.dest_asset:
                raise ValueError
            if isinstance(op, PathPaymentStrictSend):
                if min(Decimal(op.send_amount), Decimal(op.dest_min)) <= 0:
                    raise ValueError
                builder.append_path_payment_strict_send_op(
                    source,
                    op.send_asset,
                    op.send_amount,
                    op.dest_asset,
                    op.dest_min,
                    op.path,
                )
            else:
                if min(Decimal(op.send_max), Decimal(op.dest_amount)) <= 0:
                    raise ValueError
                builder.append_path_payment_strict_receive_op(
                    source,
                    op.send_asset,
                    op.send_max,
                    op.dest_asset,
                    op.dest_amount,
                    op.path,
                )
        elif isinstance(op, ManageSellOffer):
            builder.append_manage_sell_offer_op(
                op.selling, op.buying, op.amount, op.price, op.offer_id
            )
        elif isinstance(op, ChangeTrust):
            if not isinstance(op.asset, Asset) or op.asset.issuer == source:
                raise ValueError
            builder.append_change_trust_op(op.asset, op.limit)
        else:
            raise TypeError
        if isinstance(tx.memo, TextMemo):
            text = tx.memo.memo_text.decode()
            if not text or any(
                unicodedata.category(c).startswith("C") or c in "\u2028\u2029"
                for c in text
            ):
                raise ValueError
            builder.add_text_memo(text)
        if builder.build().to_xdr() != raw:
            raise ValueError
        return envelope
    except FreeWalletPolicyError as exc:
        code = "free_xlm" if exc.operation_type == "Payment" else "free_policy"
        raise HTTPException(422, detail=code) from None
    except (
        ValueError,
        AttributeError,
        TypeError,
        SdkError,
        EOFError,
        XDRError,
        OverflowError,
        IndexError,
    ):
        raise HTTPException(422) from None


def check_ledger(envelope, source):
    try:
        response = httpx.get(
            "http://horizon:8081/accounts/" + source, timeout=7, trust_env=False
        )
        response.raise_for_status()
        account = response.json()
        tx = envelope.transaction
        op = tx.operations[0]
        if (
            account["account_id"] != source
            or int(account["sequence"]) + 1 != tx.sequence
        ):
            raise HTTPException(409)
        if isinstance(op, (ManageSellOffer, ChangeTrust)):
            creates_entry = (
                op.offer_id == 0
                if isinstance(op, ManageSellOffer)
                else Decimal(op.limit) > 0
                and not any(
                    line.get("asset_code") == op.asset.code
                    and line.get("asset_issuer") == op.asset.issuer
                    for line in account["balances"]
                )
            )
            if creates_entry:
                ledger = httpx.get(
                    "http://horizon:8081/ledgers?order=desc&limit=1",
                    timeout=7,
                    trust_env=False,
                )
                ledger.raise_for_status()
                reserve = int(
                    ledger.json()["_embedded"]["records"][0]["base_reserve_in_stroops"]
                )
                native = next(
                    line
                    for line in account["balances"]
                    if line["asset_type"] == "native"
                )
                available = (
                    Decimal(native["balance"]) - Decimal(native["selling_liabilities"])
                ) * 10_000_000
                entries = (
                    3
                    + account["subentry_count"]
                    + account["num_sponsoring"]
                    - account["num_sponsored"]
                )
                if reserve <= 0 or available < entries * reserve + tx.fee:
                    raise HTTPException(422, detail="free_reserve")
            return
        if isinstance(op, Payment):
            asset, amount = op.asset, op.amount
        else:
            asset = op.send_asset
            amount = (
                op.send_max
                if isinstance(op, PathPaymentStrictReceive)
                else op.send_amount
            )
        if not isinstance(op, Payment) and asset.issuer == source:
            return
        for line in account["balances"]:
            if (
                line.get("asset_code") == asset.code
                and line.get("asset_issuer") == asset.issuer
                and line["is_authorized"] is True
                and Decimal(line["balance"]) - Decimal(line["selling_liabilities"])
                >= Decimal(amount)
            ):
                return
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        raise HTTPException(503) from None
    raise HTTPException(403)


def access(cur, device, owner, source, grant, *, swap=False):
    cur.execute(
        """select w.id,g.grant_version from wallet_device_access g
        join mymtlwalletbot w on w.id=g.wallet_id
        where g.device_id=? and w.user_id=? and w.public_key=? and w.need_delete=0
        and w.free_wallet=1 and w.use_pin=0 and g.permission in ('pay_swap',?)
        and (select count(*) from mymtlwalletbot f where f.user_id=w.user_id
             and f.free_wallet=1 and f.need_delete=0) <= ?
        and g.address_snapshot=w.public_key""",
        (device, owner, source, "pay_swap" if swap else "payment", FREE_WALLET_LIMIT),
    )
    for wallet, version in cur.fetchall():
        if hashlib.sha256(f"{device}:{wallet}:{source}".encode()).hexdigest() == grant:
            return [wallet, version]
    raise HTTPException(403)


def payment_challenge(rid, device, grant, digest):
    message = f"mtl-testnet.payment.{rid}.{device}.{grant}.{digest}".encode()
    return (
        base64.urlsafe_b64encode(hashlib.sha256(message).digest()).decode().rstrip("=")
    )


def load_signer(source, sources, directory=Path("/signing")):
    if source not in sources:
        raise HTTPException(403)
    path = directory / ("seed" if len(sources) == 1 else source)
    try:
        signer = Keypair.from_secret(path.read_text().strip())
    except (OSError, SdkError, ValueError):
        raise HTTPException(503) from None
    if signer.public_key != source:
        raise HTTPException(403)
    return signer


def install_payments(app, store, sources, session, authorize):
    def limit(owner, action):
        key = f"payments:{owner}:{action}"
        n = store.incr(key)
        if n == 1:
            store.expire(key, 60)
        if n > 12:
            raise HTTPException(429)

    @app.post("/v1/sign/prepare")
    def prepare(body: Prepare, request: Request):
        session(request)
        tx = canonical(body.unsignedXdr, sources)
        source = tx.transaction.source.account_id
        digest = tx.hash_hex()
        with transaction() as cur:
            key, device, owner = authorize(
                cur, request, "prepare", "." + body.grantId + "." + digest
            )
            limit(owner, "prepare")
            version = access(
                cur,
                device,
                owner,
                source,
                body.grantId,
                swap=not isinstance(tx.transaction.operations[0], Payment),
            )
            cid = identity(cur, device)[3]
        check_ledger(tx, source)
        rid = secrets.token_urlsafe(24)
        challenge = payment_challenge(rid, device, body.grantId, digest)
        expires = min(
            int(time.time()) + 60, tx.transaction.preconditions.time_bounds.max_time
        )
        item = {
            "requestId": rid,
            "challenge": challenge,
            "network": "testnet",
            "finalXdr": body.unsignedXdr,
            "txHash": digest,
            "expiresAt": expires,
            "credential": cid,
        }
        store.set(
            "payment:" + rid, json.dumps([key, version, body.grantId, item]), ex=60
        )
        return item

    @app.post("/v1/sign/confirm")
    def confirm(body: Confirm, request: Request):
        key, (device, owner, epoch) = session(request)
        limit(owner, "confirm")
        raw = store.getdel("payment:" + body.requestId)
        if not raw:
            raise HTTPException(410)
        saved, version, grant, item = json.loads(raw)
        if key != saved or item["requestId"] != body.requestId:
            raise HTTPException(403)
        tx = canonical(item["finalXdr"], sources)
        source = tx.transaction.source.account_id
        if tx.hash_hex() != item["txHash"] or item["challenge"] != payment_challenge(
            body.requestId, device, grant, tx.hash_hex()
        ):
            raise HTTPException(403)
        check_ledger(tx, source)
        with transaction() as cur:
            owner_epoch(cur, owner)
            live, current, public, cid, credential, counter = identity(cur, device)
            if (live, current) != (owner, epoch) or session(request)[0] != key:
                raise HTTPException(401)
            cur.execute(
                "select id from mymtlwalletbot where id=? and user_id=? with lock",
                (version[0], owner),
            )
            if (
                not cur.fetchone()
                or access(
                    cur,
                    device,
                    owner,
                    source,
                    grant,
                    swap=not isinstance(tx.transaction.operations[0], Payment),
                )
                != version
            ):
                raise HTTPException(403)
            challenge = item["challenge"]
            prove(public, body.proof, f"mtl-testnet.payment.{device}.{challenge}")
            verify_user(
                cur, device, body.credential, challenge, cid, credential, counter
            )
            cur.execute(
                "select 1 from wallet_payments where request_id=? or tx_hash=?",
                (body.requestId, tx.hash_hex()),
            )
            if cur.fetchone():
                raise HTTPException(409)
            cur.execute(
                "insert into wallet_payments(request_id,device_id,wallet_id,tx_hash) values(?,?,?,?)",
                (body.requestId, device, version[0], tx.hash_hex()),
            )
            signer = load_signer(source, sources)
            if time.time() >= item["expiresAt"]:
                raise HTTPException(410)
            tx.sign(signer)
            signed = tx.to_xdr()
        return {"signedXdr": signed, "txHash": tx.hash_hex()}

    @app.post("/v1/sign/status")
    def status(body: Ticket, request: Request):
        with transaction() as cur:
            _, device, owner = authorize(cur, request, "status", "." + body.requestId)
            limit(owner, "status")
            cur.execute(
                "select tx_hash from wallet_payments where device_id=? and request_id=?",
                (device, body.requestId),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(404)
            return {"state": "signed", "txHash": row[0]}
