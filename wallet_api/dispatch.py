#!/usr/bin/env python3
"""One-shot Horizon dispatcher. Never replay on uncertain delivery."""

import json
import time

import httpx
import redis
from fastapi import HTTPException

import diagnostics as diag
from inbox import QUEUE, verify
from web_origin import MAINNET, operations_enabled


def deliver(store, key, signed):
    raw = store.get(key)
    if not raw:
        return
    item = json.loads(raw)
    if item["state"] != "queued":
        return
    item["state"] = "sending"
    if not store.eval(
        """if redis.call('GET',KEYS[1])~=ARGV[1] then return 0 end
        redis.call('SET',KEYS[1],ARGV[2],'KEEPTTL')
        return 1""",
        1,
        key,
        raw,
        json.dumps(item),
    ):
        return
    try:
        verify(item, signed)
        if time.time() >= item["expires"]:
            raise HTTPException(410)
        r = httpx.post(
            "https://horizon.stellar.org/transactions"
            if MAINNET
            else "https://horizon-testnet.stellar.org/transactions",
            data={"tx": signed},
            timeout=25,
            trust_env=False,
        )
        item["state"] = "unknown"
        if r.status_code == 400:
            item["state"] = "rejected"
        elif r.status_code == 200:
            result = r.json()
            if result["hash"] == item["txHash"] and result["successful"] is True:
                item["state"] = "sent"
    except HTTPException:
        item["state"] = "rejected"
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
        diag.event("dispatch.failed", error=exc, level=40)
        item["state"] = "unknown"
    diag.event(
        "dispatch." + item["state"],
        rid=key,
        level=40 if item["state"] == "unknown" else 20,
    )
    store.set(key, json.dumps(item), ex=600, xx=True)


if __name__ == "__main__":
    if MAINNET:
        if not operations_enabled():
            raise RuntimeError("Mainnet inbox disabled")
        from link import redis_password

        store = diag.Redis(
            host="wallet-redis", password=redis_password(), decode_responses=True
        )
    else:
        store = diag.Redis(host="redis", decode_responses=True)
    # Single dispatcher. Recover the reserved job before claiming another.
    diag.event("dispatch.ready")
    processing = QUEUE + ":processing"
    while True:
        try:
            job = store.lindex(processing, -1) or store.brpoplpush(QUEUE, processing)
            key, signed = json.loads(job)
            deliver(store, key, signed)
            # A crash after claiming the POST leaves an uncertain outcome.
            # Preserve its hash for lookup instead of re-sending the payment.
            store.eval(
                """
                local raw=redis.call('GET',KEYS[1])
                if raw then
                  local item=cjson.decode(raw)
                  if item.state=='sending' then
                    item.state='unknown'
                    redis.call('SET',KEYS[1],cjson.encode(item),'KEEPTTL')
                  end
                end
                redis.call('LREM',KEYS[2],1,ARGV[1])
            """,
                2,
                key,
                processing,
                job,
            )
        except redis.RedisError as exc:
            diag.event("dispatch.redis_failed", error=exc, level=40)
            time.sleep(2)
