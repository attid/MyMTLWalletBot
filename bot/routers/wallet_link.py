"""Explicitly gated device pairing. Only public wallet labels reach Telegram."""

import secrets
import ssl
from typing import Any, Protocol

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


class Exchange(Protocol):
    async def __call__(
        self,
        rid: str,
        owner: int,
        action: str,
        ids: list[str],
        /,
        *,
        backup_ids: list[str] | None = None,
        manage_devices: bool = False,
        permissions: dict[str, str] | None = None,
    ) -> dict[str, Any]: ...


async def exchange(
    rid: str,
    owner: int,
    action: str,
    ids: list[str],
    *,
    backup_ids: list[str] | None = None,
    manage_devices: bool = False,
    permissions: dict[str, str] | None = None,
) -> dict[str, Any]:
    path = "link"
    payload: dict[str, Any] = {"rid": rid, "owner": owner, "action": action, "ids": ids}
    if permissions:
        payload["permissions"] = permissions
    if manage_devices:
        payload["manage_devices"] = True
    if backup_ids:
        payload["backup_ids"] = backup_ids
    if action == "create_request":
        path = "inbox"
        payload = {
            "owner": owner,
            "source": ids[0],
            "destination": ids[1],
            "amount": ids[2],
        }
    tls = ssl.create_default_context(cafile="/run/wallet-link/ca.pem")
    tls.load_cert_chain("/run/wallet-link/cert.pem", "/run/wallet-link/key.pem")
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as client:
        async with client.post(
            "https://link-telegram:8443/internal/" + path,
            ssl=tls,
            allow_redirects=False,
            json=payload,
        ) as result:
            result.raise_for_status()
            return await result.json()


