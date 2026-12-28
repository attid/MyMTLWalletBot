import asyncio
import logging
import os
import warnings

# Suppress Pydantic warning about 'model_' protected namespace (common in aiogram types)
# Must be before aiogram imports
warnings.filterwarnings(
    "ignore", message=".*has conflict with protected namespace .model_."
)

import uvloop  # noqa: E402
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer

from middleware.retry import RetryRequestMiddleware
from routers.inout import usdt_worker
from routers.monitoring import register_handlers
import sentry_sdk
from sentry_sdk.integrations.loguru import LoguruIntegration
from contextlib import suppress
from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.storage.redis import RedisStorage
from redis.asyncio import Redis
from aiogram.types import (
    BotCommand,
    BotCommandScopeDefault,
    BotCommandScopeChat,
    BotCommandScopeAllPrivateChats,
)
from apscheduler.schedulers.asyncio import AsyncIOScheduler  # type: ignore[import-untyped]
from sqlalchemy.orm import sessionmaker
from sulguk import AiogramSulgukMiddleware  # type: ignore[import-untyped]
from other.config_reader import config
from middleware.db import DbSessionMiddleware
from middleware.old_buttons import CheckOldButtonCallbackMiddleware
from middleware.notification_activity import NotificationActivityMiddleware
from middleware.log import LogButtonClickCallbackMiddleware, log_worker
from routers.cheque import cheque_worker
from routers import (
    add_wallet,
    admin,
    assets,
    common_start,
    common_setting,
    mtltools,
    receive,
    trade,
    send,
    sign,
    swap,
    inout,
    cheque,
    mtlap,
    uri,
    ton,
    notification_settings,
    pending_notifications,
    sealedbox,
)
from routers import wallet_setting, common_end
from routers.bsn import bsn_router
from loguru import logger
from other.faststream_tools import start_broker, stop_broker
from infrastructure.scheduler.job_scheduler import scheduler_jobs
from infrastructure.utils.async_utils import setup_async_utils

# Import workers to register their FastStream handlers
import infrastructure.workers.signing_worker  # noqa: F401
import infrastructure.workers.sealedbox_worker  # noqa: F401

from infrastructure.services.app_context import AppContext
from infrastructure.services.localization_service import LocalizationService
from middleware.app_context import AppContextMiddleware
from middleware.localization import LocalizationMiddleware
from middleware.sentry_error_handler import sentry_error_handler


# https://docs.aiogram.dev/en/latest/quick_start.html
# https://docs.aiogram.dev/en/dev-3.x/dispatcher/filters/index.html
# https://surik00.gitbooks.io/aiogram-lessons/content/chapter3.html
# https://mastergroosha.github.io/aiogram-3-guide/buttons/


def get_git_commit(git_commit: str | None = None) -> str:
    if git_commit is None:
        git_commit = os.environ.get("GIT_COMMIT", "unknown")
    return (git_commit.strip() or "unknown")[:7]


def get_startup_message(git_commit: str | None = None) -> str:
    return f"Bot started (commit: {get_git_commit(git_commit)})"


