import pytest

from other.lang_tools import DEFAULT_LANGUAGE, pick_default_language

# File stems in bot/langs/.
SHIPPED_LANGUAGES = {"am", "en", "hy", "me", "ru", "ua"}


@pytest.mark.parametrize(
    "language_code, expected",
    [
        ("ru", "ru"),
        ("RU", "ru"),
        ("uk", "ua"),  # Telegram's code for Ukrainian; the bot ships ua.json
        ("en-US", "en"),
        ("pt-BR", "en"),  # language subtag only; unsupported → English
        ("nb", "en"),  # Norwegian is not shipped
        ("", "en"),
        (None, "en"),
    ],
)
def test_pick_default_language(language_code, expected):
    assert pick_default_language(language_code, SHIPPED_LANGUAGES) == expected


def test_pick_default_language_accepts_translation_dict_keys():
    assert pick_default_language("ru", {"ru": {}, "en": {}}) == "ru"


def test_pick_default_language_falls_back_to_english_without_translations():
    assert pick_default_language("ru", {}) == DEFAULT_LANGUAGE
