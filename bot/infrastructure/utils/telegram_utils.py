from contextlib import suppress
from html import escape
from typing import Union, Any, Optional
from aiogram import types, Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from keyboards.common_keyboards import get_kb_return, get_kb_send, get_return_button

from other.lang_tools import my_gettext
from other.web_tools import get_web_request
from other.sep7_callback import callback_button_name, callback_host
from infrastructure.services.app_context import AppContext
from infrastructure.services.notification_badge_service import (
    NotificationBadgeService,
    UiMarkupLeaseLost,
    UiMarkupLockUnavailable,
    await_ui_markup_lease_operation,
    ensure_ui_markup_lease,
)

from infrastructure.utils.common_utils import get_user_id

TELEGRAM_API_ERROR: Any = object()
TEXT_DOCUMENT_CAPTION_LIMIT = 1000


def build_text_document_caption(payload: bytes) -> str | None:
    """Return a safe monospaced caption for a short UTF-8 document."""
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not text or len(text) > TEXT_DOCUMENT_CAPTION_LIMIT:
        return None
    return f"<code>{escape(text)}</code>"


async def send_message(
    session: Optional[AsyncSession],
    user_id: Union[types.CallbackQuery, types.Message, int],
    msg: str,
    reply_markup=None,
    need_new_msg=None,
    parse_mode="HTML",
    *,
    bot: Optional[Bot] = None,
    app_context: Optional[AppContext] = None,
):
    # Resolve bot and dispatcher from app_context or direct parameters
    user_id = get_user_id(user_id)

    current_bot = bot if bot else (app_context.bot if app_context else None)
    current_dispatcher = app_context.dispatcher if app_context else None

    if not current_bot:
        logger.error("send_message: Bot instance not provided")
        return

    if not current_dispatcher:
        logger.error("send_message: Dispatcher not provided")
        return

    badge_service = getattr(app_context, "notification_badge_service", None)
    if isinstance(badge_service, NotificationBadgeService):
        try:
            async with badge_service.ui_markup_lock(user_id) as lease_lost:
                decorated_markup = await badge_service.decorate_markup(
                    user_id, reply_markup
                )
                try:
                    await _send_ui_message(
                        current_bot=current_bot,
                        current_dispatcher=current_dispatcher,
                        user_id=user_id,
                        msg=msg,
                        reply_markup=decorated_markup,
                        base_reply_markup=reply_markup,
                        need_new_msg=need_new_msg,
                        parse_mode=parse_mode,
                        badge_service=badge_service,
                        lease_lost=lease_lost,
                    )
                except UiMarkupLeaseLost:
                    return
        except UiMarkupLockUnavailable:
            logger.bind(
                event="notification_badge_ui_lock_unavailable", user_id=user_id
            ).info("rendering UI without notification badge after lock contention")
            await _send_ui_message(
                current_bot=current_bot,
                current_dispatcher=current_dispatcher,
                user_id=user_id,
                msg=msg,
                reply_markup=reply_markup,
                base_reply_markup=reply_markup,
                need_new_msg=need_new_msg,
                parse_mode=parse_mode,
            )
        return

    await _send_ui_message(
        current_bot=current_bot,
        current_dispatcher=current_dispatcher,
        user_id=user_id,
        msg=msg,
        reply_markup=reply_markup,
        base_reply_markup=reply_markup,
        need_new_msg=need_new_msg,
        parse_mode=parse_mode,
    )


async def _send_ui_message(
    *,
    current_bot: Bot,
    current_dispatcher,
    user_id: int,
    msg: str,
    reply_markup,
    base_reply_markup,
    need_new_msg,
    parse_mode: str,
    badge_service=None,
    lease_lost=None,
):
    if not isinstance(msg, str) or not msg:
        raise ValueError("UI message text must be a non-empty string")

    fsm_storage_key = StorageKey(
        bot_id=current_bot.id, user_id=user_id, chat_id=user_id
    )
    data = await current_dispatcher.storage.get_data(key=fsm_storage_key)
    msg_id = data.get("last_message_id", 0)
    if need_new_msg:
        new_msg = await _await_telegram_ui_operation(
            lease_lost,
            user_id=user_id,
            operation="send_ui_message",
            awaitable_factory=lambda: current_bot.send_message(
                user_id,
                msg,
                reply_markup=reply_markup,
                parse_mode=parse_mode,
                disable_web_page_preview=True,
            ),
        )
        if msg_id > 0:
            with suppress(TelegramBadRequest):
                await _await_telegram_ui_operation(
                    lease_lost,
                    user_id=user_id,
                    operation="delete_previous_ui_message",
                    awaitable_factory=lambda: current_bot.delete_message(
                        user_id, msg_id
                    ),
                )
        await current_dispatcher.storage.update_data(
            key=fsm_storage_key, data={"last_message_id": new_msg.message_id}
        )
        await _capture_base_markup(
            badge_service,
            user_id,
            new_msg.message_id,
            base_reply_markup,
            lease_lost=lease_lost,
        )
    else:
        if msg_id > 0:
            try:
                await _await_telegram_ui_operation(
                    lease_lost,
                    user_id=user_id,
                    operation="edit_ui_message_text",
                    awaitable_factory=lambda: current_bot.edit_message_text(
                        text=msg,
                        chat_id=user_id,
                        message_id=msg_id,
                        reply_markup=reply_markup,
                        parse_mode=parse_mode,
                        disable_web_page_preview=True,
                    ),
                )
                await _capture_base_markup(
                    badge_service,
                    user_id,
                    msg_id,
                    base_reply_markup,
                    lease_lost=lease_lost,
                )
                return
            except UiMarkupLeaseLost:
                raise
            except Exception as ex:
                logger.info(["send_message edit_text error", ex.__class__])

        new_msg = await _await_telegram_ui_operation(
            lease_lost,
            user_id=user_id,
            operation="send_ui_message",
            awaitable_factory=lambda: current_bot.send_message(
                user_id,
                msg,
                reply_markup=reply_markup,
                parse_mode=parse_mode,
                disable_web_page_preview=True,
            ),
        )
        await current_dispatcher.storage.update_data(
            key=fsm_storage_key, data={"last_message_id": new_msg.message_id}
        )
        await _capture_base_markup(
            badge_service,
            user_id,
            new_msg.message_id,
            base_reply_markup,
            lease_lost=lease_lost,
        )


