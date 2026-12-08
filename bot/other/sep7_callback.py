"""SEP-7 ``callback`` URL helpers.

Shared by the sign router (error messages) and the signing screen renderer
(button label, destination line). Stdlib-only on purpose: ``other/`` must not
import routers or infrastructure.
"""

from __future__ import annotations

from urllib.parse import urlsplit

# Telegram caps inline button text at 64 chars. The longest localized
# "Send to {}" prefix is 14 chars; 40 also keeps the destination line within
# the 4096-char message limit when it is prepended to a 4000-char screen.
MAX_BUTTON_HOST_LEN = 40


def callback_host(callback_url: str | None) -> str | None:
    """Hostname of a SEP-7 callback URL, ``None`` when scheme/host is missing."""
    try:
        parsed = urlsplit(callback_url)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not parsed.scheme or not parsed.hostname:
        return None
    return parsed.hostname


def callback_button_name(host: str | None) -> str:
    """Button label for a callback: the site hostname, or ``callback`` if unusable."""
    if not host or len(host) > MAX_BUTTON_HOST_LEN:
        return "callback"
    return host


def safe_callback_destination(callback_url: str) -> str:
    """Return a user-safe callback URL without credentials or secret parameters."""
    try:
        parsed = urlsplit(callback_url)
        if not parsed.scheme or not parsed.hostname:
            raise ValueError("callback URL must include scheme and host")
        hostname = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
        netloc = hostname
        if parsed.port is not None:
            netloc = f"{netloc}:{parsed.port}"
        return f"{parsed.scheme}://{netloc}{parsed.path}"
    except (TypeError, ValueError):
        return "invalid callback URL"
