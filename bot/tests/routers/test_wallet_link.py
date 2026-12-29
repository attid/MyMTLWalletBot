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
        ("8", "approve_swap"),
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
    assert ("approve_swap" in markup) == (selected == "8")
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


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode,expected", [("save", "approve"), ("both", "approve_inbox")]
)
@pytest.mark.parametrize("management", [False, True])
async def test_per_address_backup_consent(
    mock_telegram, router_app_context, router_bot, mode, expected, management
):
    rid = "c" * 32
    approvals = []

    async def call(req, owner, action, ids, *, backup_ids=None, manage_devices=False):
        if action != "open":
            approvals.append((action, ids, backup_ids, manage_devices))
        return {
            "code": "123456",
            "fingerprint": "a" * 64,
            "label": "Mobile",
            "available": {
                i: {
                    "address": "G" + i * 55,
                    "kind": "просмотр",
                    "inbox": True,
                    "backup": i != "3",
                }
                for i in ("1", "2", "3")
            },
        }

    dp = router_app_context.dispatcher
    dp.include_router(make_router(call))

    async def feed(update):
        await dp.feed_update(
            router_bot, update, session=AsyncMock(), app_context=router_app_context
        )

    def buttons():
        data = next(
            r["data"] for r in reversed(mock_telegram) if "reply_markup" in r["data"]
        )
        return {
            b["callback_data"].split(":")[-1]: b["text"]
            for row in json.loads(data["reply_markup"])["inline_keyboard"]
            for b in row
        }

    async def click(action):
        await feed(
            create_callback_update(123, f"wl:{rid}:{action}", len(mock_telegram) + 1)
        )

    await feed(create_message_update(123, "/linkwallet " + rid))
    await click("all")
    assert buttons()["copy.1"] == "☐ Копии"
    assert "copy.3" not in buttons()
    await click("copy.3")
    assert "approve" in buttons()
    await click("copy.1")
    stale = next(k for k in buttons() if k.startswith("save."))
    assert "approve" not in buttons()
    await click("1")
    assert "copy.1" not in buttons()
    await click("1")
    assert buttons()["copy.1"] == "☐ Копии"
    await click("copy.2")
    assert buttons()["copy.2"] == "☑ Копии"
    assert buttons()["management"].startswith("☐")
    if management:
        previous = next(k for k in buttons() if k.startswith("save."))
        await click("management")
        await click(previous)
        assert buttons()["management"].startswith("☑")
    await click(stale)
    await click("approve")
    assert not approvals
    await click(next(k for k in buttons() if k.startswith(mode + ".")))
    assert approvals == [(expected, ["1", "2", "3"], ["2"], management)]


@pytest.mark.asyncio
async def test_mainnet_select_all_view_only(
    mock_telegram, router_app_context, router_bot
):
    rid = "b" * 32
    call = AsyncMock(
        return_value={
            "code": "934567",
            "fingerprint": "a" * 64,
            "label": "Phone",
            "available": {
                str(i): {
                    "address": "G" + "A" * 55,
                    "kind": "платный",
                    "payment": True,
                    "backup": True,
                    "inbox": True,
                }
                for i in (1, 2)
            },
        }
    )
    dp = router_app_context.dispatcher
    dp.include_router(make_router(call, mainnet=True))

    async def feed(update):
        await dp.feed_update(
            router_bot, update, session=AsyncMock(), app_context=router_app_context
        )

    await feed(create_message_update(123, "/linkwallet " + rid))
    assert "Mainnet" in str(get_telegram_request(mock_telegram, "sendMessage"))
    await feed(create_callback_update(123, "wl:" + rid + ":all", 2))
    markup = next(
        r["data"]["reply_markup"]
        for r in reversed(mock_telegram)
        if "reply_markup" in r["data"]
    )
    buttons = json.loads(markup)["inline_keyboard"]
    assert "GAAA…AAAA" in buttons[0][0]["text"]
    assert "платный" not in buttons[0][0]["text"]
    assert ":approve" in markup
    assert not any(
        action in markup
        for action in ("approve_payment", "approve_swap", "approve_inbox", "copy.")
    )
    await feed(create_callback_update(123, "wl:" + rid + ":approve", 3))
    call.assert_awaited_with(rid, 123, "approve", ["1", "2"])
    assert "Вернитесь в MTL Wallet" in str(mock_telegram[-1])


@pytest.mark.asyncio
async def test_pwa_deep_links(
    mock_telegram, router_app_context, router_bot, monkeypatch
):
    from types import SimpleNamespace
    from routers import wallet_container

    rid = "a" * 32
    call = AsyncMock(
        return_value=dict(
            code="123456", fingerprint="a" * 64, label="test", available={}
        )
    )
    dp = router_app_context.dispatcher
    dp.include_router(make_router(call, mainnet=True, operations=True))

    async def feed(text):
        await dp.feed_update(
            router_bot,
            create_message_update(123, text),
            session=AsyncMock(),
            app_context=router_app_context,
        )

    await feed("/start pwa_" + rid)
    call.assert_awaited_once_with(rid, 123, "open", [])
    row = SimpleNamespace(
        rid=rid,
        device_id="d",
        public_key="G" + "B" * 55,
        recipient="a",
        destination="remote",
        use_pin=2,
    )
    monkeypatch.setattr(wallet_container, "lookup", AsyncMock(return_value=row))
    issue = AsyncMock(return_value=True)
    monkeypatch.setattr(wallet_container, "issue", issue)
    await feed("/start key_" + rid)
    await feed("invalid")
    issue.assert_not_called()
    await feed("/start key_" + rid)
    await feed(wallet_container.code(row))
    assert "пароль" in str(mock_telegram[-1])
    await feed("/start copy_" + rid)
    assert wallet_container.lookup.await_args.args[1:] == (123, "copy_" + rid)


@pytest.mark.asyncio
async def test_copy_only_sends_encrypted_key(mock_telegram, monkeypatch):
    import base64
    from types import SimpleNamespace
    from unittest.mock import Mock
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from stellar_sdk import Keypair
    from routers import wallet_container as wc, wallet_link

    k = Keypair.random()
    private = rsa.generate_private_key(65537, 3072)
    recipient = (
        base64.urlsafe_b64encode(
            private.public_key().public_bytes(
                serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )
        .decode()
        .rstrip("=")
    )
    target = {"address": k.public_key, "recipient": recipient}
    rid = "copy_" + "b" * 32
    exchange = AsyncMock(side_effect=[target, target, target, {"state": "sealed"}])
    monkeypatch.setattr(wallet_link, "exchange", exchange)
    session = AsyncMock()
    result = Mock()
    result.one_or_none.return_value = SimpleNamespace(id=3, use_pin=2)
    session.execute.return_value = result
    decrypt = Mock(return_value=k.secret)
    monkeypatch.setattr(wc, "_decrypt_wallet_secret", decrypt)
    row = await wc.lookup(session, 123, rid)
    assert not await wc.issue(session, 123, rid, "wrong", "pw")
    decrypt.assert_not_called()
    assert await wc.issue(session, 123, rid, wc.code(row), "pw")
    session.commit.assert_awaited_once()
    assert exchange.await_args.args[:3] == (rid[5:], 123, "copy_send")
    ciphertext = exchange.await_args.args[3][0]
    assert len(ciphertext) == 512 and k.secret not in ciphertext
    digest = hashes.SHA256()
    assert (
        private.decrypt(
            base64.urlsafe_b64decode(ciphertext),
            padding.OAEP(
                mgf=padding.MGF1(digest),
                algorithm=digest,
                label=wc.context(row).encode(),
            ),
        )
        == k.secret.encode()
    )