async def send_ui_document(
    user_id: int,
    document: types.InputFile,
    *,
    caption: str | None = None,
    reply_markup=None,
    parse_mode: str = "HTML",
    app_context: AppContext,
) -> types.Message | None:
    """Send a document as the user's tracked interactive UI screen."""
    badge_service = getattr(app_context, "notification_badge_service", None)
    if isinstance(badge_service, NotificationBadgeService):
        try:
            async with badge_service.ui_markup_lock(user_id) as lease_lost:
                decorated_markup = await badge_service.decorate_markup(
                    user_id, reply_markup
                )
                return await _send_ui_document(
                    current_bot=app_context.bot,
                    current_dispatcher=app_context.dispatcher,
                    user_id=user_id,
                    document=document,
                    caption=caption,
                    reply_markup=decorated_markup,
                    base_reply_markup=reply_markup,
                    parse_mode=parse_mode,
                    badge_service=badge_service,
                    lease_lost=lease_lost,
                )
        except UiMarkupLeaseLost:
            return None
        except UiMarkupLockUnavailable:
            logger.bind(
                event="notification_badge_ui_lock_unavailable", user_id=user_id
            ).info(
                "rendering document UI without notification badge after lock contention"
            )

    return await _send_ui_document(
        current_bot=app_context.bot,
        current_dispatcher=app_context.dispatcher,
        user_id=user_id,
        document=document,
        caption=caption,
        reply_markup=reply_markup,
        base_reply_markup=reply_markup,
        parse_mode=parse_mode,
    )


async def _send_ui_document(
    *,
    current_bot: Bot,
    current_dispatcher,
    user_id: int,
    document: types.InputFile,
    caption: str | None,
    reply_markup,
    base_reply_markup,
    parse_mode: str,
    badge_service=None,
    lease_lost=None,
) -> types.Message:
    fsm_storage_key = StorageKey(
        bot_id=current_bot.id, user_id=user_id, chat_id=user_id
    )
    data = await current_dispatcher.storage.get_data(key=fsm_storage_key)
    previous_message_id = int(data.get("last_message_id", 0))
    new_message = await _await_telegram_ui_operation(
        lease_lost,
        user_id=user_id,
        operation="send_ui_document",
        awaitable_factory=lambda: current_bot.send_document(
            user_id,
            document,
            caption=caption,
            reply_markup=reply_markup,
            parse_mode=parse_mode,
        ),
    )
    if previous_message_id > 0:
        with suppress(TelegramBadRequest):
            await _await_telegram_ui_operation(
                lease_lost,
                user_id=user_id,
                operation="delete_previous_ui_message",
                awaitable_factory=lambda: current_bot.delete_message(
                    user_id, previous_message_id
                ),
            )
    await current_dispatcher.storage.update_data(
        key=fsm_storage_key, data={"last_message_id": new_message.message_id}
    )
    await _capture_base_markup(
        badge_service,
        user_id,
        new_message.message_id,
        base_reply_markup,
        lease_lost=lease_lost,
    )
    return new_message


async def _await_telegram_ui_operation(
    lease_lost,
    *,
    user_id: int,
    operation: str,
    awaitable_factory,
):
    """Fence a Telegram UI mutation against lost distributed ownership."""
    ensure_ui_markup_lease(lease_lost, user_id=user_id, operation=operation)
    return await await_ui_markup_lease_operation(
        lease_lost,
        user_id=user_id,
        operation=operation,
        awaitable_factory=awaitable_factory,
    )