@logger.catch
async def bot_add_routers(
    bot: Bot,
    dp: Dispatcher,
    db_pool: sessionmaker,
    app_context: AppContext,
    localization_service: LocalizationService,
):
    bot.session.middleware(AiogramSulgukMiddleware())

    # DI Middlewares
    dp.message.middleware(AppContextMiddleware(app_context))
    dp.callback_query.middleware(AppContextMiddleware(app_context))
    dp.inline_query.middleware(AppContextMiddleware(app_context))

    dp.message.middleware(LocalizationMiddleware(localization_service))
    dp.callback_query.middleware(LocalizationMiddleware(localization_service))
    dp.inline_query.middleware(LocalizationMiddleware(localization_service))

    dp.callback_query.middleware(LogButtonClickCallbackMiddleware())
    dp.callback_query.middleware(CheckOldButtonCallbackMiddleware(db_pool))
    # Keep this inside old-button validation so rejected stale callbacks do not
    # extend a notification hold.
    dp.callback_query.middleware(NotificationActivityMiddleware())
    dp.message.middleware(NotificationActivityMiddleware())
    dp.message.middleware(DbSessionMiddleware(db_pool, localization_service))
    dp.callback_query.middleware(DbSessionMiddleware(db_pool, localization_service))
    dp.inline_query.middleware(DbSessionMiddleware(db_pool, localization_service))

    if os.getenv("WALLET_LINKING") == "1":
        from routers.wallet_link import make_router

        if (
            config.test_mode
            and bot.token == config.test_bot_token.get_secret_value()
            and bot.token != config.bot_token.get_secret_value()
            and config.network_passphrase == "Test SDF Network ; September 2015"
        ):
            dp.include_router(make_router())
        elif (
            not config.test_mode
            and bot.token == config.bot_token.get_secret_value()
            and config.network_passphrase
            == "Public Global Stellar Network ; September 2015"
            and os.getenv("WALLET_MAINNET_READONLY") in ("0", "1")
        ):
            operations = os.environ["WALLET_MAINNET_READONLY"] == "0"
            dp.include_router(make_router(mainnet=True, operations=operations))
            if operations:
                dp["free_sign_enabled"] = True
        else:
            logging.error(
                "Wallet linking disabled: bot and network configuration mismatch"
            )

    dp.include_router(common_start.router)  # first # first
    dp.include_router(cheque.router)  # first
    dp.include_router(uri.router)  # first
    dp.include_router(wallet_setting.router)  # first
    dp.include_router(notification_settings.router)  # first
    dp.include_router(pending_notifications.router)  # badge controls

    dp.include_router(sign.router)
    dp.include_router(add_wallet.router)
    dp.include_router(assets.router)
    dp.include_router(admin.router)
    dp.include_router(common_setting.router)
    dp.include_router(mtltools.router)
    dp.include_router(sealedbox.router)
    dp.include_router(receive.router)
    dp.include_router(trade.router)
    dp.include_router(send.router)
    dp.include_router(swap.router)
    dp.include_router(inout.router)
    dp.include_router(ton.router)
    dp.include_router(mtlap.router)
    dp.include_router(bsn_router)
    register_handlers(dp, bot)

    # always the last
    dp.include_router(common_end.router)

    dp.errors.register(sentry_error_handler)

    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown_dispatcher)


async def set_commands(bot: Bot):
    commands_clear: list[BotCommand] = []
    commands_private = [
        BotCommand(
            command="start",
            description="Start or ReStart bot",
        ),
        BotCommand(
            command="change_wallet",
            description="Switch to another address",
        ),
        BotCommand(
            command="send",
            description="Send tokens",
        ),
        BotCommand(
            command="crypto",
            description="Encrypt or decrypt",
        ),
    ]
    # if 'test' in sys.argv:
    #     commands_private.append(BotCommand(
    #         command="delete_all",
    #         description="Delete all data",
    #     ))
    commands_admin = commands_private + [
        BotCommand(
            command="restart",
            description="ReStart bot",
        ),
        BotCommand(
            command="fee",
            description="check fee",
        ),
    ]

    await bot.set_my_commands(commands=commands_clear, scope=BotCommandScopeDefault())
    await bot.set_my_commands(
        commands=commands_private, scope=BotCommandScopeAllPrivateChats()
    )
    await bot.set_my_commands(
        commands=commands_admin, scope=BotCommandScopeChat(chat_id=config.admins[0])
    )


async def on_startup(bot: Bot, dispatcher: Dispatcher):
    app_context: AppContext = dispatcher["app_context"]
    await start_broker(app_context)
    await set_commands(bot)
    with suppress(TelegramBadRequest):
        await bot.send_message(chat_id=config.admins[0], text=get_startup_message())
    # Start Notification Service (Webhook Server)
    if app_context.notification_service:
        await app_context.notification_service.start_server()

    if config.disable_workers:
        logger.info("Background workers disabled by config (disable_workers)")
        task_list = []
    elif config.test_mode:
        task_list = [
            # asyncio.create_task(cheque_worker(app_context)),
            # asyncio.create_task(log_worker(app_context)),
            # asyncio.create_task(events_worker(global_data.db_pool, dp=dispatcher)),
        ]
    else:
        # Import db_pool here? accessing from app_context.db_pool
        task_list = [
            asyncio.create_task(cheque_worker(app_context)),
            asyncio.create_task(log_worker(app_context)),
            asyncio.create_task(usdt_worker(bot, app_context)),
        ]

        # Add notification sync task
        if app_context.notification_service:
            task_list.append(
                asyncio.create_task(
                    app_context.notification_service.sync_subscriptions()
                )
            )

    if app_context.notification_delivery_worker and not config.disable_workers:
        task_list.append(
            asyncio.create_task(
                app_context.notification_delivery_worker.run(),
                name="notification-delivery-worker",
            )
        )

    # Persist before anything below can fail: on_startup aborting mid-way
    # triggers shutdown, which must still be able to cancel running workers.
    dispatcher["task_list"] = task_list

    if dispatcher.get("free_sign_enabled"):
        from infrastructure.services.free_sign import start_free_sign

        dispatcher["free_sign_runner"] = await start_free_sign(app_context.db_pool)

    # Internal read-only API (username -> address) for trusted local services.
    internal_api_token = config.internal_api_token
    token_value = (
        internal_api_token.get_secret_value().strip()
        if internal_api_token is not None
        else ""
    )
    if token_value:
        from infrastructure.services.internal_api import InternalApi

        # Start synchronously: a bind failure must abort startup, not rot in a
        # background task until shutdown.
        internal_api = InternalApi(token_value)
        await internal_api.start(config.internal_api_host, config.internal_api_port)
        dispatcher["internal_api"] = internal_api
    else:
        logger.warning("INTERNAL_API_TOKEN not set, internal API disabled")


