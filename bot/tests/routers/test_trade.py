import pytest
import jsonpickle  # type: ignore
from unittest.mock import MagicMock, AsyncMock
from aiogram.fsm.storage.base import StorageKey

from routers.trade import (
    router as trade_router,
    StateSaleToken,
    SaleAssetCallbackData,
    BuyAssetCallbackData,
    EditOrderCallbackData,
)
from middleware.notification_activity import NotificationActivityMiddleware
from core.domain.value_objects import Balance, PaymentResult
from infrastructure.services.signing_facade import PENDING_SIGNATURE_REQUEST_KEY
from other.mytypes import MyOffer, MyAsset
from tests.conftest import (
    RouterTestMiddleware,
    create_callback_update,
    create_message_update,
)

VALID_ISSUER = "GACKTN5DAZGWXRWB2WLM6OPBDHAMT6SJNGLJZPQMEZBUR4JUGBX2UK7V"


@pytest.fixture(autouse=True)
def cleanup_router():
    """Ensure router is detached after each test."""
    yield
    if trade_router.parent_router:
        trade_router._parent_router = None


@pytest.fixture
def setup_trade_mocks(router_app_context):
    """
    Common mock setup for trade router tests.
    """

    class TradeMockHelper:
        def __init__(self, ctx):
            self.ctx = ctx
            self._setup_defaults()

        def _setup_defaults(self):
            # Default Wallet mock
            self.wallet = MagicMock()
            self.wallet.public_key = (
                "GDLTH4KKMA4R2JGKA7XKI5DLHJBUT42D5RHVK6SS6YHZZLHVLCWJAYXI"
            )
            self.wallet.assets_visibility = "{}"

            wallet_repo = MagicMock()
            wallet_repo.get_default_wallet = AsyncMock(return_value=self.wallet)
            self.ctx.repository_factory.get_wallet_repository.return_value = wallet_repo

            # Default User mock
            self.user = MagicMock()
            self.user.can_5000 = 1
            user_repo = MagicMock()
            user_repo.get_by_id = AsyncMock(return_value=self.user)
            self.ctx.repository_factory.get_user_repository.return_value = user_repo

            # Default Balances
            self.balances = [
                Balance(
                    asset_code="XLM",
                    balance="100.0",
                    asset_issuer=None,
                    asset_type="native",
                ),
                Balance(
                    asset_code="EURMTL",
                    balance="50.0",
                    asset_issuer=VALID_ISSUER,
                    asset_type="credit_alphanum12",
                ),
            ]
            balance_uc = MagicMock()
            balance_uc.execute = AsyncMock(return_value=self.balances)
            self.ctx.use_case_factory.create_get_wallet_balance.return_value = (
                balance_uc
            )

            # Default ManageOffer use case
            manage_uc = MagicMock()
            manage_uc.execute = AsyncMock(
                return_value=PaymentResult(success=True, xdr="XDR_MANAGE_OFFER")
            )
            self.ctx.use_case_factory.create_manage_offer.return_value = manage_uc

    return TradeMockHelper(router_app_context)


def get_latest_msg(mock_telegram):
    """Helper to get latest message or edit from mock_telegram."""
    msgs = [
        r for r in mock_telegram if r["method"] in ("sendMessage", "editMessageText")
    ]
    return msgs[-1] if msgs else None


@pytest.mark.asyncio
async def test_cmd_market_menu(mock_telegram, router_app_context, setup_trade_mocks):
    """Test clicking Market: should show main trade menu."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    await dp.feed_update(router_app_context.bot, create_callback_update(123, "Market"))

    req = get_latest_msg(mock_telegram)
    assert req is not None
    assert "kb_market" in req["data"]["text"]
    assert "NewOrder" in req["data"]["reply_markup"]


@pytest.mark.asyncio
async def test_cmd_sale_new_order_start(
    mock_telegram, router_app_context, setup_trade_mocks
):
    """Test 'NewOrder' callback: should show asset selection."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    await dp.feed_update(
        router_app_context.bot, create_callback_update(123, "NewOrder")
    )

    req = get_latest_msg(mock_telegram)
    assert "choose_token_sale" in req["data"]["text"]
    assert "XLM" in req["data"]["reply_markup"]


