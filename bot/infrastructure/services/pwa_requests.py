"""Only explicitly published Telegram transactions can be answered by PWA."""

import hashlib
import time
from stellar_sdk import Keypair, Network, TransactionEnvelope
from shared.claim import claim
from shared.constants import (
    REDIS_TX_PREFIX,
    FIELD_STATUS,
    STATUS_PENDING,
    FIELD_USER_ID,
    FIELD_WALLET_ADDRESS,
    FIELD_UNSIGNED_XDR,
)
from other import faststream_tools


async def pending(body: dict) -> dict:
    redis = faststream_tools.REDIS_CLIENT
    if redis is None:
        raise ValueError
    owner = int(body["owner"])
    ref = await redis.get(f"pwa:pending:{owner}")
    if not ref:
        return {"items": []}
    tx_id = ref.decode()
    key = REDIS_TX_PREFIX + tx_id
    data = {k.decode(): v.decode() for k, v in (await redis.hgetall(key)).items()}
    if (
        data.get(FIELD_STATUS) != STATUS_PENDING
        or data.get(FIELD_USER_ID) != str(owner)
        or data.get("pwa") != "submit"
    ):
        return {"items": []}
    source = data[FIELD_WALLET_ADDRESS]
    if source not in body["addresses"]:
        return {"items": []}
    raw = data[FIELD_UNSIGNED_XDR]
    tx = TransactionEnvelope.from_xdr(raw, Network.PUBLIC_NETWORK_PASSPHRASE)
    if (
        tx.transaction.source.account_id != source
        or tx.to_xdr() != raw
        or len(raw) > 24000
    ):
        return {"items": []}
    expiry = int(time.time()) + await redis.ttl(key)
    bounds = (
        tx.transaction.preconditions.time_bounds
        if tx.transaction.preconditions
        else None
    )
    if bounds and bounds.max_time:
        expiry = min(expiry, bounds.max_time)
    if expiry <= time.time():
        return {"items": []}
    rid = "tg." + hashlib.sha256(tx_id.encode()).hexdigest()[:29]
    item = dict(
        requestId=rid,
        source=source,
        network="mainnet",
        purpose="telegram",
        unsignedXdr=raw,
        txHash=tx.hash_hex(),
        expires=expiry,
        state="pending",
    )
    if "signedXdr" not in body:
        return {"items": [item]}
    signed = body["signedXdr"]
    if body["requestId"] != rid:
        raise ValueError
    envelope = TransactionEnvelope.from_xdr(signed, Network.PUBLIC_NETWORK_PASSPHRASE)
    signature = envelope.signatures[-1]
    signer = Keypair.from_public_key(source)
    signer.verify(tx.hash(), signature.signature)
    if signer.signature_hint() != signature.signature_hint:
        raise ValueError
    tx.signatures.append(signature)
    if tx.to_xdr() != signed:
        raise ValueError
    if not await claim(redis, tx_id, owner, raw, signed, pwa=True):
        raise ValueError
    return {**item, "state": "accepted"}


async def offer(owner, tx_id, source, raw, data):
    from shared.constants import FIELD_FSM_AFTER_SEND, FIELD_SUCCESS_MSG
    from redis.exceptions import WatchError

    redis = faststream_tools.REDIS_CLIENT
    if redis is None or not raw or len(raw) > 24000:
        return False
    key = REDIS_TX_PREFIX + tx_id
    async with redis.pipeline() as pipe:
        try:
            await pipe.watch(key)
            ttl = await pipe.ttl(key)
            if ttl <= 0 or await pipe.hmget(
                key,
                FIELD_STATUS,
                FIELD_USER_ID,
                FIELD_UNSIGNED_XDR,
                FIELD_WALLET_ADDRESS,
            ) != [
                STATUS_PENDING.encode(),
                str(owner).encode(),
                raw.encode(),
                source.encode(),
            ]:
                return False
            mapping = {"pwa": "submit"}
            for field, name in [
                (FIELD_FSM_AFTER_SEND, "fsm_after_send"),
                (FIELD_SUCCESS_MSG, "success_msg"),
            ]:
                if data.get(name):
                    mapping[field] = data[name]
            pipe.multi()
            pipe.hset(key, mapping=mapping)
            pipe.set(f"pwa:pending:{owner}", tx_id, ex=ttl)
            await pipe.execute()
            return True
        except WatchError:
            return False
