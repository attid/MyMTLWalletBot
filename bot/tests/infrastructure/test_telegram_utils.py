"""Tests for telegram_utils.clear_state and the SEP-7 signing screen."""

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, create_autospec

import pytest
from aiogram import Bot, Dispatcher
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.types import BufferedInputFile
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from infrastructure.services.localization_service import LocalizationService
from infrastructure.utils.telegram_utils import (
    build_text_document_caption,
    clear_state,
    cmd_show_sign,
    send_message,
    send_ui_document,
)

LANGS_DIR = Path(__file__).resolve().parents[2] / "langs"
SCREEN_USER_ID = 42


def test_text_document_caption_contains_short_escaped_text() -> None:
    assert build_text_document_caption("Привет <&".encode()) == (
        "<code>Привет &lt;&amp;</code>"
    )


@pytest.mark.parametrize("payload", [b"x" * 1001, b"\xff", b""])
def test_text_document_caption_omits_long_binary_or_empty_content(
    payload: bytes,
) -> None:
    assert build_text_document_caption(payload) is None


class TestClearState:
    """Tests for clear_state function."""

    @pytest.fixture
    def mock_state(self):
        state = MagicMock()
        state.get_data = AsyncMock(
            return_value={
                "user_id": 42,
                "user_name": "Alice",
                "user_lang": "ru",
                "show_more": True,
                "last_message_id": 7,
                "mtlap": "somekey",
                "use_ton": True,
                "some_transient_key": "should_be_removed",
            }
        )
        state.set_data = AsyncMock()
        state.set_state = AsyncMock()
        return state

    @pytest.mark.asyncio
    async def test_clear_state_resets_fsm_state(self, mock_state, monkeypatch):
        """clear_state must call set_state(None) to reset FSM state."""
        # Patch out faststream_tools to avoid real Redis calls
        monkeypatch.setattr(
            "infrastructure.utils.telegram_utils.faststream_tools",
            MagicMock(
                clear_pending_tx=AsyncMock(), clear_pending_sealedbox=AsyncMock()
            ),
            raising=False,
        )
        # Patch the import inside the function
        import sys

        fake_other = MagicMock()
        fake_other.faststream_tools = MagicMock(
            clear_pending_tx=AsyncMock(), clear_pending_sealedbox=AsyncMock()
        )
        monkeypatch.setitem(sys.modules, "other", fake_other)
        monkeypatch.setitem(
            sys.modules, "other.faststream_tools", fake_other.faststream_tools
        )

        await clear_state(mock_state)

        mock_state.set_state.assert_called_once_with(None)
        fake_other.faststream_tools.clear_pending_sealedbox.assert_awaited_once_with(42)

    @pytest.mark.asyncio
    async def test_clear_state_preserves_session_fields(self, mock_state, monkeypatch):
        """clear_state keeps user_id, user_name, user_lang, show_more, etc."""
        import sys

        fake_other = MagicMock()
        fake_other.faststream_tools = MagicMock(
            clear_pending_tx=AsyncMock(), clear_pending_sealedbox=AsyncMock()
        )
        monkeypatch.setitem(sys.modules, "other", fake_other)
        monkeypatch.setitem(
            sys.modules, "other.faststream_tools", fake_other.faststream_tools
        )

        await clear_state(mock_state)

        call_kwargs = mock_state.set_data.call_args[0][0]
        assert call_kwargs["user_id"] == 42
        assert call_kwargs["user_name"] == "Alice"
        assert call_kwargs["user_lang"] == "ru"
        assert call_kwargs["show_more"] is True
        assert call_kwargs["last_message_id"] == 7
        assert call_kwargs["mtlap"] == "somekey"
        assert call_kwargs["use_ton"] is True

    @pytest.mark.asyncio
    async def test_clear_state_removes_transient_keys(self, mock_state, monkeypatch):
        """clear_state must NOT carry over transient keys like some_transient_key."""
        import sys

        fake_other = MagicMock()
        fake_other.faststream_tools = MagicMock(
            clear_pending_tx=AsyncMock(), clear_pending_sealedbox=AsyncMock()
        )
        monkeypatch.setitem(sys.modules, "other", fake_other)
        monkeypatch.setitem(
            sys.modules, "other.faststream_tools", fake_other.faststream_tools
        )

        await clear_state(mock_state)

        call_kwargs = mock_state.set_data.call_args[0][0]
        assert "some_transient_key" not in call_kwargs


@pytest.mark.asyncio
async def test_ui_sender_keeps_existing_behavior_without_badge_service() -> None:
    bot = create_autospec(Bot, instance=True, spec_set=True)
    bot.id = 1
    bot.send_message = AsyncMock(return_value=MagicMock(message_id=8))
    dispatcher = Dispatcher(storage=MemoryStorage())
    markup = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Menu", callback_data="menu")]]
    )
    app_context = MagicMock(bot=bot, dispatcher=dispatcher)
    app_context.notification_badge_service = None

    await send_message(None, 42, "screen", reply_markup=markup, app_context=app_context)

    bot.send_message.assert_awaited_once_with(
        42,
        "screen",
        reply_markup=markup,
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


@pytest.mark.asyncio
async def test_ui_sender_rejects_missing_text_before_constructing_telegram_request() -> (
    None
):
    bot = create_autospec(Bot, instance=True, spec_set=True)
    bot.id = 1
    dispatcher = Dispatcher(storage=MemoryStorage())
    app_context = MagicMock(bot=bot, dispatcher=dispatcher)
    app_context.notification_badge_service = None

    with pytest.raises(ValueError, match="UI message text must be a non-empty string"):
        await send_message(
            None,
            42,
            None,  # type: ignore[arg-type]
            app_context=app_context,
        )

    bot.edit_message_text.assert_not_called()
    bot.send_message.assert_not_called()


@pytest.mark.asyncio
async def test_document_ui_sender_tracks_new_message_and_deletes_previous() -> None:
    bot = create_autospec(Bot, instance=True, spec_set=True)
    bot.id = 1
    bot.send_document = AsyncMock(return_value=MagicMock(message_id=8))
    dispatcher = Dispatcher(storage=MemoryStorage())
    key = StorageKey(bot_id=1, chat_id=42, user_id=42)
    await dispatcher.storage.update_data(key, {"last_message_id": 7})
    markup = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Home", callback_data="Return")]]
    )
    app_context = MagicMock(bot=bot, dispatcher=dispatcher)
    app_context.notification_badge_service = None
    document = BufferedInputFile(b"result", filename="result.bin")

    await send_ui_document(
        42,
        document,
        caption="ready",
        reply_markup=markup,
        app_context=app_context,
    )

    assert (await dispatcher.storage.get_data(key))["last_message_id"] == 8
    bot.delete_message.assert_awaited_once_with(42, 7)