@pytest.mark.asyncio
async def test_cq_trade_choose_token_sell(
    mock_telegram, router_app_context, setup_trade_mocks
):
    """Test selecting token to sell: should show token to buy selection."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    user_id = 123
    storage_key = StorageKey(
        bot_id=router_app_context.bot.id, chat_id=user_id, user_id=user_id
    )
    await dp.storage.set_data(
        storage_key, {"assets": jsonpickle.encode(setup_trade_mocks.balances)}
    )

    cb_data = SaleAssetCallbackData(answer="XLM").pack()
    await dp.feed_update(
        router_app_context.bot, create_callback_update(user_id, cb_data)
    )

    req = get_latest_msg(mock_telegram)
    assert "choose_token_swap2" in req["data"]["text"]
    assert "EURMTL" in req["data"]["reply_markup"]


@pytest.mark.asyncio
async def test_cq_trade_choose_token_sell_lists_zero_balance_buy_asset(
    mock_telegram, router_app_context, setup_trade_mocks
):
    """Buy side needs a trustline only: a zero balance must not hide it.

    Regression for the MTLANDY -> EURMTL report: the issuer sells a self-issued
    asset (``unlimited``) and holds EURMTL at 0, so the second step used to be
    empty and the order could not be created at all.
    """
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    user_id = 123
    issuer = "GD5JE7SLQL5FZIQMBJADLQ7S5RRV2T7OCJOVSQD43A6RNADLNMTLANDY"
    balances = [
        Balance(
            asset_code="MTLANDY",
            balance="unlimited",
            asset_issuer=issuer,
            asset_type="credit_alphanum12",
        ),
        Balance(
            asset_code="EURMTL",
            balance="0.0000000",
            asset_issuer=VALID_ISSUER,
            asset_type="credit_alphanum12",
        ),
        Balance(
            asset_code="XLM",
            balance="18.6614923",
            asset_issuer=None,
            asset_type="native",
        ),
    ]
    storage_key = StorageKey(
        bot_id=router_app_context.bot.id, chat_id=user_id, user_id=user_id
    )
    await dp.storage.set_data(storage_key, {"assets": jsonpickle.encode(balances)})

    await dp.feed_update(
        router_app_context.bot,
        create_callback_update(user_id, SaleAssetCallbackData(answer="MTLANDY").pack()),
    )

    req = get_latest_msg(mock_telegram)
    markup = req["data"]["reply_markup"]
    assert "EURMTL (0)" in markup
    assert "XLM (18.6614923)" in markup
    assert "MTLANDY" not in markup

    # Step 3 has to accept an asset the wallet cannot spend: the offer only
    # needs the trustline, so the FSM must carry the buy asset as is.
    await dp.feed_update(
        router_app_context.bot,
        create_callback_update(
            user_id,
            BuyAssetCallbackData(answer="EURMTL").pack(),
            update_id=2,
        ),
    )

    assert await dp.storage.get_state(storage_key) == StateSaleToken.selling_sum
    state_data = await dp.storage.get_data(storage_key)
    assert state_data["receive_asset_code"] == "EURMTL"
    assert state_data["receive_asset_issuer"] == VALID_ISSUER


@pytest.mark.asyncio
async def test_cmd_trade_creation_flow(
    mock_telegram, router_app_context, setup_trade_mocks
):
    """Test full trade creation flow: sell sum -> buy sum -> confirmation."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    user_id = 123
    storage_key = StorageKey(
        bot_id=router_app_context.bot.id, chat_id=user_id, user_id=user_id
    )

    # 1. Start in selling_sum state
    await dp.storage.set_state(storage_key, StateSaleToken.selling_sum)
    await dp.storage.set_data(
        storage_key,
        {
            "send_asset_code": "XLM",
            "send_asset_issuer": None,
            "receive_asset_code": "EURMTL",
            "receive_asset_issuer": VALID_ISSUER,
            "market_link": "link",
        },
    )

    # Enter Sell Amount
    await dp.feed_update(
        router_app_context.bot, create_message_update(user_id, "100.0")
    )
    assert await dp.storage.get_state(storage_key) == StateSaleToken.selling_receive_sum
    # Don't clear telegram log, just look at latest later

    # 2. Enter Buy Amount (Price)
    await dp.feed_update(
        router_app_context.bot,
        create_message_update(user_id, "10.0", message_id=2, update_id=2),
    )

    # Verify XDR generation and confirmation message
    req = get_latest_msg(mock_telegram)
    assert req is not None
    assert "confirm_sale" in req["data"]["text"]

    # Verify UseCase called with correct price (10 / 100 = 0.1)
    router_app_context.use_case_factory.create_manage_offer.return_value.execute.assert_called_once()
    args = router_app_context.use_case_factory.create_manage_offer.return_value.execute.call_args[
        1
    ]
    assert args["amount"] == 100.0
    assert args["price"] == 0.1
    data = await dp.storage.get_data(storage_key)
    pending = data.get(PENDING_SIGNATURE_REQUEST_KEY)
    assert pending["xdr"] == "XDR_MANAGE_OFFER"
    assert pending["purpose"] == "trade"
    assert pending["mode"] == "sign_and_submit"
    assert pending["operation"] == "trade"


