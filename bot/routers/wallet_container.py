"""Explicit consent for a device-specific copy of a personal Stellar key."""

import asyncio
import base64
import hashlib
import secrets
import time
from types import SimpleNamespace
from aiohttp import ClientError

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.state import State, StatesGroup
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from sqlalchemy import text
from stellar_sdk import Keypair

from infrastructure.utils.telegram_utils import (
    clear_last_message_id,
    clear_state,
    send_message,
)
from other import faststream_tools
from other.stellar_tools import _decrypt_wallet_secret


class Wrap(StatesGroup):
    verify = State()
    unlock = State()


def context(row):
    return f"mtl.mainnet.v1.{row.device_id}.{row.public_key}.{row.destination}"


def code(row):
    return hashlib.sha256(
        f"{context(row)}.{row.recipient}.{row.rid}".encode()
    ).hexdigest()[:12]


def wrap(row, secret):
    key = serialization.load_der_public_key(
        base64.urlsafe_b64decode(row.recipient + "=")
    )
    if (
        not isinstance(key, rsa.RSAPublicKey)
        or key.key_size != 3072
        or key.public_numbers().e != 65537
    ):
        raise ValueError
    if Keypair.from_secret(secret).public_key != row.public_key:
        raise ValueError
    encrypted = key.encrypt(
        secret.encode(),
        padding.OAEP(
            mgf=padding.MGF1(hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=context(row).encode(),
        ),
    )
    return base64.urlsafe_b64encode(encrypted).decode()


async def lookup(session, owner, rid):
    if rid.startswith("copy_") and len(rid) == 37:
        from routers.wallet_link import exchange

        try:
            target = await exchange(rid[5:], owner, "copy_open", [])
        except (ClientError, TimeoutError):
            return None
        row = (
            await session.execute(
                text("""select id,use_pin from mymtlwalletbot
        where user_id=:owner and public_key=:address and free_wallet=0 and need_delete=0 and use_pin in (0,1,2)"""),
                dict(owner=owner, address=target["address"]),
            )
        ).one_or_none()
        if not row:
            return None
        return SimpleNamespace(
            rid=rid,
            device_id=rid,
            wallet_id=row.id,
            grant_version=0,
            destination="local",
            recipient=target["recipient"],
            public_key=target["address"],
            use_pin=row.use_pin,
        )

    return (
        await session.execute(
            text("""
        select r.rid,r.device_id,r.wallet_id,r.grant_version,r.destination,r.recipient,w.public_key,w.use_pin
        from wallet_wrap_requests r join wallet_devices d on d.device_id=r.device_id
        join wallet_device_access g on g.device_id=d.device_id and g.wallet_id=r.wallet_id
        join mymtlwalletbot w on w.id=r.wallet_id and w.public_key=g.address_snapshot
        where r.rid=:rid and d.owner_id=:owner and w.user_id=:owner and d.revoked_at is null
        and d.network='mainnet' and g.permission='inbox' and g.grant_version=r.grant_version
        and w.free_wallet=0 and w.need_delete=0 and w.use_pin in (0,1,2) and r.expires_at>:now
    """),
            dict(owner=owner, rid=rid, now=int(time.time())),
        )
    ).one_or_none()


async def issue(session, owner, rid, expected, password):
    await session.execute(
        text("select epoch from wallet_owners where owner_id=:owner with lock"),
        {"owner": owner},
    )
    row = await lookup(session, owner, rid)
    if not row or not secrets.compare_digest(expected, code(row)):
        return False
    params = dict(
        owner=owner,
        id=row.wallet_id,
        address=row.public_key,
        device=row.device_id,
        version=row.grant_version,
        mode=row.destination,
        recipient=row.recipient,
        rid=rid,
    )
    wallet = (
        await session.execute(
            text("""select wallet_crypto_v2,secret_key from mymtlwalletbot
        where id=:id and user_id=:owner and public_key=:address and free_wallet=0 and need_delete=0 and use_pin=:pin with lock"""),
            {**params, "pin": row.use_pin},
        )
    ).one()
    secret = await asyncio.to_thread(
        _decrypt_wallet_secret,
        wallet,
        user_password=str(owner) if row.use_pin == 0 else password,
    )
    if not secret:
        return False
    params["cipher"] = wrap(row, secret)
    if len(rid) == 37 and rid.startswith("copy_"):
        from routers.wallet_link import exchange

        await session.commit()
        result = await exchange(rid[5:], owner, "copy_send", [params["cipher"]])
        return result.get("state") == "sealed"
    params["expiry"] = int(time.time()) + 300 if row.destination == "local" else None
    await session.execute(
        text("delete from wallet_wrap_requests where rid=:rid"), params
    )
    await session.execute(
        text("""update or insert into wallet_containers
       (device_id,wallet_id,grant_version,address_snapshot,destination,recipient,ciphertext,expires_at)
       values(:device,:id,:version,:address,:mode,:recipient,:cipher,:expiry) matching(device_id,wallet_id)"""),
        params,
    )
    await session.commit()
    return True


def install(router: Router):
    @router.message(
        Command("start", "pwakey"),
        F.text.regexp(r"^/(?:start|pwakey) (?:key|copy)_[A-Za-z0-9_-]{32}$"),
    )
    async def begin(message, state, session, app_context):
        owner = message.chat.id
        await clear_state(state)
        await clear_last_message_id(owner, app_context=app_context)
        payload = message.text.split()[-1]
        row = await lookup(session, owner, payload.removeprefix("key_"))
        if not row:
            await send_message(
                session,
                owner,
                "Запрос недоступен. Начните заново в PWA.",
                app_context=app_context,
            )
            return
        await state.update_data(wrap_rid=row.rid)
        await state.set_state(Wrap.verify)
        mode = (
            "Сохранить копию на устройстве"
            if row.destination == "local"
            else "Выдавать устройству зашифрованный ключ при каждой подписи"
        )
        await send_message(
            session,
            owner,
            f"{mode}\n<code>{row.public_key}</code>\nУстройство получит полный доступ к ключу. Отзыв не удалит уже полученные копии. Ключ в Telegram сохранится.\nВведите код только с экрана своего приложения app.eurmtl.me. Не используйте чужой код. Отмена /cancel",
            app_context=app_context,
        )

    @router.message(Wrap.verify, F.text)
    @router.message(Wrap.unlock, F.text)
    async def confirm(message, state, session, app_context):
        owner = message.chat.id
        data = await state.get_data()
        value = message.text
        unlocking = await state.get_state() == Wrap.unlock
        if unlocking:
            try:
                await message.delete()
            except Exception:
                await clear_state(state)
                await send_message(
                    session,
                    owner,
                    "Не удалось удалить сообщение. Перенос отменён.",
                    app_context=app_context,
                )
                return
        await clear_state(state)
        result = "Запрос отменён или истёк. Начните заново в PWA."
        if not value.startswith("/"):
            row = await lookup(session, owner, data["wrap_rid"])
            supplied = data.get("wrap_code", "") if unlocking else value.strip().lower()
            if (
                row
                and supplied.isascii()
                and secrets.compare_digest(supplied, code(row))
            ):
                if row.use_pin and not unlocking:
                    await state.update_data(wrap_rid=row.rid, wrap_code=supplied)
                    await state.set_state(Wrap.unlock)
                    result = (
                        "Введите PIN кошелька."
                        if row.use_pin == 1
                        else "Введите пароль кошелька."
                    )
                else:
                    redis = faststream_tools.REDIS_CLIENT
                    bucket = f"wrap:attempt:{owner}:{int(time.time()) // 600}"
                    if redis is not None and await redis.incr(bucket) <= 5:
                        await redis.expire(bucket, 1200)
                        try:
                            ok = await issue(session, owner, row.rid, supplied, value)
                        except Exception:
                            await session.rollback()
                            ok = False
                        result = (
                            "Ключ зашифрован. Вернитесь в PWA."
                            if ok
                            else "Не удалось открыть кошелёк. Проверьте пароль и повторите подключение."
                        )
                    else:
                        result = "Лимит попыток. Повторите через 10 минут."
        await send_message(session, owner, result, app_context=app_context)
