"""Run against a disposable Redis instance only."""

import asyncio
import os
import secrets
import pytest
from redis.asyncio import Redis
from shared.constants import (
    REDIS_TX_PREFIX,
    FIELD_STATUS,
    FIELD_USER_ID,
    FIELD_UNSIGNED_XDR,
    FIELD_WALLET_ADDRESS,
    STATUS_PENDING,
    QUEUE_TX_SIGNED,
)
from stellar_sdk import Network, Keypair, Account, Asset, TransactionBuilder
from shared.claim import claim


@pytest.mark.asyncio
async def test_telegram_race(monkeypatch):
    from infrastructure.services.pwa_requests import pending, offer
    from other import faststream_tools

    url = os.getenv("MMWB_TEST_ISOLATED_REDIS")
    if not url:
        pytest.skip("requires disposable Redis")
    async with Redis.from_url(url) as redis:
        assert await redis.dbsize() == 0
        monkeypatch.setattr(faststream_tools, "REDIS_CLIENT", redis)
        signer = Keypair.random()
        source = signer.public_key
        tx = (
            TransactionBuilder(
                Account(source, 1), Network.PUBLIC_NETWORK_PASSPHRASE, 100
            )
            .append_payment_op(Keypair.random().public_key, Asset.native(), "1")
            .set_timeout(120)
            .build()
        )
        raw = tx.to_xdr()
        tx.sign(signer)
        signed = tx.to_xdr()
        for _ in range(20):
            rid = "42_" + secrets.token_hex(10)
            key = REDIS_TX_PREFIX + rid
            await redis.hset(
                key,
                mapping={
                    FIELD_STATUS: STATUS_PENDING,
                    FIELD_USER_ID: "42",
                    FIELD_UNSIGNED_XDR: raw,
                    FIELD_WALLET_ADDRESS: source,
                },
            )
            await redis.expire(key, 60)
            assert not await offer(42, rid, source, "wrong", {})
            assert await offer(42, rid, source, raw, {})
            body = {"owner": 42, "addresses": [source]}
            assert not (await pending(dict(body, addresses=[])))["items"]
            item = (await pending(body))["items"][0]
            body.update(requestId=item["requestId"], signedXdr=signed)
            assert not await claim(redis, rid, 42, "wrong", signed)
            assert not await claim(redis, rid, 43, raw, signed)
            await redis.set("pwa:pending:42", "replaced", ex=60)
            assert not await claim(redis, rid, 42, raw, signed, pwa=True)
            await redis.set("pwa:pending:42", rid, ex=60)
            await redis.hdel(key, "pwa")
            assert not await claim(redis, rid, 42, raw, signed, pwa=True)
            await redis.hset(key, "pwa", "submit")
            assert await redis.llen(QUEUE_TX_SIGNED) == 0
            if _ == 0:
                changed = (
                    TransactionBuilder(
                        Account(source, 1), Network.PUBLIC_NETWORK_PASSPHRASE, 100
                    )
                    .append_payment_op(Keypair.random().public_key, Asset.native(), "2")
                    .set_timeout(120)
                    .build()
                )
                changed.sign(signer)
                with pytest.raises(ValueError):
                    await pending(dict(body, signedXdr=changed.to_xdr()))
                assert await redis.llen(QUEUE_TX_SIGNED) == 0
                assert (await pending(body))["state"] == "accepted"
                assert not await claim(redis, rid, 42, raw, signed)
            else:
                results = await asyncio.gather(
                    pending(body),
                    claim(redis, rid, 42, raw, signed),
                    return_exceptions=True,
                )
                assert (
                    sum(
                        int(
                            isinstance(r, dict)
                            and r.get("state") == "accepted"
                            or r == 1
                        )
                        for r in results
                    )
                    == 1
                )
            assert await faststream_tools.clear_pending_tx(42, redis) == 0
            assert await redis.exists(key)
            assert await redis.llen(QUEUE_TX_SIGNED) == 1
            await redis.delete(key, "pwa:pending:42", QUEUE_TX_SIGNED)
