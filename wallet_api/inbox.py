"""Network-bound Telegram requests with local signatures."""

import hashlib
import json
import secrets
import time
from decimal import Decimal
from struct import error as StructError

import httpx
from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from stellar_sdk import (
    Account,
    Asset,
    Keypair,
    Network,
    TransactionBuilder,
    TransactionEnvelope,
)
from stellar_sdk.exceptions import SdkError

import diagnostics as diag
from registry import WALLETS, owner_epoch, transaction
from web_origin import MAINNET
from web_origin import NETWORK as CHAIN

NETWORK = (
    Network.PUBLIC_NETWORK_PASSPHRASE if MAINNET else Network.TESTNET_NETWORK_PASSPHRASE
)
HORIZON = "https://horizon.stellar.org" if MAINNET else "http://horizon:8081"
QUEUE = f"inbox:{CHAIN}:dispatch"
ADDRESS = r"^G[A-Z2-7]{55}$"
RID = r"^(?:[A-Za-z0-9_-]{32}|tg[.][a-f0-9]{29})$"


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Payment(Model):
    owner: int = Field(gt=0, lt=2**63)
    source: str = Field(pattern=ADDRESS)
    destination: str = Field(pattern=ADDRESS)
    amount: str = Field(pattern=r"^(0|[1-9][0-9]{0,11})(\.[0-9]{1,7})?$")


class Reply(Model):
    requestId: str = Field(pattern=RID)
    signedXdr: str = Field(min_length=1, max_length=26000)


def prefix(owner):
    return f"inbox:{CHAIN}:{owner}:"


def records(store, owner):
    for key in set(store.scan_iter(match=prefix(owner) + "*")):
        raw = store.get(key)
        if raw:
            item = json.loads(raw)
            if item["owner"] == owner:
                yield item


def visible(item):
    return {
        k: v
        for k, v in item.items()
        if k not in ("wallet", "owner", "signedXdr", "slot")
    }


def build(body, seq):
    try:
        if body.source == body.destination or not 0 < Decimal(body.amount) <= Decimal(
            "922337203685.4775807"
        ):
            raise ValueError
        return (
            TransactionBuilder(Account(body.source, int(seq)), NETWORK, 100)
            .append_payment_op(body.destination, Asset.native(), body.amount)
            .set_timeout(300)
            .build()
        )
    except (ValueError, SdkError, OverflowError, StructError):
        raise HTTPException(422) from None


def create(store, body):
    with transaction() as cur:
        cur.execute(
            f"""select id from {WALLETS} where user_id=? and public_key=? {" " if MAINNET else "and use_pin=10"} and free_wallet=0 and need_delete=0""",
            (body.owner, body.source),
        )
        row = cur.fetchone()
        if not row:
            raise HTTPException(403)
    try:
        r = httpx.get(HORIZON + "/accounts/" + body.source, trust_env=False, timeout=6)
        r.raise_for_status()
        data = r.json()
        if data["account_id"] != body.source:
            raise HTTPException(409)
        tx = build(body, data["sequence"])
    except (httpx.HTTPError, ValueError, KeyError):
        raise HTTPException(503) from None
    rid = secrets.token_urlsafe(24)
    end = tx.transaction.preconditions.time_bounds.max_time
    item = {
        "requestId": rid,
        "network": CHAIN,
        "purpose": "payment",
        "owner": body.owner,
        "wallet": row[0],
        "source": body.source,
        "unsignedXdr": tx.to_xdr(),
        "txHash": tx.hash_hex(),
        "expires": end,
        "state": "pending",
    }
    key = prefix(body.owner) + rid
    # One outstanding request per sequence. A cancelled request releases the slot.
    slot = f"sequence:{body.owner}:{body.source}:{tx.transaction.sequence}"
    item["slot"] = slot
    if not store.eval(
        """
        if redis.call('EXISTS',KEYS[1])==1 then return 0 end
        redis.call('SET',KEYS[1],KEYS[2],'EX',300)
        redis.call('SET',KEYS[2],ARGV[1],'EXAT',ARGV[2])
        return 1""",
        2,
        slot,
        key,
        json.dumps(item),
        end,
    ):
        raise HTTPException(409)
    return {"requestId": rid, "txHash": item["txHash"]}


def read(store, key):
    raw = store.get(key)
    if not raw:
        raise HTTPException(410)
    return raw, json.loads(raw)


