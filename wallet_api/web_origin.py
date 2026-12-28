"""Only the configured HTTPS origin can enroll or use Testnet credentials."""

import os
import re
from urllib.parse import urlsplit


def validate(origin: str, rp_id: str | None = None) -> tuple[str, str]:
    url = urlsplit(origin)
    host = url.hostname or ""
    authority = host if url.port is None else f"{host}:{url.port}"
    if (
        origin != f"https://{authority}"
        or url.port in (0, 443)
        or len(host) > 253
        or not all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
            for part in host.split(".")
        )
        or (rp_id is not None and rp_id != host)
    ):
        raise ValueError(
            "Expected a canonical HTTPS WALLET_ORIGIN and matching WALLET_RP_ID"
        )
    return origin, host


ORIGIN, RP_ID = validate(
    os.environ.get("WALLET_ORIGIN", "https://localhost:8443"),
    os.environ.get("WALLET_RP_ID"),
)
HOST = urlsplit(ORIGIN).netloc


def operations_enabled():
    return os.getenv("WALLET_MAINNET_READONLY") == "0"


def check_network(network: str) -> str:
    if network == "mainnet":
        if (
            ORIGIN != "https://app.eurmtl.me"
            or os.getenv("WALLET_MAINNET_READONLY") not in ("0", "1")
            or os.getenv("TESTNET_SIGNER")
        ):
            raise ValueError("Mainnet requires the production origin and explicit mode")
    elif network != "testnet" or RP_ID == "app.eurmtl.me":
        raise ValueError("Invalid network or Testnet origin")
    return network


NETWORK = check_network(os.environ.get("WALLET_NETWORK", ""))
MAINNET = NETWORK == "mainnet"
