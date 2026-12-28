"""Accept a signing response only if the original transaction is still pending."""

from shared.constants import (
    REDIS_TX_PREFIX,
    FIELD_STATUS,
    FIELD_SIGNED_XDR,
    FIELD_USER_ID,
    FIELD_UNSIGNED_XDR,
    STATUS_PENDING,
    STATUS_SIGNED,
    QUEUE_TX_SIGNED,
)
from shared.schemas import TxSignedMessage


async def claim(redis, tx_id, owner, raw, signed, *, pwa: bool = False):
    event = TxSignedMessage(tx_id=tx_id, user_id=owner)
    return await redis.eval(
        """
        if redis.call('HGET',KEYS[1],ARGV[1])~=ARGV[2]
        or redis.call('HGET',KEYS[1],ARGV[3])~=ARGV[4]
        or redis.call('HGET',KEYS[1],ARGV[5])~=ARGV[6]
        then return 0 end
        if ARGV[11]=='1' and (redis.call('GET',KEYS[3])~=ARGV[12]
            or redis.call('HGET',KEYS[1],'pwa')~='submit')
        then return 0 end
        redis.call('LPUSH',KEYS[2],ARGV[10])
        redis.call('HSET',KEYS[1],ARGV[1],ARGV[7],ARGV[8],ARGV[9])
        return 1
    """,
        3,
        REDIS_TX_PREFIX + tx_id,
        QUEUE_TX_SIGNED,
        f"pwa:pending:{owner}",
        FIELD_STATUS,
        STATUS_PENDING,
        FIELD_USER_ID,
        str(owner),
        FIELD_UNSIGNED_XDR,
        raw,
        STATUS_SIGNED,
        FIELD_SIGNED_XDR,
        signed,
        event.model_dump_json(),
        int(pwa),
        tx_id,
    )
