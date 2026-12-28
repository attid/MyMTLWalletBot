import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from aiogram.fsm.storage.base import StorageKey

import fakeredis.aioredis

from routers.sign import (
    router as sign_router,
    PinState,
    PinCallbackData,
    cq_pin,
    cmd_sign,
    cmd_password_set2,
)
from infrastructure.states import StateSign
from infrastructure.services.signing_facade import (
    PENDING_SIGNATURE_REQUEST_KEY,
    SignatureMode,
    SignaturePurpose,
    SignatureRequest,
)
from other import faststream_tools
from stellar_sdk.exceptions import ConnectionError as HorizonConnectionError
from other.stellar_tools import FreeWalletPolicyError
from tests.conftest import (
    RouterTestMiddleware,
    create_callback_update,
    create_message_update,
)


@pytest.fixture(autouse=True)
def cleanup_router():
    """Ensure router is detached after each test."""
    yield
    if sign_router.parent_router:
        sign_router._parent_router = None


@pytest.fixture
def setup_sign_mocks(router_app_context, mock_horizon, horizon_server_config):
    """
    Common mock setup for Sign router tests.
    """
    from infrastructure.services.stellar_service import StellarService

    class SignMockHelper:
        def __init__(self, ctx):
            self.ctx = ctx
            self._setup_defaults()

        def _setup_defaults(self):
            # Real StellarService connected to mock_horizon
            self.ctx.stellar_service = StellarService(
                horizon_url=horizon_server_config["url"]
            )

            # Setup mock_horizon for the source account
            self.public_key = "GDLTH4KKMA4R2JGKA7XKI5DLHJBUT42D5RHVK6SS6YHZZLHVLCWJAYXI"
            mock_horizon.set_account(self.public_key)

            # Mock the underlying stellar_tools functions that use DB or complex logic
            # to avoid refactoring the entire persistence layer in this test.
            # However, we must not use AsyncMock on stellar_service itself.

            self.p_is_free = patch(
                "other.stellar_tools.stellar_is_free_wallet", return_value=False
            )
            self.p_check_xdr = patch(
                "other.stellar_tools.stellar_check_xdr",
                side_effect=lambda x, for_free_account=False, free_wallet_public_key=None: (
                    x
                ),
            )
            self.p_get_acc = patch("other.stellar_tools.stellar_get_user_account")
            self.p_get_kp = patch("other.stellar_tools.stellar_get_user_keypair")
            self.p_user_sign = patch(
                "other.stellar_tools.stellar_user_sign", return_value="SIGNED_XDR"
            )
            self.p_send = patch(
                "other.stellar_tools.async_stellar_send",
                return_value={"hash": "tx_hash"},
            )

            self.m_is_free = self.p_is_free.start()
            self.m_check_xdr = self.p_check_xdr.start()
            self.m_get_acc = self.p_get_acc.start()
            self.m_get_kp = self.p_get_kp.start()
            self.m_user_sign = self.p_user_sign.start()
            self.m_send = self.p_send.start()

            mock_acc = MagicMock()
            mock_acc.account.account_id = self.public_key
            self.m_get_acc.return_value = mock_acc

            # Default Wallet mock
            self.wallet = MagicMock()
            self.wallet.public_key = self.public_key
            self.wallet.use_pin = 1
            self.wallet.is_free = False

            wallet_repo = MagicMock()
            wallet_repo.get_default_wallet = AsyncMock(return_value=self.wallet)
            self.ctx.repository_factory.get_wallet_repository.return_value = wallet_repo

        def stop(self):
            self.p_is_free.stop()
            self.p_check_xdr.stop()
            self.p_get_acc.stop()
            self.p_get_kp.stop()
            self.p_user_sign.stop()
            self.p_send.stop()

    helper = SignMockHelper(router_app_context)
    yield helper
    helper.stop()


