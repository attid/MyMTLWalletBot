"""Tiny router used only by the pilot tests.

It exists to show the shape real routers will need later: a screen rendered
through ``send_message`` (so ``last_message_id`` is tracked, rules 9/10) and a
button whose handler renders the next screen in place.
"""

from aiogram import F, Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from sqlalchemy.ext.asyncio import AsyncSession

from infrastructure.utils.telegram_utils import send_message

router = Router(name="pilot")
router.message.filter(F.chat.type == "private")

NEXT_CALLBACK = "pilot:next"


def _keyboard() -> types.InlineKeyboardMarkup:
    return types.InlineKeyboardMarkup(
        inline_keyboard=[
            [types.InlineKeyboardButton(text="Next", callback_data=NEXT_CALLBACK)]
        ]
    )


async def _render(session: AsyncSession, user_id: int, text: str, app_context) -> None:
    await send_message(
        session,
        user_id,
        text,
        reply_markup=_keyboard(),
        app_context=app_context,
    )


@router.message(Command(commands=["pilot"]))
async def cmd_pilot(
    message: types.Message,
    session: AsyncSession,
    app_context,
) -> None:
    if message.from_user is None:
        return
    await _render(session, message.from_user.id, "pilot: first screen", app_context)


@router.callback_query(F.data == NEXT_CALLBACK)
async def cb_pilot_next(
    callback: types.CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    app_context,
) -> None:
    if callback.from_user is None:
        return
    await callback.answer()
    await _render(session, callback.from_user.id, "pilot: second screen", app_context)
