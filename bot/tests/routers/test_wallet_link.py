from unittest.mock import AsyncMock
import pytest
from routers.wallet_link import make_router
from tests.conftest import (
    create_message_update,
    create_callback_update,
    get_telegram_request,
)


@pytest.mark.asyncio
async def test_private_selection(mock_telegram, router_app_context, router_bot):
    rid = "a" * 32
    events = []

    async def call(req, owner, action, ids):
        events.append((req, owner, action, ids))
        return {
            "code": "123456",
            "fingerprint": "d" * 64,
            "label": "Laptop",
            "available": {
                "7": {"address": "G" + "A" * 55, "kind": "платный"},
                "8": {"address": "G" + "B" * 55, "kind": "бесплатный"},
            },
        }

    dp = router_app_context.dispatcher
    dp.include_router(make_router(call))

    async def feed(update):
        await dp.feed_update(
            router_bot, update, session=AsyncMock(), app_context=router_app_context
        )

    await feed(create_message_update(123, "/linkwallet " + rid))
    assert "123456" in str(get_telegram_request(mock_telegram, "sendMessage"))
    await feed(create_callback_update(123, "wl:" + rid + ":7", 2))
    await feed(create_callback_update(123, "wl:" + rid + ":approve", 3))
    assert events[-1] == (rid, 123, "approve", ["7"])
    await feed(create_callback_update(123, "wl:" + rid + ":approve", 4))
    assert len(events) == 4