@pytest.mark.asyncio
async def test_free_wallet_policy_rejection_shows_specific_message(
    mock_telegram, router_app_context, setup_sign_mocks
):
    """Free-wallet policy failures must not fall back to raw-XDR bad_xdr."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(sign_router)

    setup_sign_mocks.m_is_free.return_value = True
    setup_sign_mocks.m_check_xdr.side_effect = FreeWalletPolicyError(
        "PathPaymentStrictSend", "free wallet would spend its own native XLM"
    )
    raw_xdr = "freewallet-blocked-xdr-payload"

    state_key = StorageKey(bot_id=router_app_context.bot.id, chat_id=123, user_id=123)
    await dp.storage.set_state(state_key, StateSign.sending_xdr)
    await dp.feed_update(router_app_context.bot, create_message_update(123, raw_xdr))

    messages = [
        r["data"]["text"]
        for r in mock_telegram
        if r["method"] in ("sendMessage", "editMessageText")
    ]
    assert messages
    assert "bad_xdr_free_wallet" in messages[-1]
    assert raw_xdr not in messages[-1]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("purpose", "metadata"),
    [
        (SignaturePurpose.PAYMENT, {"asset": "XLM"}),
        (SignaturePurpose.TRADE, {"order_id": 42, "action": "delete"}),
    ],
)
async def test_full_flow_sign_and_send_success(
    mock_telegram, router_app_context, setup_sign_mocks, purpose, metadata
):
    """
    Scenario: User clicks Sign -> enters XDR -> enters PIN 1234 -> clicks Send.
    Full integration check.
    """
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(sign_router)

    user_id = 123
    bot = router_app_context.bot
    coordinator = MagicMock(complete_flow=AsyncMock())
    router_app_context.notification_coordinator = coordinator

    async def deliver_queued_notification(user_id):
        await bot.send_message(user_id, "queued blockchain notification")

    coordinator.complete_flow.side_effect = deliver_queued_notification
    state_key = StorageKey(bot_id=bot.id, chat_id=user_id, user_id=user_id)

    # 1. Click "Sign" button
    await dp.feed_update(bot, create_callback_update(user_id, "Sign"))
    assert await dp.storage.get_state(state_key) == StateSign.sending_xdr
    mock_telegram.clear()

    # Pre-set user_lang to avoid KeyError in get_kb_pin (needed for subsequent steps)
    await dp.storage.update_data(state_key, {"user_lang": "en"})

    # 2. Send XDR text
    xdr = "AAAAAgAAAAA="  # Valid empty tx XDR for SDK parsing
    await dp.feed_update(bot, create_message_update(user_id, xdr))
    # Should move to PinState.sign
    assert await dp.storage.get_state(state_key) == PinState.sign
    mock_telegram.clear()

    # 3. Enter PIN "1234"
    await dp.storage.update_data(state_key, {"pin": "123"})

    # Enter last digit "4" (triggers sign)
    await dp.feed_update(
        bot, create_callback_update(user_id, PinCallbackData(action="4").pack())
    )

    # Verify signing was called via patched stellar_tools
    setup_sign_mocks.m_user_sign.assert_called_once()

    # Verify message sent with "SendTr" button
    latest_req = [
        r for r in mock_telegram if r["method"] in ("sendMessage", "editMessageText")
    ][-1]
    markup = latest_req["data"]["reply_markup"]
    assert "SendTr" in markup or "kb_send_tr" in markup
    mock_telegram.clear()

    # 4. Click "SendTr"
    await dp.storage.update_data(
        state_key,
        {"signing_purpose": purpose.value, "signing_metadata": metadata},
    )
    await dp.feed_update(bot, create_callback_update(user_id, "SendTr"))

    # Verify transaction submitted via patched stellar_tools
    setup_sign_mocks.m_send.assert_called_once_with("SIGNED_XDR")

    # Final confirmation
    latest_req = [
        r for r in mock_telegram if r["method"] in ("sendMessage", "editMessageText")
    ][-1]
    terminal_texts = [
        r["data"]["text"]
        for r in mock_telegram
        if r["method"] in ("sendMessage", "editMessageText")
    ]
    assert terminal_texts[-2:] == ["send_good", "queued blockchain notification"]
    coordinator.complete_flow.assert_awaited_once_with(user_id)


@pytest.mark.asyncio
async def test_sep7_callback_http_error_shows_safe_destination_and_status(
    mock_telegram, router_app_context
):
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(sign_router)

    user_id = 123
    bot = router_app_context.bot
    state_key = StorageKey(bot_id=bot.id, chat_id=user_id, user_id=user_id)
    callback_url = (
        "https://user:password@bsn.expert:8443/login/callback?token=secret#fragment"
    )
    await dp.storage.update_data(
        state_key,
        {
            "callback_url": callback_url,
            "xdr": "SIGNED_XDR",
            "user_lang": "en",
        },
    )
    response = MagicMock(status=500, data="private upstream response")

    with patch(
        "routers.sign.http_session_manager.get_web_request",
        new=AsyncMock(return_value=response),
    ):
        await dp.feed_update(bot, create_callback_update(user_id, "SendTools"))

    latest_request = [
        request
        for request in mock_telegram
        if request["method"] in ("sendMessage", "editMessageText")
    ][-1]
    message = latest_request["data"]["text"]
    assert "callback_http_error" in message
    assert "https://bsn.expert:8443/login/callback" in message
    assert "HTTP 500" in message
    assert "user:password" not in message
    assert "token=secret" not in message
    assert "fragment" not in message
    assert "private upstream response" not in message


@pytest.mark.asyncio
async def test_sep7_callback_accepts_any_successful_http_status(
    mock_telegram, router_app_context
):
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(sign_router)

    user_id = 123
    bot = router_app_context.bot
    state_key = StorageKey(bot_id=bot.id, chat_id=user_id, user_id=user_id)
    await dp.storage.update_data(
        state_key,
        {
            "callback_url": "https://bsn.expert/login/callback",
            "return_url": "https://bsn.expert/dashboard",
            "xdr": "SIGNED_XDR",
            "user_lang": "en",
        },
    )
    response = MagicMock(status=204, data="")

    with patch(
        "routers.sign.http_session_manager.get_web_request",
        new=AsyncMock(return_value=response),
    ):
        await dp.feed_update(bot, create_callback_update(user_id, "SendTools"))

    latest_request = [
        request
        for request in mock_telegram
        if request["method"] in ("sendMessage", "editMessageText")
    ][-1]
    assert latest_request["data"]["text"] == "SUCCESS"
    assert "https://bsn.expert/dashboard" in latest_request["data"]["reply_markup"]


@pytest.mark.asyncio
async def test_sep7_callback_transport_error_shows_safe_destination_and_reason(
    mock_telegram, router_app_context
):
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(sign_router)

    user_id = 123
    bot = router_app_context.bot
    state_key = StorageKey(bot_id=bot.id, chat_id=user_id, user_id=user_id)
    await dp.storage.update_data(
        state_key,
        {
            "callback_url": "https://bsn.expert/login/callback?token=secret",
            "xdr": "SIGNED_XDR",
            "user_lang": "en",
        },
    )

    with patch(
        "routers.sign.http_session_manager.get_web_request",
        new=AsyncMock(
            side_effect=ConnectionError(
                "connection refused for https://bsn.expert/login/callback?token=secret"
            )
        ),
    ):
        await dp.feed_update(bot, create_callback_update(user_id, "SendTools"))

    latest_request = [
        request
        for request in mock_telegram
        if request["method"] in ("sendMessage", "editMessageText")
    ][-1]
    message = latest_request["data"]["text"]
    assert "callback_connection_error" in message
    assert "callback_connection_reason" in message
    assert "https://bsn.expert/login/callback" in message
    assert "connection refused" not in message
    assert "token=secret" not in message


@pytest.mark.asyncio
async def test_sep7_callback_response_handling_failure_is_not_transport_failure(
    mock_telegram, router_app_context
):
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(sign_router)

    user_id = 123
    bot = router_app_context.bot
    state_key = StorageKey(bot_id=bot.id, chat_id=user_id, user_id=user_id)
    await dp.storage.update_data(
        state_key,
        {
            "callback_url": "https://bsn.expert/login/callback",
            "xdr": "SIGNED_XDR",
            "user_lang": "en",
        },
    )
    response = MagicMock(status=500, data="upstream failure")

    info_message = AsyncMock(side_effect=[RuntimeError("Telegram failed"), None])
    with (
        patch(
            "routers.sign.http_session_manager.get_web_request",
            new=AsyncMock(return_value=response),
        ),
        patch("routers.sign.cmd_info_message", new=info_message),
    ):
        await dp.feed_update(bot, create_callback_update(user_id, "SendTools"))

    assert info_message.await_count == 2
    recovery_message = info_message.await_args_list[1].args[2]
    assert "callback_connection_error" not in recovery_message


@pytest.mark.asyncio
async def test_successful_biometric_sign_cancellation_completes_notification_flow(
    mock_telegram, router_app_context, setup_sign_mocks
):
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(sign_router)
    user_id = 123
    coordinator = MagicMock(complete_flow=AsyncMock())
    router_app_context.notification_coordinator = coordinator
    redis = MagicMock(delete=AsyncMock(return_value=1))

    with patch.object(faststream_tools, "REDIS_CLIENT", redis):
        await dp.feed_update(
            router_app_context.bot,
            create_callback_update(user_id, "cancel_biometric_sign:tx-1"),
        )

    coordinator.complete_flow.assert_awaited_once_with(user_id)


@pytest.mark.asyncio
async def test_pin_deletion_logic(mock_telegram, router_app_context, setup_sign_mocks):
    """Test using 'Del' button in PIN entry."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(sign_router)

    user_id = 123
    bot = router_app_context.bot
    state_key = StorageKey(bot_id=bot.id, chat_id=user_id, user_id=user_id)

    # Pre-set state to PIN entry
    await dp.storage.set_state(state_key, PinState.sign)
    await dp.storage.set_data(
        state_key, {"pin": "12", "pin_type": 1, "user_lang": "en"}
    )

    # Click 'Del'
    await dp.feed_update(
        bot, create_callback_update(user_id, PinCallbackData(action="Del").pack())
    )

    data = await dp.storage.get_data(state_key)
    assert data.get("pin") == "1"

    # Click '1' -> pin becomes '11'
    await dp.feed_update(
        bot, create_callback_update(user_id, PinCallbackData(action="1").pack())
    )
    data = await dp.storage.get_data(state_key)
    assert data.get("pin") == "11"