@pytest.mark.asyncio
async def test_cmd_show_orders(
    mock_telegram, mock_horizon, router_app_context, setup_trade_mocks
):
    """Test ShowOrders: should list user's active offers."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    # Mock active offers via mock_horizon
    mock_offer = {
        "id": "12345",
        "amount": "100.0",
        "price": "0.5",
        "selling": {"asset_code": "XLM", "asset_type": "native"},
        "buying": {"asset_code": "EURMTL", "asset_issuer": VALID_ISSUER},
    }
    mock_horizon.set_offers(setup_trade_mocks.wallet.public_key, [mock_offer])

    await dp.feed_update(
        router_app_context.bot, create_callback_update(123, "ShowOrders")
    )

    req = get_latest_msg(mock_telegram)
    assert "Choose order" in req["data"]["text"]
    assert "100 XLM -> (0.5) -> 50 EURMTL" in req["data"]["reply_markup"]


@pytest.mark.asyncio
async def test_edit_order_options(mock_telegram, router_app_context, setup_trade_mocks):
    """Test selecting an order to edit: should show Edit options."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    user_id = 123
    storage_key = StorageKey(
        bot_id=router_app_context.bot.id, chat_id=user_id, user_id=user_id
    )

    # Setup offers in state. ID as int is fine here as it's not going through from_dict
    offer = MyOffer(
        id=555,
        amount="10.0",
        price="2.0",
        selling=MyAsset(asset_code="XLM"),
        buying=MyAsset(asset_code="EURMTL", asset_issuer=VALID_ISSUER),
    )
    await dp.storage.set_data(storage_key, {"offers": jsonpickle.encode([offer])})

    cb_data = EditOrderCallbackData(answer=555).pack()
    await dp.feed_update(
        router_app_context.bot, create_callback_update(user_id, cb_data)
    )

    req = get_latest_msg(mock_telegram)
    assert "EditOrderAmount" in req["data"]["reply_markup"]
    assert "EditOrderCost" in req["data"]["reply_markup"]
    assert "DeleteOrder" in req["data"]["reply_markup"]


@pytest.mark.asyncio
async def test_order_amount_retry_keeps_fsm_while_touching_notification_hold(
    mock_telegram, router_app_context, setup_trade_mocks
):
    """Notification activity must not change the order amount retry screen."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.message.middleware(NotificationActivityMiddleware())
    dp.include_router(trade_router)
    coordinator = MagicMock(touch=AsyncMock(), complete_flow=AsyncMock())
    router_app_context.notification_coordinator = coordinator
    user_id = 123
    storage_key = StorageKey(
        bot_id=router_app_context.bot.id, chat_id=user_id, user_id=user_id
    )
    await dp.storage.set_state(storage_key, StateSaleToken.editing_amount)
    await dp.storage.set_data(storage_key, {"msg": "Enter amount"})

    await dp.feed_update(router_app_context.bot, create_message_update(user_id, "bad"))

    assert await dp.storage.get_state(storage_key) == StateSaleToken.editing_amount
    coordinator.touch.assert_awaited_once_with(user_id)
    coordinator.complete_flow.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_order_execution(
    mock_telegram, router_app_context, setup_trade_mocks
):
    """Test clicking DeleteOrder: should generate deletion XDR."""
    dp = router_app_context.dispatcher
    dp.callback_query.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    user_id = 123
    storage_key = StorageKey(
        bot_id=router_app_context.bot.id, chat_id=user_id, user_id=user_id
    )

    offer = MyOffer(
        id=555,
        amount="10.0",
        price="2.0",
        selling=MyAsset(asset_code="XLM"),
        buying=MyAsset(asset_code="EURMTL", asset_issuer=VALID_ISSUER),
    )
    await dp.storage.set_data(
        storage_key, {"offers": jsonpickle.encode([offer]), "edit_offer_id": 555}
    )

    await dp.feed_update(
        router_app_context.bot, create_callback_update(user_id, "DeleteOrder")
    )

    # Verify deletion UseCase call (amount=0)
    router_app_context.use_case_factory.create_manage_offer.return_value.execute.assert_called_once()
    args = router_app_context.use_case_factory.create_manage_offer.return_value.execute.call_args[
        1
    ]
    assert args["amount"] == 0.0
    assert args["offer_id"] == 555
    data = await dp.storage.get_data(storage_key)
    pending = data.get(PENDING_SIGNATURE_REQUEST_KEY)
    assert pending["xdr"] == "XDR_MANAGE_OFFER"
    assert pending["purpose"] == "trade"
    assert pending["mode"] == "sign_and_submit"
    assert pending["operation"] == "trade"

    req = get_latest_msg(mock_telegram)
    assert "delete_sale" in req["data"]["text"]


# ============================================================================
# Tests for /trade text command
# ============================================================================


@pytest.mark.asyncio
async def test_cmd_trade_help(mock_telegram, router_app_context, setup_trade_mocks):
    """Test /trade without args: should show help."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    await dp.feed_update(router_app_context.bot, create_message_update(123, "/trade"))

    req = get_latest_msg(mock_telegram)
    assert req is not None
    assert "/trade list" in req["data"]["text"]
    assert "/trade cancel" in req["data"]["text"]