async def _capture_base_markup(
    badge_service,
    user_id: int,
    message_id: int,
    reply_markup: object | None,
    *,
    lease_lost=None,
) -> None:
    """Persist only successful UI render base markup, never derived badges."""
    if badge_service is None:
        return
    try:
        ensure_ui_markup_lease(
            lease_lost, user_id=user_id, operation="capture_base_markup"
        )
    except UiMarkupLeaseLost:
        return
    try:
        await badge_service.capture_base_markup_locked(
            user_id, message_id, reply_markup, lease_lost=lease_lost
        )
    except UiMarkupLeaseLost:
        return
    except Exception:
        logger.bind(
            event="notification_badge_base_capture_failed", user_id=user_id
        ).exception("notification badge base markup capture failed")


async def cmd_show_sign(
    session: AsyncSession,
    chat_id: int,
    state: FSMContext,
    msg="",
    use_send=False,
    xdr_uri=None,
    parse_mode="HTML",
    *,
    app_context: AppContext,
):
    # msg = msg + my_gettext(chat_id, 'send_xdr', app_context=app_context)
    data = await state.get_data()
    tools = data.get("tools")
    callback_url = data.get("callback_url")
    wallet_connect = data.get("wallet_connect")

    if not use_send:
        await get_web_request(
            "POST",
            url="https://vault.lobstr.co/api/transactions/",
            json={"xdr": xdr_uri},
        )

    too_long = len(msg) > 4000
    if use_send:
        kb = get_kb_send(chat_id, app_context=app_context)
        if tools:
            kb = get_kb_send(chat_id, with_tools=tools, app_context=app_context)
        if callback_url:
            host = callback_host(callback_url)
            kb = get_kb_send(
                chat_id,
                with_tools=True,
                tool_name=callback_button_name(host),
                can_send=False,
                app_context=app_context,
            )
            if host and not too_long:
                # Destination leads the screen so the user sees where the
                # signed XDR goes before the XDR itself.
                destination = my_gettext(
                    chat_id,
                    "callback_destination",
                    (escape(host),),
                    app_context=app_context,
                )
                msg = f"<b>{destination}</b>\n\n{msg}"
        if wallet_connect:
            kb = get_kb_send(
                chat_id,
                with_tools=True,
                tool_name="wallet_connect",
                can_send=False,
                app_context=app_context,
            )

    elif xdr_uri:
        from urllib.parse import urlencode, quote

        params = {"xdr": xdr_uri}
        url = "https://eurmtl.me/uri?" + urlencode(params, quote_via=quote)

        buttons = [
            get_return_button(chat_id, app_context=app_context),
            [types.InlineKeyboardButton(text="Sign Tools", url=url)],
        ]
        kb = types.InlineKeyboardMarkup(inline_keyboard=buttons)
    else:
        kb = get_kb_return(chat_id, app_context=app_context)

    if too_long:
        await send_message(
            session,
            chat_id,
            my_gettext(chat_id, "big_xdr", app_context=app_context),
            reply_markup=kb,
            parse_mode=parse_mode,
            app_context=app_context,
        )
    else:
        await send_message(
            session,
            chat_id,
            msg,
            reply_markup=kb,
            parse_mode=parse_mode,
            app_context=app_context,
        )


async def check_username(
    user_id: int, app_context: AppContext
) -> Union[str, None, object]:
    try:
        chat = await app_context.bot.get_chat(user_id)
        return chat.username
    except TelegramBadRequest as e:
        logger.warning(
            f"Telegram API error (TelegramBadRequest) when checking username for user_id={user_id}: {e}"
        )
        return TELEGRAM_API_ERROR
    except Exception as e:
        logger.error(
            f"Unexpected error when checking username for user_id={user_id}: {e}"
        )
        return TELEGRAM_API_ERROR


async def clear_state(state: FSMContext):
    # если надо очистить стейт то удаляем все кроме этого
    data = await state.get_data()

    # Очищаем pending TX в Redis
    user_id = data.get("user_id")
    if user_id:
        from other import faststream_tools

        await faststream_tools.clear_pending_tx(user_id)
        await faststream_tools.clear_pending_sealedbox(user_id)

    await state.set_data(
        {
            "show_more": data.get("show_more", False),
            "user_name": data.get("user_name", ""),
            "user_id": data.get("user_id", 1),
            "user_lang": data.get("user_lang", "en"),
            "last_message_id": data.get("last_message_id", 0),
            "mtlap": data.get("mtlap", None),
            "use_ton": data.get("use_ton", None),
        }
    )
    await state.set_state(None)


def long_line() -> str:
    return "".ljust(30, "⠀")  # was 53


async def set_last_message_id(chat_id: int, msg_id: int, app_context: AppContext):
    dispatcher = app_context.dispatcher
    assert dispatcher is not None, "Dispatcher must be initialized in app_context"
    fsm_storage_key = StorageKey(
        bot_id=app_context.bot.id, user_id=chat_id, chat_id=chat_id
    )
    # data = await dp.storage.get_data(key=fsm_storage_key)
    await dispatcher.storage.update_data(
        key=fsm_storage_key, data={"last_message_id": msg_id}
    )


async def clear_last_message_id(chat_id: int, app_context: AppContext):
    await set_last_message_id(chat_id, 0, app_context=app_context)
