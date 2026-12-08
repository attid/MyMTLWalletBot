"""Tests for other.sep7_callback (SEP-7 callback URL helpers)."""

import pytest

from other.sep7_callback import (
    MAX_BUTTON_HOST_LEN,
    callback_button_name,
    callback_host,
    safe_callback_destination,
)


@pytest.mark.parametrize(
    ("url", "host"),
    [
        ("https://euromtl.me/login/callback", "euromtl.me"),
        (
            "https://user:password@bsn.expert:8443/login/callback?token=secret#frag",
            "bsn.expert",
        ),
        ("HTTPS://Yandex.RU/cb", "yandex.ru"),
        ("https://[2001:db8::1]:8443/cb", "2001:db8::1"),
    ],
)
def test_callback_host_returns_bare_hostname(url, host) -> None:
    assert callback_host(url) == host


@pytest.mark.parametrize(
    "url", [None, "", "bsn.expert/cb", "/callback", "https://[::1/cb"]
)
def test_callback_host_is_none_for_unusable_url(url) -> None:
    assert callback_host(url) is None


def test_callback_button_name_uses_host_or_falls_back_to_literal() -> None:
    assert callback_button_name("euromtl.me") == "euromtl.me"
    assert callback_button_name("a" * MAX_BUTTON_HOST_LEN) == "a" * MAX_BUTTON_HOST_LEN
    # Too long for a 64-char inline button with the "Send to {}" prefix.
    assert callback_button_name("a" * (MAX_BUTTON_HOST_LEN + 1)) == "callback"
    assert callback_button_name("") == "callback"
    assert callback_button_name(None) == "callback"


def test_safe_callback_destination_strips_credentials_query_and_fragment() -> None:
    assert (
        safe_callback_destination(
            "https://user:password@bsn.expert:8443/login/callback?token=secret#fragment"
        )
        == "https://bsn.expert:8443/login/callback"
    )


@pytest.mark.parametrize("url", ["not a url", "", "/callback"])
def test_safe_callback_destination_rejects_url_without_scheme_or_host(url) -> None:
    assert safe_callback_destination(url) == "invalid callback URL"