def _english_localization_service() -> LocalizationService:
    """Real English strings so button texts and headings are asserted verbatim."""
    service = LocalizationService(db_pool=None)
    service.lang_dict = {
        "en": json.loads((LANGS_DIR / "en.json").read_text(encoding="utf-8"))
    }
    service.set_user_language(SCREEN_USER_ID, "en")
    return service


async def _sign_screen_app_context(fsm_data: dict) -> tuple[MagicMock, FSMContext]:
    bot = create_autospec(Bot, instance=True, spec_set=True)
    bot.id = 1
    bot.send_message = AsyncMock(return_value=MagicMock(message_id=8))
    dispatcher = Dispatcher(storage=MemoryStorage())
    key = StorageKey(bot_id=1, chat_id=SCREEN_USER_ID, user_id=SCREEN_USER_ID)
    await dispatcher.storage.update_data(key, fsm_data)
    app_context = MagicMock(bot=bot, dispatcher=dispatcher)
    app_context.notification_badge_service = None
    app_context.localization_service = _english_localization_service()
    return app_context, FSMContext(storage=dispatcher.storage, key=key)


def _sent_screen(app_context: MagicMock) -> tuple[str, list[str]]:
    app_context.bot.send_message.assert_awaited_once()
    call = app_context.bot.send_message.await_args
    text = call.args[1]
    markup = call.kwargs["reply_markup"]
    return text, [button.text for row in markup.inline_keyboard for button in row]


class TestSignScreenCallbackDestination:
    """SEP-7 callback: the screen says where the signed XDR will be sent."""

    @pytest.mark.asyncio
    async def test_button_and_heading_show_callback_host_without_secrets(
        self,
    ) -> None:
        app_context, state = await _sign_screen_app_context(
            {
                "callback_url": "https://user:password@bsn.expert:8443/login/callback?token=secret"
            }
        )

        await cmd_show_sign(
            None,
            SCREEN_USER_ID,
            state,
            "signed xdr",
            use_send=True,
            app_context=app_context,
        )

        text, buttons = _sent_screen(app_context)
        assert buttons == ["Send to bsn.expert", "Decode", "🏠 Home"]
        assert text == (
            "<b>The signed transaction will be sent to bsn.expert</b>\n\nsigned xdr"
        )

    @pytest.mark.asyncio
    async def test_unusable_callback_url_keeps_literal_button_and_no_heading(
        self,
    ) -> None:
        app_context, state = await _sign_screen_app_context(
            {"callback_url": "not a url"}
        )

        await cmd_show_sign(
            None,
            SCREEN_USER_ID,
            state,
            "signed xdr",
            use_send=True,
            app_context=app_context,
        )

        text, buttons = _sent_screen(app_context)
        assert buttons == ["Send to callback", "Decode", "🏠 Home"]
        assert text == "signed xdr"

    @pytest.mark.asyncio
    async def test_screen_without_callback_keeps_blockchain_button(self) -> None:
        app_context, state = await _sign_screen_app_context({})

        await cmd_show_sign(
            None,
            SCREEN_USER_ID,
            state,
            "signed xdr",
            use_send=True,
            app_context=app_context,
        )

        text, buttons = _sent_screen(app_context)
        assert buttons == ["Send to blockchain", "Decode", "🏠 Home"]
        assert text == "signed xdr"

    @pytest.mark.asyncio
    async def test_heading_is_dropped_when_content_does_not_fit(self) -> None:
        app_context, state = await _sign_screen_app_context(
            {"callback_url": "https://bsn.expert/cb"}
        )

        await cmd_show_sign(
            None,
            SCREEN_USER_ID,
            state,
            "x" * 4001,
            use_send=True,
            app_context=app_context,
        )

        text, buttons = _sent_screen(app_context)
        assert text == "xdr does not fit in the message. you can only send"
        assert buttons == ["Send to bsn.expert", "Decode", "🏠 Home"]

    @pytest.mark.asyncio
    async def test_full_length_decode_screen_keeps_heading_and_content(self) -> None:
        # The Decode screen passes msg[:4000]; the heading must not push it
        # into the "does not fit" branch.
        app_context, state = await _sign_screen_app_context(
            {"callback_url": "https://bsn.expert/cb"}
        )

        await cmd_show_sign(
            None,
            SCREEN_USER_ID,
            state,
            "x" * 4000,
            use_send=True,
            app_context=app_context,
        )

        text, _ = _sent_screen(app_context)
        assert text.startswith(
            "<b>The signed transaction will be sent to bsn.expert</b>"
        )
        assert text.endswith("x" * 4000)