def transition(store, key, raw, item, signed=None):
    if item["state"] != "pending":
        raise HTTPException(409)
    if item["expires"] <= time.time():
        raise HTTPException(410)
    item["state"] = "queued" if signed else "cancelled"
    if not store.eval(
        """
        if redis.call('GET',KEYS[1])~=ARGV[1] then return 0 end
        if ARGV[3]~='' then
          redis.call('LPUSH',KEYS[2],ARGV[3])
        elseif redis.call('GET',KEYS[3])==KEYS[1] then
          redis.call('DEL',KEYS[3])
        end
        redis.call('SET',KEYS[1],ARGV[2],'EX',600)
        return 1""",
        3,
        key,
        QUEUE,
        item["slot"],
        raw,
        json.dumps(item),
        json.dumps([key, signed]) if signed else "",
    ):
        raise HTTPException(409)
    return visible(item)


def bot_request(store, owner, rid, cancel):
    key = prefix(owner) + rid
    raw, item = read(store, key)
    if cancel:
        return transition(store, key, raw, item)
    return visible(item)


def verify(item, signed):
    # Reconstruct the only accepted signed envelope from the stored original.
    import base64

    from stellar_sdk import DecoratedSignature

    try:
        raw = base64.b64decode(signed, validate=True)
        original = TransactionEnvelope.from_xdr(item["unsignedXdr"], NETWORK)
        (payment,) = original.transaction.operations
        expected = (
            TransactionBuilder(
                Account(item["source"], original.transaction.sequence - 1), NETWORK, 100
            )
            .append_payment_op(
                payment.destination.account_id, Asset.native(), payment.amount
            )
            .add_time_bounds(0, item["expires"])
            .build()
        )
        if (
            expected.to_xdr() != item["unsignedXdr"]
            or Decimal(payment.amount) <= 0
            or payment.destination.account_id == item["source"]
        ):
            raise ValueError
        key = Keypair.from_public_key(item["source"])
        if (
            item["network"] != CHAIN
            or item["purpose"] != "payment"
            or original.hash_hex() != item["txHash"]
            or original.transaction.source.account_id != key.public_key
            or original.signatures
        ):
            raise ValueError
        signature = raw[-64:]
        key.verify(original.hash(), signature)
        original.signatures.append(DecoratedSignature(key.signature_hint(), signature))
        if original.to_xdr() != signed:
            raise ValueError
    except (ValueError, SdkError, TypeError, AttributeError, StructError):
        raise HTTPException(422) from None


def allowed(cur, device, owner):
    cur.execute(
        f"""select w.id,w.public_key from wallet_device_access g
        join {WALLETS} w on w.id=g.wallet_id
        where g.device_id=? and w.user_id=? and w.need_delete=0 {" " if MAINNET else "and w.use_pin=10"} and w.free_wallet=0
        and g.permission='inbox' and w.public_key=g.address_snapshot""",
        (device, owner),
    )
    return dict(cur.fetchall())


def telegram(owner, grants, reply=None):
    import ssl

    tls = ssl.create_default_context(cafile="/signer/ca.pem")
    tls.load_cert_chain("/signer/cert.pem", "/signer/key.pem")
    body = {"owner": owner, "addresses": list(grants.values())}
    if reply:
        body.update(reply.model_dump())
    try:
        result = httpx.post(
            "https://link-signer:8444/telegram",
            json=body,
            verify=tls,
            trust_env=False,
            timeout=4,
        )
        result.raise_for_status()
        return result.json()
    except (ValueError, httpx.HTTPError):
        raise HTTPException(503) from None


def install(app, store, session, authorize):
    @app.post("/v1/inbox/list")
    def listing(request: Request):
        diag.event("inbox.listing", level=10)
        with transaction() as cur:
            _, device, owner = authorize(cur, request, "inbox")
            grants = allowed(cur, device, owner)
        extra = telegram(owner, grants)["items"] if MAINNET and grants else []
        return {
            "items": extra
            + [
                visible(i)
                for i in records(store, owner)
                if grants.get(i["wallet"]) == i["source"] and i["state"] != "cancelled"
            ]
        }

    @app.post("/v1/inbox/reply")
    def reply(body: Reply, request: Request):
        diag.event("inbox.reply", level=10)
        _, (_, owner, _) = session(request)
        key = prefix(owner) + body.requestId
        with transaction() as cur:
            owner_epoch(cur, owner)
            binding = (
                "."
                + body.requestId
                + "."
                + hashlib.sha256(body.signedXdr.encode()).hexdigest()
            )
            _, device, live = authorize(cur, request, "reply", binding)
            if body.requestId.startswith("tg."):
                if not MAINNET or owner != live:
                    raise HTTPException(403)
                result = telegram(owner, allowed(cur, device, owner), body)
                if result.get("state") != "accepted":
                    raise HTTPException(409)
                return result
            raw, item = read(store, key)
            if (
                owner != live
                or allowed(cur, device, owner).get(item["wallet"]) != item["source"]
            ):
                raise HTTPException(403)
            verify(item, body.signedXdr)
            return transition(store, key, raw, item, body.signedXdr)
