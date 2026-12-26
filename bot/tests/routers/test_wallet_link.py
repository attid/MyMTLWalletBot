import json
from unittest.mock import AsyncMock
import pytest
from routers.wallet_link import make_router
from tests.conftest import (
    create_message_update,
    create_callback_update,
    get_telegram_request,
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "selected,action",
    [
        ("7", "approve"),
        ("8", "approve"),
        ("8", "approve_payment"),
        ("9", "approve_inbox"),
    ],
)
async def test_private_selection(
    mock_telegram, router_app_context, router_bot, selected, action
):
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
                "8": {"address": "G" + "B" * 55, "kind": "бесплатный", "payment": True},
                "9": {"address": "G" + "C" * 55, "kind": "просмотр", "inbox": True},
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
    await feed(create_callback_update(123, "wl:" + rid + ":" + selected, 2))
    markup = next(
        r["data"]["reply_markup"]
        for r in reversed(mock_telegram)
        if "reply_markup" in r["data"]
    )
    assert ("approve_payment" in markup) == (selected == "8")
    assert ("approve_inbox" in markup) == (selected == "9")
    await feed(create_callback_update(123, "wl:" + rid + ":" + action, 3))
    assert events[-1] == (rid, 123, action, [selected])
    await feed(create_callback_update(123, "wl:" + rid + ":approve", 4))
    assert len(events) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path,expected",
    [([0, 0], "revoke_grant"), ([0, 1], "revoke_device"), ([1], "revoke_all")],
)
async def test_device_confirmation(
    mock_telegram, router_app_context, router_bot, path, expected
):
    actions = []

    async def call(req, owner, action, ids):
        assert owner == 123
        if action == "devices":
            return {
                "devices": {
                    "x" * 32: {
                        "label": "Phone",
                        "fingerprint": "abcdef",
                        "grants": {"9": "G" + "A" * 55},
                    }
                }
            }
        actions.append((action, req, ids))
        return {"state": "revoked"}

    dp = router_app_context.dispatcher
    dp.include_router(make_router(call))

    async def feed(update):
        await dp.feed_update(
            router_bot, update, session=AsyncMock(), app_context=router_app_context
        )

    def button(index):
        data = next(
            r["data"] for r in reversed(mock_telegram) if "reply_markup" in r["data"]
        )
        return json.loads(data["reply_markup"])["inline_keyboard"][index][0][
            "callback_data"
        ]

    await feed(create_message_update(123, "/walletdevices"))
    for i, index in enumerate(path):
        await feed(create_callback_update(123, button(index), i + 2))
    assert not actions
    confirm = button(0)
    await feed(create_callback_update(123, button(1), 5))
    await feed(create_callback_update(123, confirm, 6))
    assert not actions
    for i, index in enumerate(path):
        await feed(create_callback_update(123, button(index), i + 7))
    confirm = button(0)
    await feed(create_callback_update(123, confirm, 10))
    await feed(create_callback_update(123, confirm, 11))
    assert actions == [
        (
            expected,
            ("0" if expected == "revoke_all" else "x") * 32,
            ["9"] if expected == "revoke_grant" else [],
        )
    ]


@pytest.mark.asyncio
async def test_testnet_payment_commands(mock_telegram, router_app_context, router_bot):
    rid = "x" * 32
    calls = []

    async def call(req, owner, action, ids):
        calls.append((req, owner, action, ids))
        return {
            "requestId": rid,
            "state": "cancelled" if action == "cancel_request" else "pending",
            "txHash": "a" * 64,
        }

    dp = router_app_context.dispatcher
    dp.include_router(make_router(call))
    args = ["G" + "A" * 55, "G" + "B" * 55, "0.125"]
    for i, command in enumerate(
        ["/pwapay " + " ".join(args), "/pwastatus " + rid, "/pwacancel " + rid]
    ):
        await dp.feed_update(
            router_bot,
            create_message_update(123, command, i + 1),
            session=AsyncMock(),
            app_context=router_app_context,
        )
        assert ["На подпись", "Ожидает подписи", "Отменено"][i] in next(
            r["data"]["text"] for r in reversed(mock_telegram) if "text" in r["data"]
        )
    assert calls == [
        ("", 123, "create_request", args),
        (rid, 123, "request_status", []),
        (rid, 123, "cancel_request", []),
    ]
