"""Explicitly gated Testnet pairing. Only public wallet labels reach Telegram."""

import ssl
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp
from aiogram import F, Router, types
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from sqlalchemy.ext.asyncio import AsyncSession

from infrastructure.services.app_context import AppContext
from infrastructure.utils.telegram_utils import (
    clear_last_message_id,
    clear_state,
    send_message,
)

Exchange = Callable[[str, int, str, list[str]], Awaitable[dict[str, Any]]]


async def exchange(rid: str, owner: int, action: str, ids: list[str]) -> dict[str, Any]:
    tls = ssl.create_default_context(cafile="/run/wallet-link/ca.pem")
    tls.load_cert_chain("/run/wallet-link/cert.pem", "/run/wallet-link/key.pem")
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=6)) as client:
        async with client.post(
            "https://link-telegram:8443/internal/link",
            ssl=tls,
            allow_redirects=False,
            json={"rid": rid, "owner": owner, "action": action, "ids": ids},
        ) as result:
            result.raise_for_status()
            return await result.json()


def make_router(call: Exchange = exchange) -> Router:
    router = Router(name="testnet-link")
    router.message.filter(F.chat.type == "private")

    async def render(
        session: AsyncSession,
        user: int,
        state: FSMContext,
        app_context: AppContext,
        rid: str,
        action: str,
    ):
        data = await state.get_data()
        selected = set(data.get("link_selection", []))
        try:
            info = await call(rid, user, "open", [])
            available = info["available"]
            selected.intersection_update(available)
            if action in ("approve", "deny"):
                if action == "deny" or selected:
                    await call(rid, user, action, sorted(selected))
                    await clear_state(state)
                    await send_message(
                        session,
                        user,
                        "Подтверждено. Завершите в PWA."
                        if action == "approve"
                        else "Подключение отклонено.",
                        app_context=app_context,
                    )
                    return
            elif action == "all":
                selected = set(available)
            elif action in available:
                selected.symmetric_difference_update([action])
            await state.update_data(link_request=rid, link_selection=sorted(selected))

            def button(label: str, value: str):
                return types.InlineKeyboardButton(
                    text=label, callback_data=f"wl:{rid}:{value}"
                )

            buttons = [
                [
                    button(
                        f"{'☑' if i in selected else '☐'} {v['kind']} {v['address'][:6]}…{v['address'][-6:]}",
                        i,
                    )
                ]
                for i, v in available.items()
            ]
            buttons.append([button("Выбрать все", "all"), button("Отмена", "deny")])
            if selected:
                buttons.append([button("Подтвердить выбор", "approve")])
            await send_message(
                session,
                user,
                f"Testnet · Только просмотр\n{info['label']} · {info['fingerprint'][:12]}\nСверьте код {info['code']} на своём устройстве. Если запрос чужой, отмените.",
                reply_markup=types.InlineKeyboardMarkup(inline_keyboard=buttons),
                app_context=app_context,
            )
        except (aiohttp.ClientError, OSError, TimeoutError):
            await clear_state(state)
            await send_message(
                session,
                user,
                "Нет доступных кошельков или запрос недоступен. Начните заново в PWA.",
                app_context=app_context,
            )

    @router.message(Command("linkwallet"))
    async def begin(
        message: types.Message,
        command: CommandObject,
        state: FSMContext,
        session: AsyncSession,
        app_context: AppContext,
    ):
        user = message.chat.id
        await clear_state(state)
        await clear_last_message_id(user, app_context=app_context)
        if not command.args or len(command.args) != 32:
            await send_message(
                session,
                user,
                "Скопируйте команду из MTL Testnet.",
                app_context=app_context,
            )
            return
        await render(session, user, state, app_context, command.args, "open")

    @router.callback_query(F.data.startswith("wl:"))
    async def callback(
        callback: types.CallbackQuery,
        state: FSMContext,
        session: AsyncSession,
        app_context: AppContext,
    ):
        await callback.answer()
        parts = (callback.data or "").split(":")
        if (
            not callback.message
            or callback.message.chat.id != callback.from_user.id
            or len(parts) != 3
            or (await state.get_data()).get("link_request") != parts[1]
        ):
            return
        await render(
            session, callback.from_user.id, state, app_context, parts[1], parts[2]
        )

    return router