def make_router(
    call: Exchange = exchange, *, mainnet: bool = False, operations: bool = False
) -> Router:
    custom = mainnet and operations
    labels = {
        "view": "Просмотр",
        "payment": "Переводы",
        "pay_swap": "Переводы, обмен, ордера, активы",
        "inbox": "Заявки на подпись",
    }
    network = "Mainnet" if mainnet else "Testnet"
    router = Router(name=network.lower() + "-link")
    router.message.filter(F.chat.type == "private")
    if custom:
        from routers.wallet_container import install

        install(router)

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
            eligible = {
                i for i in selected if not mainnet and available[i].get("backup")
            }
            rights = dict(data.get("link_rights", {})) if custom else {}
            if action.startswith("right.") and custom:
                i = action[6:]
                if i not in selected:
                    return
                modes = ["view"]
                if available[i].get("payment"):
                    modes.extend(["payment", "pay_swap"])
                if available[i].get("inbox"):
                    modes.append("inbox")
                rights[i] = modes[(modes.index(rights.get(i, "view")) + 1) % len(modes)]
            backups = set(data.get("link_backups", []))
            management = bool(data.get("link_management"))
            token = data.get("link_backup_token")
            if action.startswith(("save.", "both.", "pay.", "swap.")):
                mode, supplied = action.split(".", 1)
                if (
                    not token
                    or supplied != token
                    or not (backups or management or rights)
                    or not backups <= eligible
                ):
                    return
                action = {
                    "save": "approve",
                    "both": "approve_inbox",
                    "pay": "approve_payment",
                    "swap": "approve_swap",
                }[mode]
            elif (backups or management or rights) and action.startswith("approve"):
                return
            if mainnet and action in (
                "approve_payment",
                "approve_swap",
                "approve_inbox",
            ):
                return
            if action in (
                "approve",
                "approve_payment",
                "approve_swap",
                "approve_inbox",
                "deny",
            ):
                if action == "deny" or selected:
                    if rights and action == "approve":
                        await call(
                            rid,
                            user,
                            action,
                            sorted(selected),
                            permissions=rights,
                            manage_devices=management,
                        )
                    elif management and action != "deny":
                        await call(
                            rid,
                            user,
                            action,
                            sorted(selected),
                            backup_ids=sorted(backups),
                            manage_devices=True,
                        )
                    elif backups and action != "deny":
                        await call(
                            rid,
                            user,
                            action,
                            sorted(selected),
                            backup_ids=sorted(backups),
                        )
                    else:
                        await call(rid, user, action, sorted(selected))
                    await clear_state(state)
                    await send_message(
                        session,
                        user,
                        "Выбор подтверждён. Вернитесь в MTL Wallet и нажмите «Завершить подключение». Ключи кошельков не передаются."
                        if action != "deny"
                        else "Подключение отклонено.",
                        app_context=app_context,
                    )
                    return
            elif action == "management" and selected:
                management = not management
            elif action == "all":
                selected = set(available)
            elif action in available:
                selected.symmetric_difference_update([action])
            elif action.startswith("copy.") and action[5:] in eligible:
                backups.symmetric_difference_update([action[5:]])
            backups.intersection_update(eligible & selected)
            management = management and bool(selected)
            rights = {i: p for i, p in rights.items() if i in selected and p != "view"}
            token = (
                secrets.token_urlsafe(9) if backups or management or rights else None
            )
            await state.update_data(
                link_request=rid,
                link_rights=rights,
                link_selection=sorted(selected),
                link_backups=sorted(backups),
                link_backup_token=token,
                link_management=management,
            )

            def button(label: str, value: str):
                return types.InlineKeyboardButton(
                    text=label, callback_data=f"wl:{rid}:{value}"
                )

            buttons = []
            for i, v in available.items():
                suffix = {
                    "просмотр": " · Только просмотр",
                    "бесплатный": " · Free",
                }.get(v["kind"], "")
                row = [
                    button(
                        f"{'☑' if i in selected else '☐'} {v['address'][:4]}…{v['address'][-4:]}{suffix}",
                        i,
                    )
                ]
                if not mainnet and i in selected and v.get("backup"):
                    row.append(
                        button(f"{'☑' if i in backups else '☐'} Копии", "copy." + i)
                    )
                buttons.append(row)
                if custom and i in selected and (v.get("payment") or v.get("inbox")):
                    buttons.append(
                        [button("↳ " + labels[rights.get(i, "view")], "right." + i)]
                    )
            buttons.append([button("Выбрать все", "all"), button("Отмена", "deny")])
            if selected:
                buttons.append(
                    [
                        button(
                            ("☑" if management else "☐") + " Управление устройствами",
                            "management",
                        )
                    ]
                )
                suffix = f" и копии ({len(backups)})" if backups else ""
                if management:
                    suffix += " + управление"
                buttons.append(
                    [
                        button(
                            ("Подтвердить выбранные права" if rights else "Просмотр")
                            + suffix
                            if token
                            else "Только просмотр",
                            f"save.{token}" if token else "approve",
                        )
                    ]
                )
                if not mainnet and all(available[i].get("inbox") for i in selected):
                    buttons.append(
                        [
                            button(
                                "Заявки в MTL Wallet" + suffix
                                if token
                                else "Получать заявки на подпись в MTL Wallet",
                                f"both.{token}" if token else "approve_inbox",
                            )
                        ]
                    )
                if not mainnet and all(available[i].get("payment") for i in selected):
                    buttons.append(
                        [
                            button(
                                "Переводы с Passkey" + suffix
                                if token
                                else "Разрешить переводы с Passkey",
                                f"pay.{token}" if token else "approve_payment",
                            )
                        ]
                    )
                    buttons.append(
                        [
                            button(
                                "Переводы и обмен с Passkey" + suffix,
                                f"swap.{token}" if token else "approve_swap",
                            )
                        ]
                    )
            await send_message(
                session,
                user,
                f"{network} · Выберите кошельки\n{info['label']} · {info['fingerprint'][:12]}\nСверьте код {info['code']} на своём устройстве. Если запрос чужой, отмените."
                + (
                    "\nНажмите на право под адресом, чтобы изменить его. Операции Free требуют Passkey."
                    if custom
                    else ""
                )
                + (
                    "\nУстройство сможет видеть все подключения и отзывать их доступ с подтверждением Passkey."
                    if management
                    else ""
                )
                + (
                    "\n«Копии» разрешает устройству создавать и удалять зашифрованные копии этого адреса. Загрузку нужно подтвердить отдельно в MTL Wallet."
                    if any(available[i].get("backup") for i in selected)
                    else ""
                ),
                reply_markup=types.InlineKeyboardMarkup(inline_keyboard=buttons),
                app_context=app_context,
            )
        except (aiohttp.ClientError, OSError, TimeoutError):
            await clear_state(state)
            await send_message(
                session,
                user,
                "Нет доступных кошельков или запрос недоступен. Начните заново в MTL Wallet.",
                app_context=app_context,
            )

    @router.message(Command("start"), F.text.regexp(r"^/start pwa_[A-Za-z0-9_-]{32}$"))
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
        rid = (command.args or "")[4:] if command.command == "start" else command.args
        if not rid or len(rid) != 32:
            await send_message(
                session,
                user,
                f"Скопируйте команду из MTL Wallet ({network}).",
                app_context=app_context,
            )
            return
        await render(session, user, state, app_context, rid, "open")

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

    async def devices(session, user, state, app_context, choice=None):
        nonce = secrets.token_hex(8)
        options = []
        buttons = []

        def add(text, value):
            buttons.append(
                [
                    types.InlineKeyboardButton(
                        text=text, callback_data=f"wd:{nonce}:{len(options)}"
                    )
                ]
            )
            options.append(value)

        try:
            mode, device, page = choice or ("list", "0" * 32, 0)
            if mode == "confirm":
                action, ids = page
                await call(device, user, action, ids)
                text = "Доступ отозван. Незавершённые подключения отменены."
                add("Показать устройства", None)
            elif mode == "ask":
                action, ids, label = page
                text = f"Отозвать доступ?\n{label}\nВсе незавершённые подключения будут отменены. Локальные ключи останутся на устройстве."
                add("Да, отозвать", ["confirm", device, [action, ids]])
                add("Отмена", None)
            else:
                rows = (await call(device, user, "devices", []))["devices"]
                if mode == "detail" and device in rows:
                    item = rows[device]
                    label = f"{item['label']} · {item['fingerprint']}"
                    text = f"{network} · {label}\nВыберите кошелёк для отзыва или отключите устройство целиком."
                    entries = list(item["grants"].items())
                    for key, address in entries[page : page + 8]:
                        add(
                            f"Отключить {address[:4]}…{address[-4:]}",
                            [
                                "ask",
                                device,
                                ["revoke_grant", [key], label + "\n" + address],
                            ],
                        )
                    add(
                        "Отключить устройство",
                        ["ask", device, ["revoke_device", [], label]],
                    )
                    add("Все устройства", None)
                else:
                    mode = "list"
                    text = f"{network} · Устройства ({len(rows)})\nВыберите устройство для управления доступом."
                    entries = list(rows.items())
                    for key, item in entries[page : page + 8]:
                        add(
                            f"{item['label']} · {item['fingerprint']} ({len(item['grants'])})",
                            ["detail", key, 0],
                        )
                    add(
                        "Отозвать все подключения",
                        [
                            "ask",
                            "0" * 32,
                            ["revoke_all", [], "Все устройства и все кошельки"],
                        ],
                    )
                if page:
                    add("Назад", [mode, device, page - 8])
                if page + 8 < len(entries):
                    add("Далее", [mode, device, page + 8])
        except (aiohttp.ClientError, OSError, TimeoutError):
            text = "Не удалось проверить доступ. Обновите список через /walletdevices."
        await state.update_data(device_menu=nonce, device_choices=options)
        await send_message(
            session,
            user,
            text,
            reply_markup=types.InlineKeyboardMarkup(inline_keyboard=buttons)
            if buttons
            else None,
            app_context=app_context,
        )

    @router.message(Command("walletdevices"))
    async def list_devices(
        message: types.Message,
        state: FSMContext,
        session: AsyncSession,
        app_context: AppContext,
    ):
        user = message.chat.id
        await clear_state(state)
        await clear_last_message_id(user, app_context=app_context)
        await devices(session, user, state, app_context)

    @router.callback_query(F.data.startswith("wd:"))
    async def manage_device(
        callback: types.CallbackQuery,
        state: FSMContext,
        session: AsyncSession,
        app_context: AppContext,
    ):
        await callback.answer()
        user = callback.from_user.id
        parts = (callback.data or "").split(":")
        data = await state.get_data()
        choices = data.get("device_choices", [])
        if (
            not callback.message
            or callback.message.chat.type != "private"
            or callback.message.chat.id != user
            or len(parts) != 3
            or parts[1] != data.get("device_menu")
            or not parts[2].isdecimal()
            or int(parts[2]) >= len(choices)
        ):
            return
        await state.update_data(device_menu=None, device_choices=[])
        await devices(session, user, state, app_context, choices[int(parts[2])])

    if mainnet and not custom:
        return router

    @router.message(Command("pwapay", "pwastatus", "pwacancel"))
    async def inbox_command(
        message: types.Message,
        command: CommandObject,
        state: FSMContext,
        session: AsyncSession,
        app_context: AppContext,
    ):
        user = message.chat.id
        await clear_state(state)
        await clear_last_message_id(user, app_context=app_context)
        args = (command.args or "").split()
        text = f"{network} · /pwapay адрес_наблюдения адрес_получателя сумма_XLM"
        try:
            if command.command == "pwapay":
                if len(args) == 3:
                    result = await call("", user, "create_request", args)
                    rid = result["requestId"]
                    text = f"{network} · {args[2]} XLM\nЗаявка создана на 5 минут. В MTL Wallet откройте «На подпись».\n\n/pwastatus {rid}\n/pwacancel {rid}"
            elif len(args) == 1 and len(args[0]) == 32:
                action = (
                    "cancel_request"
                    if command.command == "pwacancel"
                    else "request_status"
                )
                result = await call(args[0], user, action, [])
                status = {
                    "pending": "Ожидает подписи",
                    "cancelled": "Отменено",
                    "queued": "В очереди",
                    "sending": "Отправляется",
                    "sent": "Подтверждено",
                    "rejected": "Отклонено",
                    "unknown": "Проверьте результат в Horizon перед повтором",
                }
                text = f"{network} · {status[result['state']]}\n{result['txHash']}"
            else:
                text = f"/{command.command} идентификатор_заявки"
        except (aiohttp.ClientError, OSError, TimeoutError):
            text = "Заявка недоступна. Проверьте адреса, сумму и действующие заявки. Перед повтором проверьте историю."
        await send_message(session, user, text, app_context=app_context)

    return router
