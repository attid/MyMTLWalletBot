"""Free wallet rules shared with the isolated Testnet signer."""

FREE_WALLET_LIMIT = 3


def ensure_free_wallet_slot(count: int) -> None:
    if count >= FREE_WALLET_LIMIT:
        raise ValueError("Maximum number of free wallets reached.")


def is_native_asset(asset) -> bool | None:
    try:
        return bool(asset.is_native())
    except Exception:
        return None


def free_payment_allowed(operation) -> bool:
    """Payment must have a readable, non-native asset, regardless of source."""
    return is_native_asset(getattr(operation, "asset", None)) is False
