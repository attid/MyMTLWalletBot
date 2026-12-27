"""Free wallet rules shared with the isolated Testnet signer."""

FREE_WALLET_LIMIT = 3


def ensure_free_wallet_slot(count: int) -> None:
    if count >= FREE_WALLET_LIMIT:
        raise ValueError("Maximum number of free wallets reached.")