@pytest.mark.asyncio
async def test_cmd_yes_send_integration(
    mock_telegram, router_app_context, setup_sign_mocks
):
    """Test 'Yes_send_xdr' callback: should move to sign_and_send state."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(sign_router)

    user_id = 123
    bot = router_app_context.bot
    state_key = StorageKey(bot_id=bot.id, chat_id=user_id, user_id=user_id)

    # Pre-set user_lang
    await dp.storage.update_data(state_key, {"user_lang": "en"})

    await dp.feed_update(bot, create_callback_update(user_id, "Yes_send_xdr"))

    assert await dp.storage.get_state(state_key) == PinState.sign_and_send
    latest_req = [
        r for r in mock_telegram if r["method"] in ("sendMessage", "editMessageText")
    ][-1]
    assert (
        "enter_pin" in latest_req["data"]["text"]
        or "enter_password" in latest_req["data"]["text"]
    )


@pytest.mark.asyncio
async def test_cmd_yes_send_uses_pending_signature_request_facade(
    mock_telegram, router_app_context, setup_sign_mocks
):
    """Confirmation callback should start pending SignatureRequest via facade."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(sign_router)

    user_id = 123
    bot = router_app_context.bot
    state_key = StorageKey(bot_id=bot.id, chat_id=user_id, user_id=user_id)
    signing_facade = MagicMock()
    signing_facade.request_pending_signature = AsyncMock(return_value=object())
    router_app_context.signing_facade = signing_facade

    await dp.storage.update_data(
        state_key,
        {
            "user_lang": "en",
            PENDING_SIGNATURE_REQUEST_KEY: SignatureRequest(
                user_id=user_id,
                wallet_address=setup_sign_mocks.public_key,
                xdr="AAAA...",
                purpose=SignaturePurpose.GENERIC,
                mode=SignatureMode.SIGN_AND_SUBMIT,
                operation="Send 10 XLM",
                sign_msg="Payment 10 XLM",
            ).to_state_data(),
        },
    )

    await dp.feed_update(bot, create_callback_update(user_id, "Yes_send_xdr"))

    signing_facade.request_pending_signature.assert_awaited_once()
    call_kwargs = signing_facade.request_pending_signature.await_args.kwargs
    assert call_kwargs["state"] is not None
    assert call_kwargs["app_context"] is router_app_context


