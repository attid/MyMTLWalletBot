"""Two mutually isolated TLS listeners, sharing network-specific state."""

import base64
import hashlib
import ipaddress
import json
import os
import secrets
import time
from pathlib import Path
from typing import Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from fastapi import FastAPI, HTTPException
from fastapi import Request as HttpRequest
from pydantic import BaseModel, ConfigDict, Field
from webauthn import verify_registration_response
from webauthn.helpers.exceptions import WebAuthnException

import diagnostics as diag
import inbox
from registry import (
    commit_grants,
    initialize,
    manage,
    owner_epoch,
    transaction,
    wallets,
)
from web_origin import MAINNET, NETWORK, ORIGIN, RP_ID, operations_enabled

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def redis_password():
    value = Path("/run/secrets/wallet_redis_password").read_text().strip()
    if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("Invalid Redis secret")
    return value


store = diag.Redis(
    password=redis_password() if MAINNET else None,
    host="wallet-redis" if MAINNET else "redis",
    decode_responses=True,
    socket_timeout=3,
)
TTL = 120


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class CopyTarget(Model):
    address: str = Field(pattern=r"^G[A-Z2-7]{55}$")
    recipient: str = Field(pattern=r"^[A-Za-z0-9_-]{563}$")


class Start(Model):
    copy_target: CopyTarget | None = None
    key: str = Field(pattern=r"^[A-Za-z0-9_-]{87}$")
    label: str = Field(pattern=r"^[\p{L}\p{N} ._-]{1,40}$")


class Request(Model):
    rid: str = Field(pattern=r"^[A-Za-z0-9_-]{32}$")


class Bot(Request):
    permissions: dict[str, Literal["payment", "pay_swap", "inbox"]] = Field(
        default_factory=dict, max_length=100
    )
    manage_devices: bool = False
    backup_ids: list[str] = Field(default_factory=list, max_length=100)
    owner: int = Field(gt=0, lt=2**63)
    action: Literal[
        "copy_open",
        "copy_send",
        "open",
        "approve",
        "approve_payment",
        "approve_swap",
        "approve_inbox",
        "cancel_request",
        "request_status",
        "deny",
        "devices",
        "revoke_device",
        "revoke_all",
        "revoke_grant",
    ]
    ids: list[str] = Field(default_factory=list, max_length=100)


class Status(Request):
    watch: bool = False
    proof: str = Field(pattern=r"^[A-Za-z0-9_-]{86}$")


class Finish(Request):
    proof: str = Field(pattern=r"^[A-Za-z0-9_-]{86}$")
    credential: dict


def decode(value):
    return base64.urlsafe_b64decode(value + "===")


def encode(value):
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def public(value):
    return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), decode(value))


def read(rid):
    diag.event("redis.link.read", rid=rid, level=10)
    raw = store.get("link:" + rid)
    r = json.loads(raw) if raw else None
    if not r or r["expires"] <= time.time():
        diag.event("link.expired_or_missing", rid=rid, level=30)
        raise HTTPException(410)
    return raw, r


def replace(rid, old, record):
    ok = store.eval(
        "if redis.call('GET',KEYS[1]) == ARGV[1] then return redis.call('SET',KEYS[1],ARGV[2],'KEEPTTL') end return false",
        1,
        "link:" + rid,
        old,
        json.dumps(record),
    )
    if not ok:
        raise HTTPException(409)