async def on_shutdown_dispatcher(dispatcher: Dispatcher, bot: Bot):
    app_context: AppContext = dispatcher["app_context"]

    if runner := dispatcher.get("free_sign_runner"):
        await runner.cleanup()
    # Stop internal API first: refuse new HTTP requests before tearing down
    # DB sessions, Redis and background workers it may still be serving.
    # Its failure must not abort the rest of the shutdown sequence.
    internal_api = dispatcher.get("internal_api")
    if internal_api is not None:
        try:
            await internal_api.stop()
        except Exception as e:
            logger.opt(exception=e).error("Error while stopping internal API")

    # Stop notification producers before cancelling consumers and closing their Redis.
    if app_context.notification_service:
        await app_context.notification_service.stop()

    task_list = dispatcher.get("task_list", [])
    if task_list:
        for task in task_list:
            task.cancel()
        results = await asyncio.gather(*task_list, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception) and not isinstance(
                result, asyncio.CancelledError
            ):
                logger.opt(exception=result).error(
                    "background task stopped with an error"
                )

    if app_context.notification_redis:
        await app_context.notification_redis.aclose()  # type: ignore[attr-defined]

    await stop_broker()
    with suppress(TelegramBadRequest):
        await bot.send_message(chat_id=config.admins[0], text="Bot stopped")


def init_sentry(dsn: str) -> None:
    """Init Sentry; loguru ERROR records and exceptions become events."""
    if len(dsn) <= 20:
        return
    sentry_sdk.init(
        dsn=dsn,
        integrations=[
            LoguruIntegration(level=logging.INFO, event_level=logging.ERROR),
        ],
        traces_sample_rate=1.0,
        profiles_sample_rate=1.0,
    )