@pytest.mark.asyncio
async def test_cmd_trade_list_empty(
    mock_telegram, mock_horizon, router_app_context, setup_trade_mocks
):
    """Test /trade list with no orders."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    mock_horizon.set_offers(setup_trade_mocks.wallet.public_key, [])

    await dp.feed_update(
        router_app_context.bot, create_message_update(123, "/trade list")
    )

    req = get_latest_msg(mock_telegram)
    assert "нет активных ордеров" in req["data"]["text"].lower()


@pytest.mark.asyncio
async def test_cmd_trade_list_with_orders(
    mock_telegram, mock_horizon, router_app_context, setup_trade_mocks
):
    """Test /trade list with active orders."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    mock_offer = {
        "id": "12345",
        "amount": "100.0",
        "price": "0.5",
        "selling": {"asset_code": "XLM", "asset_type": "native"},
        "buying": {"asset_code": "EURMTL", "asset_issuer": VALID_ISSUER},
    }
    mock_horizon.set_offers(setup_trade_mocks.wallet.public_key, [mock_offer])

    await dp.feed_update(
        router_app_context.bot, create_message_update(123, "/trade list")
    )

    req = get_latest_msg(mock_telegram)
    assert "#12345" in req["data"]["text"]
    assert "100" in req["data"]["text"]
    assert "XLM" in req["data"]["text"]


@pytest.mark.asyncio
async def test_cmd_trade_cancel_not_found(
    mock_telegram, mock_horizon, router_app_context, setup_trade_mocks
):
    """Test /trade cancel with non-existent order ID."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    mock_horizon.set_offers(setup_trade_mocks.wallet.public_key, [])

    await dp.feed_update(
        router_app_context.bot, create_message_update(123, "/trade cancel 99999")
    )

    req = get_latest_msg(mock_telegram)
    assert "не найден" in req["data"]["text"].lower()


@pytest.mark.asyncio
async def test_cmd_trade_cancel_success(
    mock_telegram, mock_horizon, router_app_context, setup_trade_mocks
):
    """Test /trade cancel with valid order ID."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    mock_offer = {
        "id": "12345",
        "amount": "100.0",
        "price": "0.5",
        "selling": {"asset_code": "XLM", "asset_type": "native"},
        "buying": {"asset_code": "EURMTL", "asset_issuer": VALID_ISSUER},
    }
    mock_horizon.set_offers(setup_trade_mocks.wallet.public_key, [mock_offer])

    await dp.feed_update(
        router_app_context.bot, create_message_update(123, "/trade cancel 12345")
    )

    # Verify deletion UseCase call
    router_app_context.use_case_factory.create_manage_offer.return_value.execute.assert_called_once()
    args = router_app_context.use_case_factory.create_manage_offer.return_value.execute.call_args[
        1
    ]
    assert args["amount"] == 0  # Delete = amount 0
    assert args["offer_id"] == 12345

    req = get_latest_msg(mock_telegram)
    assert "delete_sale" in req["data"]["text"]