@pytest.mark.asyncio
async def test_pin_type_10_shows_webapp_button(
    mock_telegram, router_app_context, setup_sign_mocks
):
    """
    Test use_pin=10 (read-only) shows WebApp sign button instead of XDR text.
    """
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(sign_router)

    user_id = 123
    bot = router_app_context.bot
    state_key = StorageKey(bot_id=bot.id, chat_id=user_id, user_id=user_id)

    # Set wallet to use_pin=10 (read-only mode)
    setup_sign_mocks.wallet.use_pin = 10

    # Setup fakeredis for publish_pending_tx
    fake_redis = fakeredis.aioredis.FakeRedis()

    # Set global REDIS_CLIENT for the test
    old_redis_client = faststream_tools.REDIS_CLIENT
    faststream_tools.REDIS_CLIENT = fake_redis

    try:
        # 1. Click "Sign" button
        await dp.feed_update(bot, create_callback_update(user_id, "Sign"))
        assert await dp.storage.get_state(state_key) == StateSign.sending_xdr
        mock_telegram.clear()

        # Pre-set user_lang
        await dp.storage.update_data(state_key, {"user_lang": "en"})

        # 2. Send XDR text
        xdr = "AAAAAgAAAAA="
        await dp.feed_update(bot, create_message_update(user_id, xdr))

        # State is cleared after WebApp button is shown (to prevent cmd_password_from_pin
        # from intercepting subsequent messages). FSM data is preserved for the worker.
        assert await dp.storage.get_state(state_key) is None

        # Verify TX was stored in Redis
        keys = await fake_redis.keys("tx:*")
        assert len(keys) == 1
        tx_key = keys[0]
        tx_data = await fake_redis.hgetall(tx_key)
        decoded_data = {k.decode(): v.decode() for k, v in tx_data.items()}
        assert decoded_data["user_id"] == str(user_id)
        assert decoded_data["unsigned_xdr"] == xdr

        # Verify WebApp button is shown in the message
        latest_req = [
            r
            for r in mock_telegram
            if r["method"] in ("sendMessage", "editMessageText")
        ][-1]
        markup = latest_req["data"].get("reply_markup", "")
        # WebApp keyboard contains web_app URL and cancel_biometric_sign callback
        assert "web_app" in markup or "cancel_biometric_sign" in markup
        assert "/decode?tx=" in markup
    finally:
        # Restore globals
        faststream_tools.REDIS_CLIENT = old_redis_client
        await fake_redis.aclose()


