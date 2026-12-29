"""Single-copy Testnet recovery. No recovery sessions or Telegram tokens."""

import base64
import hashlib
import json
import secrets
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from webauthn import verify_authentication_response, verify_registration_response
from webauthn.helpers.exceptions import WebAuthnException

import diagnostics as diag
from registry import owner_epoch, transaction
from sessions import decode, identity, verify_user
from web_origin import ORIGIN, RP_ID


def encode(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def validate(box, owner, device, address):
    try:
        row = json.loads(box)
        if (
            not isinstance(row, list)
            or len(row) != 11
            or not all(isinstance(x, str) for x in row)
            or json.dumps(row, separators=(",", ":")) != box
        ):
            raise ValueError
        if row[:6] != [
            "mtl-remote-v1",
            "A256GCM",
            "stellar-testnet",
            owner,
            device,
            address,
        ]:
            raise ValueError
        for val, size in zip(row[6:], (16, 12, 72, 12, 48), strict=True):
            raw = decode(val)
            if len(raw) != size or encode(raw) != val:
                raise ValueError
        return row[6]
    except (ValueError, TypeError, RecursionError):
        raise HTTPException(422) from None


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Options(Model):
    grantId: str = Field(pattern="^[0-9a-f]{64}$")
    action: Literal["list", "save", "delete"]
    boxHash: str = Field(default="", pattern="^([A-Za-z0-9_-]{43})?$")
    copyId: str = Field(default="", pattern="^([A-Za-z0-9_-]{22})?$")


class Assertion(Model):
    challenge: str = Field(pattern="^[A-Za-z0-9_-]{43}$")
    credential: dict


class Finish(Assertion):
    box: str = Field(default="", max_length=1024)
    registration: dict | None = None


def grant(cur, owner, device, gid):
    owner_epoch(cur, owner)
    live, epoch, _, cid, ck, count = identity(cur, device)
    if owner != live:
        raise HTTPException(403)
    cur.execute(
        """select w.id,w.public_key,g.grant_version from wallet_device_access g
    join wallet_backup_access b on b.device_id=g.device_id and b.wallet_id=g.wallet_id
    join mymtlwalletbot w on w.id=g.wallet_id where g.device_id=? and w.user_id=?
    and w.need_delete=0 and w.free_wallet=0 and w.use_pin=10
    and w.public_key=g.address_snapshot and g.permission in ('view','inbox')""",
        (device, owner),
    )
    for wallet, a, v in cur.fetchall():
        if digest(f"{device}:{wallet}:{a}") == gid:
            return a, [epoch, v], (cid, ck, count)
    raise HTTPException(404)


def install(app, store, session, authorize):
    def rate(name):
        n = store.incr("backup-rate:" + name)
        if n == 1:
            store.expire("backup-rate:" + name, 60)
        if n > 60:
            raise HTTPException(429)

    @app.post("/v1/backups/options")
    def options(body: Options, request: Request):
        diag.event("backups.options", level=10)
        with transaction() as cur:
            sk, device, owner = authorize(
                cur,
                request,
                "backup",
                "."
                + digest(
                    body.action
                    + "."
                    + body.grantId
                    + "."
                    + body.copyId
                    + "."
                    + body.boxHash
                ),
            )
            rate(device)
            a, version, cred = grant(cur, owner, device, body.grantId)
            ref = encode(hashlib.sha256(f"backup:{owner}:{a}".encode()).digest())
            if body.action == "list":
                cur.execute(
                    "select copy_id from wallet_backups where owner_id=? and address_snapshot=?",
                    (owner, a),
                )
                return {"owner": ref, "ids": [r[0] for r in cur.fetchall()]}
            if body.action == "save":
                if not body.boxHash or body.copyId:
                    raise HTTPException(422)
                copy = ""
            else:
                if not body.copyId or body.boxHash:
                    raise HTTPException(422)
                copy = body.copyId
            challenge = secrets.token_urlsafe(32)
            registration = secrets.token_urlsafe(32)
            store.set(
                "backup:" + challenge,
                json.dumps(
                    [sk, body.grantId, version, copy, body.boxHash, registration]
                ),
                ex=120,
            )
            return {
                "challenge": challenge,
                "registration": registration,
                "credential": cred[0],
            }

    @app.post("/v1/backups/finish")
    def finish(body: Finish, request: Request):
        diag.event("backups.finish", level=10)
        sk, (device, owner, epoch) = session(request)
        raw = store.getdel("backup:" + body.challenge)
        if not raw:
            raise HTTPException(410)
        prior, gid, version, copy, expected, registration = json.loads(raw)
        if prior != sk or epoch != version[0]:
            raise HTTPException(403)
        with transaction() as cur:
            a, current, cred = grant(cur, owner, device, gid)
            if version != current:
                raise HTTPException(403)
            verify_user(cur, device, body.credential, body.challenge, *cred)
            box = body.box
            if expected != (
                encode(hashlib.sha256(box.encode()).digest()) if box else ""
            ):
                raise HTTPException(403)
            if not box:
                cur.execute(
                    "delete from wallet_backups where copy_id=? and owner_id=? and address_snapshot=?",
                    (copy, owner, a),
                )
                if cur.rowcount != 1:
                    raise HTTPException(404)
                return {"deleted": True}
            ref = encode(hashlib.sha256(f"backup:{owner}:{a}".encode()).digest())
            copy = validate(box, ref, device, a)
            try:
                reg = verify_registration_response(
                    credential=body.registration,
                    expected_challenge=decode(registration),
                    expected_rp_id=RP_ID,
                    expected_origin=ORIGIN,
                    require_user_verification=True,
                )
            except (WebAuthnException, ValueError, TypeError, KeyError, AttributeError):
                raise HTTPException(403) from None
            cid = hashlib.sha256(reg.credential_id).hexdigest()
            cur.execute(
                "select payload,credential_hash from wallet_backups where copy_id=?",
                (copy,),
            )
            old = cur.fetchone()
            if old and old != (box, cid):
                raise HTTPException(409)
            if not old:
                cur.execute(
                    "insert into wallet_backups(copy_id,owner_id,address_snapshot,credential_hash,credential_key,sign_count,payload) values(?,?,?,?,?,?,?)",
                    (
                        copy,
                        owner,
                        a,
                        cid,
                        encode(reg.credential_public_key),
                        reg.sign_count,
                        box,
                    ),
                )
            return {"id": copy}

    @app.post("/v1/backups/recover")
    def recover():
        diag.event("backups.recover", level=10)
        rate("recovery")
        challenge = secrets.token_urlsafe(32)
        store.set("recover:" + challenge, "1", ex=60)
        return {"challenge": challenge}

    @app.post("/v1/backups/download")
    def download(body: Assertion):
        diag.event("backups.download", level=10)
        if not store.getdel("recover:" + body.challenge):
            raise HTTPException(410)
        with transaction() as cur:
            try:
                cid = hashlib.sha256(decode(body.credential["rawId"])).hexdigest()
                cur.execute(
                    "select copy_id,credential_key,sign_count,payload from wallet_backups where credential_hash=? with lock",
                    (cid,),
                )
                row = cur.fetchone()
                if not row:
                    raise HTTPException(403)
                copy, ck, count, box = row
                result = verify_authentication_response(
                    credential=body.credential,
                    expected_challenge=decode(body.challenge),
                    expected_rp_id=RP_ID,
                    expected_origin=ORIGIN,
                    credential_public_key=decode(ck),
                    credential_current_sign_count=count,
                    require_user_verification=True,
                )
                if hashlib.sha256(result.credential_id).hexdigest() != cid:
                    raise HTTPException(403)
            except (WebAuthnException, ValueError, TypeError, KeyError, AttributeError):
                raise HTTPException(403) from None
            cur.execute(
                "update wallet_backups set sign_count=? where copy_id=?",
                (result.new_sign_count, copy),
            )
            return {"box": box}