async def main():
    init_sentry(config.sentry_dsn)

    # Creating DB connections pool
    from db.db_pool import db_pool

    default_bot_properties = DefaultBotProperties(parse_mode="HTML")
    session_kwargs: dict = {}
    if config.telegram_api_url:
        session_kwargs["api"] = TelegramAPIServer.from_base(
            config.telegram_api_url, is_local=True
        )
        logger.info(f"Using custom Telegram Bot API server: {config.telegram_api_url}")
    session: AiohttpSession = AiohttpSession(**session_kwargs)
    session.middleware(RetryRequestMiddleware())
    if config.test_mode:
        bot = Bot(
            token=config.test_bot_token.get_secret_value(),
            default=default_bot_properties,
            session=session,
        )
        print("start test")
    else:
        bot = Bot(
            token=config.bot_token.get_secret_value(),
            default=default_bot_properties,
            session=session,
        )

    storage = RedisStorage.from_url(config.redis_url)
    dp = Dispatcher(storage=storage)
    scheduler = AsyncIOScheduler(
        timezone="Europe/Podgorica"
    )  # str(tzlocal.get_localzone())
    scheduler.start()

    # Create Queues
    cheque_queue = asyncio.Queue()
    log_queue = asyncio.Queue()

    # Initialize Services
    from infrastructure.services.app_context import AppContext
    from infrastructure.services.localization_service import LocalizationService
    from infrastructure.persistence.repository_factory import (
        SqlAlchemyRepositoryFactory,
    )
    from infrastructure.services.stellar_service import StellarService

    from infrastructure.services.encryption_service import EncryptionService
    from infrastructure.services.stellar_sealedbox_service import (
        StellarSealedBoxService,
    )
    from services.ton_service import TonService
    from infrastructure.services.notification_service import (
        NotificationService,
    )
    from infrastructure.services.notification_coordinator import NotificationCoordinator
    from infrastructure.services.notification_redis_store import NotificationRedisStore
    from infrastructure.services.notification_badge_service import (
        NotificationBadgeService,
    )
    from infrastructure.workers.notification_delivery_worker import (
        NotificationDeliveryWorker,
    )
    from infrastructure.services.bot_health_service import BotHealthService
    from infrastructure.services.anchor_transaction_service import (
        AnchorTransactionService,
    )
    from infrastructure.services.sep24.token_store import Sep10TokenStore

    localization_service = LocalizationService(db_pool)
    await localization_service.load_languages(f"{config.start_path}/langs/")

    repository_factory = SqlAlchemyRepositoryFactory()
    from infrastructure.services.horizon_alerts import HorizonAdminAlerter
    from infrastructure.services.horizon_pool import setup_horizon_pools

    setup_horizon_pools(HorizonAdminAlerter(bot, config.admins[0]).notify)
    stellar_service = StellarService()
    encryption_service = EncryptionService()
    stellar_sealedbox_service = StellarSealedBoxService()
    ton_service = TonService()

    # Create UseCaseFactory for DI
    from infrastructure.factories.use_case_factory import UseCaseFactory
    from core.constants import CHEQUE_PUBLIC_KEY

    use_case_factory = UseCaseFactory(
        repository_factory,
        stellar_service,
        encryption_service,
        CHEQUE_PUBLIC_KEY,
        network_passphrase=config.network_passphrase,
    )

    from infrastructure.services.notification_history_service import (
        NotificationHistoryService,
    )

    notification_history = NotificationHistoryService(ttl_hours=12, max_per_user=50)
    bot_health_service = BotHealthService(db_pool=db_pool)

    notification_service = NotificationService(
        config,
        db_pool,
        bot,
        localization_service,
        dp,
        notification_history,
        bot_health_service=bot_health_service,
    )
    notification_redis = Redis.from_url(config.redis_url, decode_responses=True)
    notification_store = NotificationRedisStore(
        notification_redis,
        hold_seconds=config.notification_hold_seconds,
        lock_ttl_seconds=30,
    )
    notification_badge_service = NotificationBadgeService(
        bot=bot, redis=notification_redis, store=notification_store
    )
    notification_coordinator = NotificationCoordinator(
        store=notification_store,
        sender=notification_service,
        badge_refresher=notification_badge_service,
        min_send_interval_seconds=config.notification_chat_min_interval_seconds,
        cooldown_max_seconds=config.notification_chat_cooldown_max_seconds,
    )
    notification_service.set_notification_coordinator(notification_coordinator)
    notification_delivery_worker = NotificationDeliveryWorker(
        store=notification_store,
        coordinator=notification_coordinator,
        poll_interval_seconds=config.notification_delivery_poll_interval_seconds,
        batch_size=config.notification_delivery_batch_size,
    )
    anchor_transaction_service = AnchorTransactionService(
        token_store=Sep10TokenStore(notification_redis)
    )

    app_context = AppContext(
        bot=bot,
        db_pool=db_pool,
        admin_id=config.admins[0],
        cheque_queue=cheque_queue,
        log_queue=log_queue,
        repository_factory=repository_factory,
        stellar_service=stellar_service,
        ton_service=ton_service,
        encryption_service=encryption_service,
        localization_service=localization_service,
        dispatcher=dp,
        use_case_factory=use_case_factory,
        notification_service=notification_service,
        notification_history=notification_history,
        notification_coordinator=notification_coordinator,
        notification_redis=notification_redis,
        notification_store=notification_store,
        notification_delivery_worker=notification_delivery_worker,
        notification_badge_service=notification_badge_service,
        bot_health_service=bot_health_service,
        stellar_sealedbox_service=stellar_sealedbox_service,
        anchor_transaction_service=anchor_transaction_service,
    )

    dp["app_context"] = app_context

    setup_async_utils(bot, config.admins[0])
    if config.disable_scheduler:
        logger.info("Scheduler disabled by config (disable_scheduler)")
    else:
        scheduler_jobs(scheduler, db_pool, dp, app_context)

    await bot_add_routers(bot, dp, db_pool, app_context, localization_service)

    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    logger.info(f"Starting MMWB Bot (commit: {get_git_commit()})")
    logger.add("logs/mmwb.log", rotation="1 MB")
    try:
        uvloop.install()
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.error("Exit")