@pytest.mark.asyncio
async def test_pin_signing_screen_shows_webapp_decode_button(
    mock_telegram, router_app_context, setup_sign_mocks
):
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(sign_router)

    user_id = 123
    bot = router_app_context.bot
    state_key = StorageKey(bot_id=bot.id, chat_id=user_id, user_id=user_id)
    fake_redis = fakeredis.aioredis.FakeRedis()
    old_redis_client = faststream_tools.REDIS_CLIENT
    faststream_tools.REDIS_CLIENT = fake_redis

    try:
        await dp.feed_update(bot, create_callback_update(user_id, "Sign"))
        mock_telegram.clear()
        await dp.storage.update_data(state_key, {"user_lang": "en"})

        xdr = "AAAAAgAAAAA="
        await dp.feed_update(bot, create_message_update(user_id, xdr))

        latest_req = [
            r
            for r in mock_telegram
            if r["method"] in ("sendMessage", "editMessageText")
        ][-1]
        markup = latest_req["data"].get("reply_markup", "")
        assert "/decode?tx=" in markup

        keys = await fake_redis.keys("tx:*")
        assert len(keys) == 1
        tx_data = await fake_redis.hgetall(keys[0])
        decoded_data = {k.decode(): v.decode() for k, v in tx_data.items()}
        assert decoded_data["unsigned_xdr"] == xdr
    finally:
        faststream_tools.REDIS_CLIENT = old_redis_client
        await fake_redis.aclose()


