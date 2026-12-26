"""Testnet device sessions, exposed solely on the device mTLS listener."""

import base64
import hashlib
import json
import os
import secrets
from typing import Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from webauthn import verify_authentication_response
from webauthn.helpers.exceptions import WebAuthnException

from registry import transaction

COOKIE = "__Host-mtl"
TTL = 900


class Device(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    device: str = Field(pattern=r"^[\w-]{32}$")


class Login(Device):
    challenge: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    proof: str = Field(pattern=r"^[A-Za-z0-9_-]{86}$")
    credential: dict


class Purpose(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal[
        "wallets", "logout", "prepare", "status", "inbox", "reply", "backup"
    ]


def decode(value):
    return base64.urlsafe_b64decode(value + "===")


def prove(key, signature, message):
    try:
        raw = decode(signature)
        if len(raw) != 64:
            raise ValueError
        public = ec.EllipticCurvePublicKey.from_encoded_point(
            ec.SECP256R1(), decode(key)
        )
        public.verify(
            encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:])),
            message.encode(),
            ec.ECDSA(hashes.SHA256()),
        )
    except (InvalidSignature, ValueError, TypeError):
        raise HTTPException(403) from None


def identity(cur, device):
    cur.execute(
        """select d.owner_id,d.epoch,d.public_key,c.credential_id,c.credential_key,c.sign_count
        from wallet_devices d join wallet_device_credentials c on d.device_id=c.device_id
        where d.device_id=? and d.network='testnet' and d.revoked_at is null""",
        (device,),
    )
    row = cur.fetchone()
    if not row:
        raise HTTPException(401)
    return row


def verify_user(cur, device, credential, challenge, cid, credential_key, counter):
    try:
        result = verify_authentication_response(
            credential=credential,
            expected_challenge=decode(challenge),
            expected_rp_id="localhost",
            expected_origin="https://localhost:8443",
            credential_public_key=decode(credential_key),
            credential_current_sign_count=counter,
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError, KeyError, TypeError):
        raise HTTPException(403) from None
    if result.credential_id != decode(cid):
        raise HTTPException(403)
    cur.execute(
        "update wallet_device_credentials set sign_count=? where device_id=? and sign_count=?",
        (result.new_sign_count, device, counter),
    )
    if cur.rowcount != 1:
        raise HTTPException(409)


def install(app, store):
    def session(request):
        token = request.cookies.get(COOKIE)
        if not token:
            raise HTTPException(401)
        key = "session:" + hashlib.sha256(token.encode()).hexdigest()
        raw = store.get(key)
        if not raw:
            raise HTTPException(401)
        return key, json.loads(raw)

    @app.post("/v1/session/start")
    def start(body: Device):
        rate = "login-rate:" + body.device
        if store.incr(rate) == 1:
            store.expire(rate, 60)
        elif int(store.get(rate) or 0) > 12:
            raise HTTPException(429)
        with transaction() as cur:
            owner, epoch, _, cid, _, _ = identity(cur, body.device)
        challenge = secrets.token_urlsafe(32)
        store.set("login:" + challenge, json.dumps([body.device, owner, epoch]), ex=60)
        return {"challenge": challenge, "credential": cid}

    @app.post("/v1/session/finish")
    def finish(body: Login, request: Request):
        raw = store.getdel("login:" + body.challenge)
        if not raw:
            raise HTTPException(410)
        with transaction() as cur:
            owner, epoch, key, cid, credential_key, counter = identity(cur, body.device)
            if json.loads(raw) != [body.device, owner, epoch]:
                raise HTTPException(403)
            prove(
                key,
                body.proof,
                "mtl-testnet.login." + body.device + "." + body.challenge,
            )
            verify_user(
                cur,
                body.device,
                body.credential,
                body.challenge,
                cid,
                credential_key,
                counter,
            )
        token = secrets.token_urlsafe(32)
        old = request.cookies.get(COOKIE)
        if old:
            store.delete("session:" + hashlib.sha256(old.encode()).hexdigest())
        store.set("session:" + hashlib.sha256(token.encode()).hexdigest(), raw, ex=TTL)
        response = JSONResponse({"expiresIn": TTL})
        response.set_cookie(
            COOKIE,
            token,
            max_age=TTL,
            secure=True,
            httponly=True,
            samesite="strict",
            path="/",
        )
        return response

    @app.post("/v1/session/challenge")
    def challenge(body: Purpose, request: Request):
        key, _ = session(request)
        nonce = secrets.token_urlsafe(32)
        store.set("proof:" + nonce, key + "." + body.action, ex=60)
        return {"nonce": nonce}

    def authorize(cur, request, action, binding=""):
        key, (device, owner, epoch) = session(request)
        nonce = request.headers.get("x-mtl-nonce", "")
        if len(nonce) != 43 or store.getdel("proof:" + nonce) != key + "." + action:
            raise HTTPException(403)
        live, version, public, *_ = identity(cur, device)
        if (live, version) != (owner, epoch):
            raise HTTPException(401)
        prove(
            public,
            request.headers.get("x-mtl-proof", ""),
            "mtl-testnet." + action + "." + device + "." + nonce + binding,
        )
        return key, device, owner

    import backups

    backups.install(app, store, session, authorize)

    import inbox

    inbox.install(app, store, session, authorize)
    signer = os.getenv("TESTNET_SIGNER")
    if signer:
        from payments import install_payments

        install_payments(app, store, signer, session, authorize)

    @app.get("/v1/wallets")
    def wallets(request: Request):
        with transaction() as cur:
            key, device, owner = authorize(cur, request, "wallets")
            cur.execute(
                """select w.id,w.public_key,w.free_wallet,w.use_pin,g.grant_version,g.permission,b.wallet_id
                from wallet_device_access g join mymtlwalletbot w on w.id=g.wallet_id
                left join wallet_backup_access b on b.device_id=g.device_id and b.wallet_id=g.wallet_id
                where g.device_id=? and w.user_id=? and w.need_delete=0
                and w.public_key=g.address_snapshot and g.permission in ('view','payment','inbox') order by w.id""",
                (device, owner),
            )
            items = [
                {
                    "grantId": hashlib.sha256(f"{device}:{i}:{a}".encode()).hexdigest(),
                    "address": a,
                    "kind": "watch" if pin == 10 else "free" if free else "paid",
                    "capabilities": ["view", "payment"]
                    if permission == "payment"
                    and free == 1
                    and pin == 0
                    and a == signer
                    else ["view", "inbox", "backup"]
                    if permission == "inbox" and pin == 10 and free == 0 and backup
                    else ["view", "backup"]
                    if permission == "view" and pin == 10 and free == 0 and backup
                    else ["view", "inbox"]
                    if permission == "inbox" and pin == 10 and free == 0
                    else ["view"],
                    "version": version,
                }
                for i, a, free, pin, version, permission, backup in cur.fetchall()
            ]
        remaining = store.ttl(key)
        if remaining <= 0:
            raise HTTPException(401)
        return {"wallets": items, "expiresIn": remaining}

    @app.post("/v1/session/logout")
    def logout(request: Request):
        with transaction() as cur:
            key, _, _ = authorize(cur, request, "logout")
        store.delete(key)
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict")
        return response
