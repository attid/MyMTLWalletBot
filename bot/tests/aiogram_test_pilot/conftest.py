"""Pilot wiring for the experimental ``aiogram.test`` toolkit.

The toolkit's pytest plugin is autoloaded through its ``pytest11`` entry point, so
this conftest only has to declare the fake world and put our real routers behind
the in-memory Telegram session. Everything else (filters, middlewares, FSM) runs
as in production, which is the whole point of the pilot.

A dispatcher is built per test because our routers are module-level singletons;
``aiogram.test.detach_router`` is the toolkit's own answer to "Router is already
attached", so the next test can include the same objects again.

Scope: this directory is a pilot. `tests/routers/` keeps the rule-5 setup with
``mock_telegram`` untouched.
"""

from typing import AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.dispatcher.middlewares.base import BaseMiddleware
from aiogram.enums import ParseMode
from aiogram.test import Blueprint, detach_router

from routers import common_end, common_setting, common_start

from . import pilot_router

PILOT_ROUTERS = (
    pilot_router.router,
    common_start.router,
    common_setting.router,
    common_end.router,
)


def _fake_session() -> MagicMock:
    session = MagicMock()
    session.execute = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()

    result = MagicMock()
    result.scalars.return_value.all.return_value = []
    result.scalar_one_or_none.return_value = None
    result.scalar.return_value = None
    result.all.return_value = []

    session.execute.return_value = result
    return session


class PilotBinding:
    """Per-test state handed to the middleware and to ``app_context``."""

    def __init__(self) -> None:
        self.session = _fake_session()
        self.app_context = None


class PilotMiddleware(BaseMiddleware):
    """Inject the DB session and ``app_context`` that handlers expect via DI.

    Mirrors ``RouterTestMiddleware`` from ``tests/conftest.py``: only the
    DB/app boundary is mocked, Telegram goes through the fake world.
    """

    def __init__(self, binding: PilotBinding) -> None:
        self.binding = binding

    async def __call__(self, handler, event, data):
        data["session"] = self.binding.session
        if self.binding.app_context is not None:
            data["app_context"] = self.binding.app_context
            data["l10n"] = self.binding.app_context.localization_service
        return await handler(event, data)


@pytest.fixture
def bot_blueprint() -> Blueprint:
    """Default world plus the bot defaults production actually runs with."""
    blueprint = Blueprint(default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    user = blueprint.add_user("Test", username="test_user", language_code="en")
    blueprint.add_private_chat(user)
    return blueprint


@pytest.fixture
def pilot_binding() -> PilotBinding:
    return PilotBinding()


@pytest.fixture
def bot_dispatcher(pilot_binding: PilotBinding) -> AsyncIterator[Dispatcher]:
    """Real routers, real dispatcher, fake Telegram transport."""
    dispatcher = Dispatcher()
    middleware = PilotMiddleware(pilot_binding)
    dispatcher.message.middleware(middleware)
    dispatcher.callback_query.middleware(middleware)
    for router in PILOT_ROUTERS:
        dispatcher.include_router(router)

    yield dispatcher

    for router in PILOT_ROUTERS:
        detach_router(router)


@pytest.fixture
def pilot_app(bot_env, bot_dispatcher, pilot_binding, mock_app_context):
    """Bind the shared mock ``app_context`` to this test's world and dispatcher.

    ``send_message`` resolves the bot from ``app_context.bot`` and reads
    ``last_message_id`` from ``app_context.dispatcher.storage``, so both have to
    point at the fake world's objects.
    """
    pilot_binding.app_context = mock_app_context
    mock_app_context.bot = bot_env.bot
    mock_app_context.dispatcher = bot_dispatcher
    return mock_app_context