@pytest.mark.asyncio
async def test_cancel_biometric_sign(
    mock_telegram, router_app_context, setup_sign_mocks
):
    """
    Test cancelling biometric signing deletes TX from Redis and removes message.
    """
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(sign_router)

    user_id = 123
    tx_id = f"{user_id}_0123456789abcdef0123"
    bot = router_app_context.bot

    # Setup fakeredis with the TX already stored
    fake_redis = fakeredis.aioredis.FakeRedis()
    await fake_redis.hset(
        f"tx:{tx_id}", mapping={"user_id": str(user_id), "status": "pending"}
    )

    # Set global REDIS_CLIENT for the test
    old_redis_client = faststream_tools.REDIS_CLIENT
    faststream_tools.REDIS_CLIENT = fake_redis

    try:
        # Trigger cancel callback
        await dp.feed_update(
            bot, create_callback_update(user_id, f"cancel_biometric_sign:{tx_id}")
        )

        # Verify TX was deleted from Redis
        exists = await fake_redis.exists(f"tx:{tx_id}")
        assert exists == 0
    finally:
        # Restore globals
        faststream_tools.REDIS_CLIENT = old_redis_client
        await fake_redis.aclose()


@pytest.mark.asyncio
async def test_cancel_biometric_sign_expired_tx(
    mock_telegram, router_app_context, setup_sign_mocks
):
    """
    Test cancelling already expired/processed TX shows appropriate message.
    """
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(sign_router)

    user_id = 123
    tx_id = f"{user_id}_fedcba9876543210fedc"
    bot = router_app_context.bot

    # Setup fakeredis WITHOUT the TX (simulating expired)
    fake_redis = fakeredis.aioredis.FakeRedis()

    # Set global REDIS_CLIENT for the test
    old_redis_client = faststream_tools.REDIS_CLIENT
    faststream_tools.REDIS_CLIENT = fake_redis

    try:
        await dp.feed_update(
            bot, create_callback_update(user_id, f"cancel_biometric_sign:{tx_id}")
        )

        # TX didn't exist, handler should have handled it gracefully
        # (no exception means success)
    finally:
        # Restore globals
        faststream_tools.REDIS_CLIENT = old_redis_client
        await fake_redis.aclose()


@pytest.mark.asyncio
async def test_cq_pin_set_pin2_commits_password_change(
    mock_telegram, router_app_context
):
    """PIN confirmation flow must commit wallet protection update."""
    query = AsyncMock()
    query.from_user.id = 123

    state = AsyncMock()
    state.get_data.return_value = {
        "pin": "1234",
        "pin2": "1234",
        "pin_type": 1,
        "user_lang": "en",
    }
    state.get_state.return_value = PinState.set_pin2

    session = AsyncMock()
    app_context = MagicMock()
    app_context.stellar_service.change_password = AsyncMock()

    with patch("routers.sign.cmd_show_balance", new=AsyncMock()):
        await cq_pin(
            query=query,
            callback_data=PinCallbackData(action="Enter"),
            state=state,
            session=session,
            app_context=app_context,
        )

    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_cmd_sign_forwards_app_context(
    mock_telegram,
    mock_callback,
    mock_state,
    mock_session,
    router_app_context,
):
    mock_callback.data = "Sign"

    with patch("routers.sign.cmd_show_sign", autospec=True) as show_sign:
        await cmd_sign(
            mock_callback,
            mock_state,
            mock_session,
            app_context=router_app_context,
        )

    assert show_sign.call_args.kwargs["app_context"] is router_app_context


