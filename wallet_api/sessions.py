"""Wallet device sessions, exposed solely on the device mTLS listener."""

import base64
import hashlib
import json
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

import diagnostics as diag
from registry import WALLETS, manage_locked, owner_epoch, signer_addresses, transaction
from web_origin import MAINNET, NETWORK, ORIGIN, RP_ID, operations_enabled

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
        "wallets",
        "logout",
        "prepare",
        "status",
        "inbox",
        "reply",
        "backup",
        "devices",
        "container",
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
        where d.device_id=? and d.network=? and d.revoked_at is null""",
        (device, NETWORK),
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
            expected_rp_id=RP_ID,
            expected_origin=ORIGIN,
            credential_public_key=decode(credential_key),
            credential_current_sign_count=counter,
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError, KeyError, TypeError) as exc:
        diag.event("passkey.rejected", error=exc, level=30)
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
                f"mtl-{NETWORK}.login." + body.device + "." + body.challenge,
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
            cur.execute(
                "update wallet_device_info set last_login=current_timestamp where device_id=?",
                (body.device,),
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
        diag.event("session.authorize", level=10)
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
            f"mtl-{NETWORK}." + action + "." + device + "." + nonce + binding,
        )
        return key, device, owner

    install_devices(app, store, authorize, session)
    if MAINNET and operations_enabled():
        import containers

        containers.install(app, store, session, authorize)
    if not MAINNET:
        import backups

        backups.install(app, store, session, authorize)

    if not MAINNET or operations_enabled():
        import inbox

        inbox.install(app, store, session, authorize)
    signers = signer_addresses()
    if signers != ():
        from payments import install_payments

        install_payments(app, store, signers, session, authorize)

    @app.get("/v1/wallets")
    def wallets(request: Request):
        with transaction() as cur:
            key, device, owner = authorize(cur, request, "wallets")
            cur.execute(
                f"""select w.id,w.public_key,w.free_wallet,w.use_pin,g.grant_version,g.permission,b.wallet_id{",w.wallet_label" if MAINNET else ""}
                from wallet_device_access g join {WALLETS} w on w.id=g.wallet_id
                left join wallet_backup_access b on b.device_id=g.device_id and b.wallet_id=g.wallet_id
                where g.device_id=? and w.user_id=? and w.need_delete=0
                and w.public_key=g.address_snapshot and g.permission in ('view','payment','inbox','pay_swap') order by w.id""",
                (device, owner),
            )
            items = [
                {
                    "grantId": hashlib.sha256(f"{device}:{i}:{a}".encode()).hexdigest(),
                    "address": a,
                    "kind": "watch" if pin == 10 else "free" if free else "paid",
                    "capabilities": capabilities(a, free, pin, permission, backup),
                    "version": version,
                    **({"name": label[0]} if label and label[0] else {}),
                }
                for i, a, free, pin, version, permission, backup, *label in cur.fetchall()
            ]
            management = can_manage(cur, device)
        remaining = store.ttl(key)
        if remaining <= 0:
            raise HTTPException(401)
        return {"wallets": items, "expiresIn": remaining, "canManage": management}

    @app.post("/v1/session/logout")
    def logout(request: Request):
        with transaction() as cur:
            key, _, _ = authorize(cur, request, "logout")
        store.delete(key)
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict")
        return response


class DeviceOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal[
        "devices", "revoke_device", "revoke_grant", "revoke_all", "revoke_others"
    ]
    target: str = Field(default="", pattern="^([A-Za-z0-9_-]{32})?$")
    grant: str = Field(default="", pattern="^([a-f0-9]{64})?$")


class DeviceConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    challenge: str = Field(pattern="^[A-Za-z0-9_-]{43}$")
    credential: dict


def can_manage(cur, device):
    cur.execute(
        "select can_manage from wallet_device_info where device_id=?", (device,)
    )
    row = cur.fetchone()
    return bool(row and row[0] == 1)


def device_view(cur, owner, current):
    if not can_manage(cur, current):
        raise HTTPException(403)
    cur.execute(
        """select d.device_id,d.label,d.thumbprint,i.can_manage,i.created_at,i.last_login
        from wallet_devices d left join wallet_device_info i on d.device_id=i.device_id
        where d.owner_id=? and d.revoked_at is null and d.network=? order by d.device_id""",
        (owner, NETWORK),
    )
    devices = {
        k: {
            "label": name,
            "fingerprint": fp[:12],
            "manager": bool(m),
            "created": str(c)[:16] if c else None,
            "login": str(l)[:16] if l else None,
            "grants": [],
            "hidden": 0,
        }
        for k, name, fp, m, c, l in cur.fetchall()
    }
    if current not in devices:
        raise HTTPException(401)
    cur.execute(
        f"""select g.device_id,g.wallet_id,g.address_snapshot,g.permission,b.wallet_id,w.free_wallet,w.use_pin
      from wallet_device_access g join wallet_devices d on d.device_id=g.device_id
      join {WALLETS} w on w.id=g.wallet_id and w.user_id=d.owner_id
      left join wallet_backup_access b on b.device_id=g.device_id and b.wallet_id=g.wallet_id
      where d.owner_id=? and d.network=? and d.revoked_at is null and w.need_delete=0
      and g.address_snapshot=w.public_key and g.permission in ('view','inbox','payment','pay_swap') order by g.wallet_id""",
        (owner, NETWORK),
    )
    rows = cur.fetchall()
    visible = {i for k, i, *_ in rows if k == current}
    grants = {}
    for k, i, a, p, b, free, pin in rows:
        if i not in visible:
            devices[k]["hidden"] += 1
            continue
        gid = hashlib.sha256(f"{k}:{i}:{a}".encode()).hexdigest()
        grants[(k, gid)] = str(i)
        devices[k]["grants"].append(
            {"id": gid, "address": a, "permissions": capabilities(a, free, pin, p, b)}
        )
    return devices, grants


def capabilities(a, free, pin, permission, backup):
    result = ["view"]
    if MAINNET and not operations_enabled():
        return result
    if (
        permission in ("payment", "pay_swap")
        and free == 1
        and pin == 0
        and (MAINNET or a in signer_addresses())
    ):
        result.append("payment")
        if permission == "pay_swap":
            result.append("swap")
    if (MAINNET or pin == 10) and free == 0:
        if permission == "inbox":
            result.append("inbox")
        if backup and not MAINNET:
            result.append("backup")
    return result


def install_devices(app, store, authorize, session):
    @app.post("/v1/devices/options")
    def options(body: DeviceOptions, request: Request):
        action, target, gid = body.action, body.target, body.grant
        binding = f".{action}.{target}.{gid}"
        with transaction() as cur:
            sk, current, owner = authorize(cur, request, "devices", binding)
            version = owner_epoch(cur, owner)
            devices, grants = device_view(cur, owner, current)
            if action == "devices":
                return {"current": current, "devices": devices}
            if action in ("revoke_all", "revoke_others"):
                if target or gid:
                    raise HTTPException(422)
            elif (
                target not in devices
                or (action == "revoke_grant" and (target, gid) not in grants)
                or (action == "revoke_device" and gid)
            ):
                raise HTTPException(404)
            challenge = secrets.token_urlsafe(32)
            store.set(
                "device-action:" + challenge,
                json.dumps([sk, version, action, target, gid, list(devices)]),
                ex=60,
            )
            return {"challenge": challenge, "credential": identity(cur, current)[3]}

    @app.post("/v1/devices/finish")
    def finish(body: DeviceConfirmation, request: Request):
        sk, (current, owner, epoch) = session(request)
        raw = store.getdel("device-action:" + body.challenge)
        if not raw:
            raise HTTPException(410)
        prior, version, action, target, gid, keys = json.loads(raw)
        if sk != prior:
            raise HTTPException(403)
        with transaction() as cur:
            if owner_epoch(cur, owner) != version:
                raise HTTPException(409)
            live, current_epoch, _, *cred = identity(cur, current)
            if (live, current_epoch) != (owner, epoch):
                raise HTTPException(401)
            devices, grants = device_view(cur, owner, current)
            if keys != list(devices) or (gid and (target, gid) not in grants):
                raise HTTPException(409)
            verify_user(cur, current, body.credential, body.challenge, *cred)
            manage_locked(
                cur,
                owner,
                action,
                current if action == "revoke_others" else target,
                [grants[target, gid]] if gid else [],
            )
        disconnected = action == "revoke_all" or (
            action == "revoke_device" and target == current
        )
        if disconnected:
            store.delete(sk)
        return {"disconnected": disconnected}
