"""Pilot scenarios for the experimental ``aiogram.test`` toolkit.

Cheap checks over real handlers:

1. ``/about`` renders through ``common_start`` — routing diagnostics instead of
   calling the handler by hand.
2. A second ``/about`` edits the tracked message instead of sending a new one —
   the ``last_message_id`` contract behind rules 9/10.
3. Pressing a real button routes to its handler and renders the next screen in
   place: ``click`` resolves the button from the message the bot actually sent.
4. Unknown text falls through to ``common_end`` and is deleted — router order.
"""

from aiogram.methods import (
    AnswerCallbackQuery,
    DeleteMessage,
    EditMessageText,
    SendMessage,
)

from .pilot_router import NEXT_CALLBACK


async def test_about_screen_is_handled_by_common_start(
    bot_env, bot_user, bot_chat, pilot_app
):
    await bot_user.send("/about")

    bot_env.assert_handled_by("cmd_about")
    assert bot_env.calls.count(SendMessage) == 1

    sent = bot_env.calls.last(SendMessage)
    assert sent.parse_mode == "HTML"
    assert "Sorry not ready" in sent.text

    bot_message = bot_chat.messages[-1]
    assert bot_message.from_user.is_bot
    assert bot_message.text == sent.text

    buttons = [
        button for row in bot_message.reply_markup.inline_keyboard for button in row
    ]
    assert [button.callback_data for button in buttons] == ["Return"]


async def test_second_about_edits_the_tracked_message(
    bot_env, bot_user, bot_chat, pilot_app
):
    user, chat = bot_env.blueprint.users[0], bot_env.blueprint.chats[0]
    state = bot_env.state(user, chat)

    await bot_user.send("/about")
    first_message_id = bot_chat.messages[-1].message_id
    assert (await state.get_data())["last_message_id"] == first_message_id

    await bot_user.send("/about")

    assert bot_env.calls.count(SendMessage) == 1
    assert bot_env.calls.count(EditMessageText) == 1
    assert bot_env.calls.last(EditMessageText).message_id == first_message_id
    assert (await state.get_data())["last_message_id"] == first_message_id

    bot_messages = [
        message for message in bot_chat.messages if message.from_user.is_bot
    ]
    assert len(bot_messages) == 1


async def test_button_click_renders_next_screen_in_place(
    bot_env, bot_user, bot_chat, pilot_app
):
    await bot_user.send("/pilot")
    first_screen_id = bot_chat.messages[-1].message_id
    assert bot_chat.messages[-1].text == "pilot: first screen"

    await bot_user.click(NEXT_CALLBACK)

    bot_env.assert_handled_by("cb_pilot_next")
    assert bot_env.last_route.exception is None
    assert bot_env.calls.count(AnswerCallbackQuery) == 1
    assert bot_env.calls.count(SendMessage) == 1
    assert bot_env.calls.count(EditMessageText) == 1
    assert bot_env.calls.last(EditMessageText).message_id == first_screen_id

    assert bot_chat.messages[-1].text == "pilot: second screen"
    assert bot_chat.messages[-1].message_id == first_screen_id


async def test_unknown_text_is_deleted_by_common_end(
    bot_env, bot_user, bot_chat, pilot_app
):
    await bot_user.send("привет")

    bot_env.assert_handled_by("cmd_last_route")
    assert bot_env.calls.count(DeleteMessage) == 1
    assert bot_chat.messages == []
