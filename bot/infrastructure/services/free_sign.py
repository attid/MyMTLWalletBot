"""Internal Mainnet listener. The device service can redeem a short-lived approval."""

import asyncio
import re
import ssl
import time

from aiohttp import web
from sqlalchemy import text
from stellar_sdk import Keypair, Network
from stellar_sdk.operation import Payment

from core.domain.free_wallet_rules import FREE_WALLET_LIMIT
from db.db_pool import DatabasePool
from other.stellar_tools import _decrypt_wallet_secret
from other.stellar_xdr import canonical_free_operation


async def redeem(pool: DatabasePool, rid: str, raw: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{32}", rid) or len(raw) > 2048:
        raise ValueError
    tx = canonical_free_operation(raw, None, Network.PUBLIC_NETWORK_PASSPHRASE)
    source = tx.transaction.source.account_id
    params = {"rid": rid, "digest": tx.hash_hex(), "source": source}
    async with pool.get_session() as session:
        # Serialize with device/grant revocations before reading key material.
        owner = (
            await session.execute(
                text("""
            select owner_id from wallet_owners where owner_id=(
              select d.owner_id from wallet_devices d join wallet_sign_requests r
              on r.device_id=d.device_id where r.request_id=:rid and r.tx_hash=:digest
            ) with lock"""),
                params,
            )
        ).scalar_one()
        params["owner"] = owner
        approval = (
            await session.execute(
                text("""
            select r.wallet_id,r.expires_at,g.permission from wallet_sign_requests r
            join wallet_devices d on d.device_id=r.device_id
            join wallet_device_access g on g.device_id=d.device_id and g.wallet_id=r.wallet_id
            where r.request_id=:rid and r.tx_hash=:digest and d.owner_id=:owner
            and d.revoked_at is null and d.network='mainnet'
            and g.address_snapshot=:source and g.grant_version=r.grant_version
            and not exists(select 1 from wallet_payments p where p.tx_hash=r.tx_hash or p.request_id=r.request_id)
            """),
                params,
            )
        ).one()
        if approval.permission != "pay_swap" and not (
            approval.permission == "payment"
            and isinstance(tx.transaction.operations[0], Payment)
        ):
            raise ValueError
        params.update(wallet=approval.wallet_id, limit_count=FREE_WALLET_LIMIT)
        wallet = (
            await session.execute(
                text("""
            select wallet_crypto_v2,secret_key from mymtlwalletbot
            where id=:wallet and user_id=:owner and public_key=:source
            and free_wallet=1 and use_pin=0 and need_delete=0
            and (select count(*) from mymtlwalletbot f where f.user_id=:owner
                and f.free_wallet=1 and f.need_delete=0)<=:limit_count with lock
            """),
                params,
            )
        ).one()
        if time.time() >= approval.expires_at:
            raise ValueError
        secret = await asyncio.to_thread(
            _decrypt_wallet_secret, wallet, user_password=str(owner)
        )
        if not secret:
            raise ValueError
        key = Keypair.from_secret(secret)
        if key.public_key != source or time.time() >= approval.expires_at:
            raise ValueError
        tx.sign(key)
        await session.execute(
            text("""insert into wallet_payments(request_id,device_id,wallet_id,tx_hash)
          select request_id,device_id,wallet_id,tx_hash from wallet_sign_requests where request_id=:rid and tx_hash=:digest"""),
            params,
        )
        await session.commit()
    return tx.to_xdr()


async def start_free_sign(pool: DatabasePool) -> web.AppRunner:
    async def handle(request: web.Request) -> web.Response:
        try:
            body = await request.json()
            signed = await redeem(pool, body["id"], body["xdr"])
        except Exception:
            raise web.HTTPForbidden() from None
        return web.json_response(
            {"signedXdr": signed}, headers={"Cache-Control": "no-store"}
        )

    async def telegram(request: web.Request) -> web.Response:
        from infrastructure.services.pwa_requests import pending

        try:
            result = await pending(await request.json())
        except Exception:
            raise web.HTTPForbidden() from None
        return web.json_response(result, headers={"Cache-Control": "no-store"})

    tls = ssl.create_default_context(
        ssl.Purpose.CLIENT_AUTH, cafile="/run/wallet-signer/ca.pem"
    )
    tls.verify_mode = ssl.CERT_REQUIRED
    tls.load_cert_chain("/run/wallet-signer/cert.pem", "/run/wallet-signer/key.pem")
    app = web.Application(client_max_size=65536)
    app.router.add_post("/telegram", telegram)
    app.router.add_post("/sign", handle)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", 8444, ssl_context=tls).start()
    return runner