@pytest.mark.asyncio
async def test_cmd_password_set2_commits_password_change(
    mock_telegram, router_app_context
):
    """Text password confirmation flow must commit wallet protection update."""
    message = AsyncMock()
    message.from_user.id = 123
    message.text = "pass123"

    state = AsyncMock()
    state.get_data.return_value = {
        "pin": "pass123",
        "pin_type": 2,
    }

    session = AsyncMock()
    app_context = MagicMock()
    app_context.stellar_service.change_password = AsyncMock()

    with patch("routers.sign.cmd_show_balance", new=AsyncMock()):
        await cmd_password_set2(
            message=message,
            state=state,
            session=session,
            app_context=app_context,
        )

    session.commit.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "send_error",
    [
        TimeoutError("request timed out"),
        HorizonConnectionError("Request timeout"),
    ],
    ids=["asyncio-timeout", "sdk-connection-error"],
)
async def test_sign_and_send_unreachable_horizon_shows_timeout_message(
    mock_telegram, router_app_context, setup_sign_mocks, send_error
):
    """A Horizon timeout must stay on the timeout branch, not "wrong password".

    stellar-sdk 17 raises its own ``ConnectionError`` for a request that times
    out; older versions let ``asyncio.TimeoutError`` through.
    """
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(sign_router)
    router_app_context.notification_coordinator = MagicMock(complete_flow=AsyncMock())

    user_id = 123
    bot = router_app_context.bot
    state_key = StorageKey(bot_id=bot.id, chat_id=user_id, user_id=user_id)
    setup_sign_mocks.m_send.side_effect = send_error

    await dp.feed_update(bot, create_callback_update(user_id, "Sign"))
    await dp.storage.update_data(state_key, {"user_lang": "en"})
    await dp.feed_update(bot, create_message_update(user_id, "AAAAAgAAAAA="))
    await dp.feed_update(bot, create_callback_update(user_id, "Yes_send_xdr"))
    assert await dp.storage.get_state(state_key) == PinState.sign_and_send
    mock_telegram.clear()

    await dp.storage.update_data(state_key, {"pin": "123"})
    await dp.feed_update(
        bot, create_callback_update(user_id, PinCallbackData(action="4").pack())
    )

    setup_sign_mocks.m_send.assert_called_once_with("SIGNED_XDR")
    texts = [
        r["data"]["text"]
        for r in mock_telegram
        if r["method"] in ("sendMessage", "editMessageText")
    ]
    assert texts[-1] == "timeout error =( "
    assert not any("bad_password" in text for text in texts)


@pytest.mark.parametrize(
    "purpose",
    ["payment", "swap", "trade", "asset_trustline", "generic", "sep10_auth", "tools"],
)
def test_pwa_consent_only_for_direct_submission(mock_telegram, monkeypatch, purpose):
    from routers.sign import pwa_submission

    monkeypatch.setenv("WALLET_LINKING", "1")
    monkeypatch.setenv("WALLET_MAINNET_READONLY", "0")
    data = {"signing_purpose": purpose}
    assert pwa_submission(data) == (purpose not in ("sep10_auth", "tools"))
    assert not pwa_submission(dict(data, callback_url="https://example.org"))
    monkeypatch.setenv("WALLET_MAINNET_READONLY", "1")
    assert not pwa_submission(data)
