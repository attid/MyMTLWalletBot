"""Mainnet personal keys. Only ciphertext and a public recipient enter this service."""

import hashlib
import json
import secrets
import time
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

import diagnostics as diag
from registry import owner_epoch, transaction
from sessions import DeviceConfirmation, identity, verify_user


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    grant: str = Field(pattern="^[a-f0-9]{64}$")
    action: Literal["local", "remote", "fetch", "remove"]
    recipient: str = Field(pattern="^[a-zA-Z0-9_-]{563}$")
    digest: str = Field(pattern="^[a-f0-9]{64}$")


def access(cur, owner, device, gid):
    cur.execute(
        """select w.id,w.public_key,g.grant_version from wallet_public_accounts w
    join wallet_device_access g on g.wallet_id=w.id and g.address_snapshot=w.public_key
    where w.user_id=? and g.device_id=? and g.permission='inbox'
    and w.free_wallet=0 and w.use_pin in (0,1,2)""",
        (owner, device),
    )
    for i, address, version in cur.fetchall():
        if hashlib.sha256(f"{device}:{i}:{address}".encode()).hexdigest() == gid:
            return [i, address, version]
    raise HTTPException(403)


def install(app, store, session, authorize):
    @app.post("/v1/container/options")
    def options(body: Options, request: Request):
        diag.event("containers.options", level=10)
        binding = f".{body.grant}.{body.action}.{body.recipient}.{body.digest}"
        with transaction() as cur:
            key, device, owner = authorize(cur, request, "container", binding)
            grant = access(cur, owner, device, body.grant)
            cid = identity(cur, device)[3]
        challenge = secrets.token_urlsafe(32)
        store.set(
            "wrap:" + challenge, json.dumps([key, grant, body.model_dump()]), ex=60
        )
        return {"challenge": challenge, "credential": cid}

    @app.post("/v1/container/finish")
    def finish(body: DeviceConfirmation, request: Request):
        diag.event("containers.finish", level=10)
        key, (device, owner, epoch) = session(request)
        saved = store.getdel("wrap:" + body.challenge)
        if not saved:
            raise HTTPException(410)
        prior, grant, params = json.loads(saved)
        if key != prior:
            raise HTTPException(403)
        op = Options(**params)
        now = int(time.time())
        with transaction() as cur:
            owner_epoch(cur, owner)
            live, ver, _, *cred = identity(cur, device)
            if (live, ver) != (owner, epoch) or grant != access(
                cur, owner, device, op.grant
            ):
                raise HTTPException(403)
            verify_user(cur, device, body.credential, body.challenge, *cred)
            i, address, version = grant
            if op.action in ("remote", "local", "remove"):
                cur.execute(
                    "delete from wallet_wrap_requests where device_id=? and wallet_id=?",
                    (device, i),
                )
                if op.action == "remove":
                    cur.execute(
                        "delete from wallet_containers where device_id=? and wallet_id=?",
                        (device, i),
                    )
                    return {"removed": True}
                rid = secrets.token_urlsafe(24)
                cur.execute(
                    "insert into wallet_wrap_requests(rid,device_id,wallet_id,grant_version,destination,recipient,expires_at) values(?,?,?,?,?,?,?)",
                    (rid, device, i, version, op.action, op.recipient, now + 300),
                )
                return {"rid": rid}
            cur.execute(
                """select ciphertext,destination from wallet_containers where device_id=? and wallet_id=? and address_snapshot=? and grant_version=? and recipient=? and (expires_at is null or expires_at>?)""",
                (device, i, address, version, op.recipient, now),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(404)
            if row[1] == "local":
                cur.execute(
                    "delete from wallet_containers where device_id=? and wallet_id=?",
                    (device, i),
                )
            return {"ciphertext": row[0], "mode": row[1]}