@pytest.mark.asyncio
async def test_cmd_trade_create_with_price(
    mock_telegram, router_app_context, setup_trade_mocks
):
    """Test /trade 10 MTL USDT 0.25 - create order with price."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    # Add USDT to balances
    from core.domain.value_objects import Balance

    setup_trade_mocks.balances.append(
        Balance(
            asset_code="USDT",
            balance="100.0",
            asset_issuer=VALID_ISSUER,
            asset_type="credit_alphanum12",
        )
    )

    # Update balances with new list
    setup_trade_mocks.ctx.use_case_factory.create_get_wallet_balance.return_value.execute.return_value = setup_trade_mocks.balances

    await dp.feed_update(
        router_app_context.bot, create_message_update(123, "/trade 10 XLM USDT 0.25")
    )

    # Verify UseCase call
    router_app_context.use_case_factory.create_manage_offer.return_value.execute.assert_called_once()
    args = router_app_context.use_case_factory.create_manage_offer.return_value.execute.call_args[
        1
    ]
    assert args["amount"] == 10.0
    assert args["price"] == 0.25
    assert args["offer_id"] == 0  # New order
    state_key = StorageKey(
        bot_id=router_app_context.bot.id,
        chat_id=123,
        user_id=123,
    )
    data = await dp.storage.get_data(state_key)
    pending = data.get(PENDING_SIGNATURE_REQUEST_KEY)
    assert pending["xdr"] == "XDR_MANAGE_OFFER"
    assert pending["purpose"] == "trade"
    assert pending["mode"] == "sign_and_submit"

    req = get_latest_msg(mock_telegram)
    assert "confirm_sale" in req["data"]["text"]


@pytest.mark.asyncio
async def test_cmd_trade_create_with_receive_amount(
    mock_telegram, router_app_context, setup_trade_mocks
):
    """Test /trade 10 MTL 2.5 USDT - create order with receive amount."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    # Add USDT to balances
    from core.domain.value_objects import Balance

    setup_trade_mocks.balances.append(
        Balance(
            asset_code="USDT",
            balance="100.0",
            asset_issuer=VALID_ISSUER,
            asset_type="credit_alphanum12",
        )
    )
    setup_trade_mocks.ctx.use_case_factory.create_get_wallet_balance.return_value.execute.return_value = setup_trade_mocks.balances

    await dp.feed_update(
        router_app_context.bot, create_message_update(123, "/trade 10 XLM 2.5 USDT")
    )

    # Verify UseCase call: price = 2.5 / 10 = 0.25
    router_app_context.use_case_factory.create_manage_offer.return_value.execute.assert_called_once()
    args = router_app_context.use_case_factory.create_manage_offer.return_value.execute.call_args[
        1
    ]
    assert args["amount"] == 10.0
    assert args["price"] == 0.25

    req = get_latest_msg(mock_telegram)
    assert "confirm_sale" in req["data"]["text"]


@pytest.mark.asyncio
async def test_cmd_trade_insufficient_balance(
    mock_telegram, router_app_context, setup_trade_mocks
):
    """Test /trade with insufficient balance."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    # XLM balance is 100, try to sell 200
    await dp.feed_update(
        router_app_context.bot, create_message_update(123, "/trade 200 XLM EURMTL 0.5")
    )

    req = get_latest_msg(mock_telegram)
    assert "недостаточно" in req["data"]["text"].lower()


@pytest.mark.asyncio
async def test_cmd_trade_no_trustline(
    mock_telegram, router_app_context, setup_trade_mocks
):
    """Test /trade with missing trustline on receive asset."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    # Try to receive USDC which is not in balances
    await dp.feed_update(
        router_app_context.bot, create_message_update(123, "/trade 10 XLM USDC 0.5")
    )

    req = get_latest_msg(mock_telegram)
    assert "trustline" in req["data"]["text"].lower()


@pytest.mark.asyncio
async def test_cmd_trade_same_asset(
    mock_telegram, router_app_context, setup_trade_mocks
):
    """Test /trade with same sell and buy asset."""
    dp = router_app_context.dispatcher
    dp.message.middleware(RouterTestMiddleware(router_app_context))
    dp.include_router(trade_router)

    await dp.feed_update(
        router_app_context.bot, create_message_update(123, "/trade 10 XLM XLM 1")
    )

    req = get_latest_msg(mock_telegram)
    assert "на себя" in req["data"]["text"].lower()