def limit_start(client):
    minute = str(int(time.time() // 60))
    if MAINNET:
        try:
            ip = ipaddress.ip_address(client)
        except ValueError:
            raise HTTPException(403) from None
        source = (
            str(ip)
            if ip.version == 4
            else str(ipaddress.ip_network((ip, 64), strict=False))
        )
        bucket = "rate:" + hashlib.sha256(source.encode()).hexdigest() + ":" + minute
        if store.incr(bucket) > 10:
            raise HTTPException(429)
        store.expire(bucket, 120)
    rate = "rate:" + minute
    if store.incr(rate) > 60:
        raise HTTPException(429)
    store.expire(rate, 120)


def start(body: Start, request: HttpRequest):
    limit_start(request.headers.get("x-wallet-client-ip", ""))
    try:
        public(body.key)
    except ValueError:
        raise HTTPException(422) from None
    rid = secrets.token_urlsafe(24)
    record = {
        "key": body.key,
        "label": body.label,
        "fingerprint": hashlib.sha256(decode(body.key)).hexdigest(),
        "code": f"{secrets.randbelow(1000000):06}",
        "state": "pending",
        "expires": int(time.time()) + TTL,
    }
    if body.copy_target:
        if not MAINNET or not operations_enabled():
            raise HTTPException(403)
        record.update(target=body.copy_target.model_dump(), state="copy")
    if not store.set("link:" + rid, json.dumps(record), ex=TTL, nx=True):
        raise HTTPException(409)
    diag.event("link.created", rid=rid)
    return {
        "rid": rid,
        "code": record["code"],
        "expires": record["expires"],
        "fingerprint": record["fingerprint"],
    }


def bot(body: Bot):
    diag.event("telegram." + body.action, rid=body.rid, count=len(body.ids), level=10)
    if body.permissions and (
        not MAINNET or not operations_enabled() or body.action != "approve"
    ):
        raise HTTPException(403)
    if MAINNET and (
        body.backup_ids
        or (
            not operations_enabled()
            and body.action
            not in {
                "open",
                "approve",
                "deny",
                "devices",
                "revoke_device",
                "revoke_grant",
                "revoke_all",
            }
        )
    ):
        raise HTTPException(403)
    if body.action in ("cancel_request", "request_status"):
        return inbox.bot_request(
            store, body.owner, body.rid, body.action == "cancel_request"
        )
    if body.action in ("devices", "revoke_device", "revoke_grant", "revoke_all"):
        return manage(body.owner, body.action, body.rid, body.ids)
    old, r = read(body.rid)
    if body.action in ("copy_open", "copy_send"):
        if not MAINNET or not operations_enabled() or r["state"] != "copy":
            raise HTTPException(403)
        if body.action == "copy_open":
            return r["target"]
        if len(body.ids) != 1 or len(body.ids[0]) != 512:
            raise HTTPException(422)
        r.update(state="sealed", ciphertext=body.ids[0])
        replace(body.rid, old, r)
        return {"state": "sealed"}
    if r["state"] != "pending":
        raise HTTPException(409)
    if r.get("owner", body.owner) != body.owner:
        raise HTTPException(403)
    if body.action == "open":
        with transaction() as cur:
            epoch = owner_epoch(cur, body.owner)
            available = wallets(cur, body.owner)
        diag.event("link.open", rid=body.rid, count=len(available))
        if not available:
            raise HTTPException(404)
        if "owner" not in r:
            r.update(owner=body.owner, available=available, owner_epoch=epoch)
            replace(body.rid, old, r)
        return {k: r[k] for k in ("label", "fingerprint", "code", "available")}
    if r.get("owner") != body.owner:
        raise HTTPException(403)
    if body.action == "deny":
        r["state"] = "denied"
    else:
        if not body.ids or len(set(body.ids)) != len(body.ids):
            raise HTTPException(422)
        with transaction() as cur:
            live = wallets(cur, body.owner)
        if any(i not in live or r["available"].get(i) != live[i] for i in body.ids):
            raise HTTPException(403)
        if len(set(body.backup_ids)) != len(body.backup_ids) or any(
            i not in body.ids or not live[i].get("backup") for i in body.backup_ids
        ):
            raise HTTPException(403)
        receive = body.action == "approve_inbox"
        if receive and not all(live[i]["inbox"] for i in body.ids):
            raise HTTPException(403)
        payment = body.action in ("approve_payment", "approve_swap")
        if payment and not all(live[i]["payment"] for i in body.ids):
            raise HTTPException(403)
        for i, permission in body.permissions.items():
            if (
                i not in body.ids
                or not live[i]["inbox" if permission == "inbox" else "payment"]
            ):
                raise HTTPException(403)
        r.update(
            permissions=body.permissions,
            payment=payment,
            swap=body.action == "approve_swap",
            backup_ids=body.backup_ids,
            manage_devices=body.manage_devices,
            inbox=receive,
            state="approved",
            device=secrets.token_urlsafe(24),
            challenge=secrets.token_urlsafe(32),
            selected={i: live[i] for i in body.ids},
        )
    replace(body.rid, old, r)
    diag.event(
        "link.approved" if r["state"] == "approved" else "link.denied",
        rid=body.rid,
        count=len(body.ids),
    )
    return {"state": r["state"]}


def finish(body: Finish):
    old, r = read(body.rid)
    if r["state"] != "approved":
        raise HTTPException(409)
    sig = decode(body.proof)
    try:
        credential = verify_registration_response(
            credential=body.credential,
            expected_challenge=decode(r["challenge"]),
            expected_rp_id=RP_ID,
            expected_origin=ORIGIN,
            require_user_verification=True,
        )
        public(r["key"]).verify(
            encode_dss_signature(int.from_bytes(sig[:32]), int.from_bytes(sig[32:])),
            (
                f"mtl-{NETWORK}.finish."
                + body.rid
                + "."
                + r["challenge"]
                + "."
                + encode(credential.credential_id)
            ).encode(),
            ec.ECDSA(hashes.SHA256()),
        )
    except (
        InvalidSignature,
        WebAuthnException,
        ValueError,
        KeyError,
        TypeError,
    ) as exc:
        diag.event("registration.rejected", rid=body.rid, error=exc, level=30)
        raise HTTPException(403) from None
    device = r.get("device") or secrets.token_urlsafe(24)
    replace(body.rid, old, {"state": "consumed", "expires": r["expires"]})
    commit_grants(
        body.rid,
        device,
        r,
        (
            hashlib.sha256(credential.credential_id).hexdigest(),
            encode(credential.credential_id),
            encode(credential.credential_public_key),
            credential.sign_count,
        ),
    )
    diag.event("link.completed", rid=body.rid, count=len(r["selected"]))
    return {"device": device, "count": len(r["selected"])}


def status(body: Status):
    old, r = read(body.rid)
    diag.event(
        "link.status." + r["state"]
        if r["state"] in ("approved", "pending", "denied", "consumed")
        else "link.status.unknown",
        rid=body.rid,
        level=10,
    )
    if r["state"] == "consumed":
        raise HTTPException(409)
    sig = decode(body.proof)
    try:
        public(r["key"]).verify(
            encode_dss_signature(int.from_bytes(sig[:32]), int.from_bytes(sig[32:])),
            (
                f"mtl-{NETWORK}." + ("watch." if body.watch else "status.") + body.rid
            ).encode(),
            ec.ECDSA(hashes.SHA256()),
        )
    except InvalidSignature:
        raise HTTPException(403) from None
    if r["state"] in ("copy", "sealed"):
        if not MAINNET or not operations_enabled() or body.watch:
            raise HTTPException(403)
        if r["state"] == "copy":
            return {"state": "pending"}
        replace(body.rid, old, {"state": "consumed", "expires": r["expires"]})
        return {"ciphertext": r["ciphertext"]}
    if r["state"] == "approved" and "device" in r:
        if body.watch:
            addresses = [item["address"] for item in r["selected"].values()]
            replace(body.rid, old, {"state": "consumed", "expires": r["expires"]})
            return {"addresses": addresses}
        return {
            "state": "approved",
            "challenge": r["challenge"],
            "device": r["device"],
            "count": len(r["selected"]),
        }
    return {"state": r["state"], "challenge": r.get("challenge")}


def register(role):
    if role == "telegram":
        app.post("/internal/link")(bot)

        if MAINNET and not operations_enabled():
            return app

        @app.post("/internal/inbox")
        def create_request(body: inbox.Payment):
            return inbox.create(store, body)
    elif role == "device":
        initialize()
        from sessions import install

        install(app, store)
        app.post("/v1/link/start")(start)
        app.post("/v1/link/status")(status)
        app.post("/v1/link/finish")(finish)
    else:
        raise RuntimeError("Unknown listener")
    return app


def factory():
    role = os.environ["LINK_ROLE"]
    diag.install(app, role)
    return register(role)
