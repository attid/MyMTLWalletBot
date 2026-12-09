"""Human-readable rendering of classic (non-Soroban) Stellar operations.

Used for sign_tools previews: eurmtl.me transactions carry a human
description, but any raw XDR can be summarized locally the same way
Soroban sub-invocations are summarized by other.soroban_render.
"""

from __future__ import annotations

from decimal import Decimal
from html import escape
from typing import Optional

from loguru import logger
from other.config_reader import config
from stellar_sdk import TransactionEnvelope
from stellar_sdk.operation.account_merge import AccountMerge
from stellar_sdk.operation.allow_trust import AllowTrust
from stellar_sdk.operation.begin_sponsoring_future_reserves import (
    BeginSponsoringFutureReserves,
)
from stellar_sdk.operation.bump_sequence import BumpSequence
from stellar_sdk.operation.change_trust import ChangeTrust
from stellar_sdk.operation.claim_claimable_balance import ClaimClaimableBalance
from stellar_sdk.operation.clawback import Clawback
from stellar_sdk.operation.clawback_claimable_balance import ClawbackClaimableBalance
from stellar_sdk.operation.create_account import CreateAccount
from stellar_sdk.operation.create_claimable_balance import CreateClaimableBalance
from stellar_sdk.operation.create_passive_sell_offer import CreatePassiveSellOffer
from stellar_sdk.operation.end_sponsoring_future_reserves import (
    EndSponsoringFutureReserves,
)
from stellar_sdk.operation.liquidity_pool_deposit import LiquidityPoolDeposit
from stellar_sdk.operation.liquidity_pool_withdraw import LiquidityPoolWithdraw
from stellar_sdk.operation.manage_buy_offer import ManageBuyOffer
from stellar_sdk.operation.manage_data import ManageData
from stellar_sdk.operation.manage_sell_offer import ManageSellOffer
from stellar_sdk.operation.payment import Payment
from stellar_sdk.operation.path_payment_strict_receive import (
    PathPaymentStrictReceive,
)
from stellar_sdk.operation.path_payment_strict_send import PathPaymentStrictSend
from stellar_sdk.operation.revoke_sponsorship import RevokeSponsorship
from stellar_sdk.operation.set_options import SetOptions
from stellar_sdk.operation.set_trust_line_flags import SetTrustLineFlags

# Trustline authorization bits (TrustLineFlags) → human names.
_TRUSTLINE_FLAG_NAMES = {
    1: "авторизован",
    2: "только офферы",
    4: "clawback",
}
_ALLOW_TRUST_NAMES = {0: "не авторизован", 1: "авторизован", 2: "только офферы"}


def _short_key(key: Optional[str]) -> str:
    if not key:
        return "?"
    if len(key) <= 12:
        return key
    return f"{key[:4]}..{key[-4:]}"


def _account_str(account) -> str:
    """MuxedAccount/str → G... string."""
    if isinstance(account, str):
        return _short_key(account)
    account_id = getattr(account, "account_id", None)
    if account_id:
        return _short_key(account_id)
    return _short_key(str(account))


def _asset_str(asset) -> str:
    # LiquidityPoolAsset / LiquidityPoolId (a pool share trustline) have no
    # is_native/code; the former still knows the pool's pair.
    if getattr(asset, "is_native", None) and asset.is_native():
        return "XLM"
    code = getattr(asset, "code", None)
    if code is not None:
        return code
    asset_a = getattr(asset, "asset_a", None)
    asset_b = getattr(asset, "asset_b", None)
    if asset_a is not None and asset_b is not None:
        return f"LP-пул {_asset_str(asset_a)}/{_asset_str(asset_b)}"
    return "LP-пул"


def _signer_key_str(signer_key) -> Optional[str]:
    """Decode SignerKey to a human string (G.../X.../T... when possible)."""
    encoded = getattr(signer_key, "encoded_signer_key", None)
    if isinstance(encoded, str) and encoded:
        return encoded
    return None


def _price_str(price) -> str:
    """Price n/d → decimal with at most 7 decimal places (asset precision)."""
    value = (Decimal(price.n) / Decimal(price.d)).quantize(Decimal("0.0000001"))
    return format(value.normalize(), "f")


def _balance_id_str(balance_id: Optional[str]) -> str:
    """Claimable balance id: 72 hex chars with a constant 8-zero prefix."""
    if not balance_id:
        return "?"
    if balance_id.startswith("00000000"):
        balance_id = balance_id[8:]
    return _short_key(balance_id)


def _trustline_flags_str(flags: int) -> str:
    names = [name for bit, name in _TRUSTLINE_FLAG_NAMES.items() if flags & bit]
    return ", ".join(names) if names else "нет"


def _offer_line(
    kind: str,
    verb: str,
    amount_asset,
    counter_asset,
    amount: str,
    price,
    offer_id: Optional[int],
) -> str:
    """ManageSellOffer / ManageBuyOffer / CreatePassiveSellOffer.

    The line reads "{verb} {amount} {amount_asset} за {counter_asset}"; for
    buy offers the amount is what is bought, so pass (buying, selling).
    offer_id 0 = create a new offer, amount 0 = delete the existing offer.
    """
    if offer_id is not None and Decimal(amount) == 0:
        return f"{kind}: удалить оффер #{offer_id}"
    pair = (
        f"{verb} {amount} {_asset_str(amount_asset)} за {_asset_str(counter_asset)}"
        f" по {_price_str(price)}"
    )
    if offer_id is None:
        return f"{kind}: пассивный оффер, {pair}"
    if offer_id == 0:
        return f"{kind}: новый оффер, {pair}"
    return f"{kind}: оффер #{offer_id}, {pair}"


def _render_op(op) -> str:
    """Render one classic operation to a single human-readable line.

    All externally-controlled strings (names, domains) are HTML-escaped:
    rendered lines are inserted into parse_mode="HTML" Telegram messages.
    Unknown operation types are named explicitly, never dropped.
    """
    if isinstance(op, Payment):
        asset = _asset_str(op.asset)
        return f"Payment: {op.amount} {asset} → {_account_str(op.destination)}"
    if isinstance(op, CreateAccount):
        return (
            f"CreateAccount: {_account_str(op.destination)} ({op.starting_balance} XLM)"
        )
    if isinstance(op, SetOptions):
        signer = getattr(op, "signer", None)
        if signer is not None:
            key = _signer_key_str(signer.signer_key)
            weight = getattr(signer, "weight", "?")
            return f"SetOptions: подписант {_short_key(key)} (weight {weight})"
        if op.master_weight is not None:
            return f"SetOptions: master weight {op.master_weight}"
        if op.home_domain is not None:
            return f"SetOptions: home domain {escape(op.home_domain)}"
        if op.inflation_dest is not None:
            return f"SetOptions: inflation dest {_account_str(op.inflation_dest)}"
        if op.set_flags is not None or op.clear_flags is not None:
            return "SetOptions: flags"
        return "SetOptions"
    if isinstance(op, ChangeTrust):
        if op.limit == "0":
            return f"ChangeTrust: удалить trustline {_asset_str(op.asset)}"
        return f"ChangeTrust: {_asset_str(op.asset)} (limit {op.limit})"
    if isinstance(op, ManageData):
        suffix = "" if op.data_value is not None else " (удаление)"
        return f"ManageData: {escape(op.data_name)}{suffix}"
    if isinstance(op, PathPaymentStrictSend):
        return (
            f"PathPaymentStrictSend: {op.send_amount} {_asset_str(op.send_asset)}"
            f" → min {op.dest_min} {_asset_str(op.dest_asset)}"
            f" → {_account_str(op.destination)}"
        )
    if isinstance(op, PathPaymentStrictReceive):
        return (
            f"PathPaymentStrictReceive: max {op.send_max}"
            f" {_asset_str(op.send_asset)}"
            f" → {op.dest_amount} {_asset_str(op.dest_asset)}"
            f" → {_account_str(op.destination)}"
        )
    if isinstance(op, CreateClaimableBalance):
        claimants = op.claimants or []
        return (
            f"CreateClaimableBalance: {op.amount} {_asset_str(op.asset)}"
            f" ({len(claimants)} получателей)"
        )
    if isinstance(op, AccountMerge):
        return f"AccountMerge → {_account_str(op.destination)}"
    # Pool ops carry only the pool id hash (no asset codes): show the short id
    # and the amounts; min/max A and B are the pool's two reserve assets.
    if isinstance(op, LiquidityPoolWithdraw):
        return (
            f"LiquidityPoolWithdraw: пул {_short_key(op.liquidity_pool_id)},"
            f" min {op.min_amount_a} / {op.min_amount_b} (за {op.amount} LP)"
        )
    if isinstance(op, LiquidityPoolDeposit):
        return (
            f"LiquidityPoolDeposit: пул {_short_key(op.liquidity_pool_id)},"
            f" max {op.max_amount_a} / {op.max_amount_b}"
            f" (цена {_price_str(op.min_price)}–{_price_str(op.max_price)})"
        )
    # Offers: the DEX workhorse (create / edit / delete).
    if isinstance(op, ManageSellOffer):
        return _offer_line(
            "ManageSellOffer",
            "продать",
            op.selling,
            op.buying,
            op.amount,
            op.price,
            op.offer_id,
        )
    if isinstance(op, ManageBuyOffer):
        return _offer_line(
            "ManageBuyOffer",
            "купить",
            op.buying,
            op.selling,
            op.amount,
            op.price,
            op.offer_id,
        )
    if isinstance(op, CreatePassiveSellOffer):
        return _offer_line(
            "CreatePassiveSellOffer",
            "продать",
            op.selling,
            op.buying,
            op.amount,
            op.price,
            None,
        )
    if isinstance(op, ClaimClaimableBalance):
        return f"ClaimClaimableBalance: баланс {_balance_id_str(op.balance_id)}"
    if isinstance(op, ClawbackClaimableBalance):
        return (
            f"ClawbackClaimableBalance: изъять баланс {_balance_id_str(op.balance_id)}"
        )
    if isinstance(op, Clawback):
        return f"Clawback: изъять {op.amount} {_asset_str(op.asset)} у {_account_str(op.from_)}"
    if isinstance(op, SetTrustLineFlags):
        parts = []
        if op.set_flags:
            parts.append(f"включить {_trustline_flags_str(op.set_flags)}")
        if op.clear_flags:
            parts.append(f"выключить {_trustline_flags_str(op.clear_flags)}")
        change = "; ".join(parts) if parts else "без изменений"
        return (
            f"SetTrustLineFlags: {_asset_str(op.asset)} для {_account_str(op.trustor)}"
            f" → {change}"
        )
    if isinstance(op, AllowTrust):
        state = _ALLOW_TRUST_NAMES.get(op.authorize, str(op.authorize))
        return f"AllowTrust: {escape(op.asset_code)} для {_account_str(op.trustor)} → {state}"
    if isinstance(op, BeginSponsoringFutureReserves):
        return (
            "BeginSponsoringFutureReserves: спонсор резервов для"
            f" {_account_str(op.sponsored_id)}"
        )
    if isinstance(op, EndSponsoringFutureReserves):
        return "EndSponsoringFutureReserves: конец спонсорства"
    if isinstance(op, BumpSequence):
        return f"BumpSequence: → {op.bump_to}"
    if isinstance(op, RevokeSponsorship):
        # Dispatch on the populated ledger-entry object (exactly one is set).
        if op.account_id:
            return f"RevokeSponsorship: аккаунт {_short_key(op.account_id)}"
        if op.trustline is not None:
            return (
                f"RevokeSponsorship: trustline {_asset_str(op.trustline.asset)}"
                f" у {_short_key(op.trustline.account_id)}"
            )
        if op.offer is not None:
            return (
                f"RevokeSponsorship: оффер #{op.offer.offer_id}"
                f" у {_short_key(op.offer.seller_id)}"
            )
        if op.data is not None:
            return (
                f"RevokeSponsorship: data {escape(op.data.data_name)}"
                f" у {_short_key(op.data.account_id)}"
            )
        if op.claimable_balance_id:
            return (
                f"RevokeSponsorship: баланс {_balance_id_str(op.claimable_balance_id)}"
            )
        if op.signer is not None:
            key = _signer_key_str(op.signer.signer_key) or "?"
            return (
                f"RevokeSponsorship: подписант {_short_key(key)}"
                f" у {_short_key(op.signer.account_id)}"
            )
        if op.liquidity_pool_id:
            return f"RevokeSponsorship: пул {_short_key(op.liquidity_pool_id)}"
        return "RevokeSponsorship"
    # Never drop an operation silently: a signer must see that the tx
    # contains something the preview cannot describe.
    return f"Неизвестная операция: {escape(type(op).__name__)}"


def render_classic_ops(xdr: str) -> list[str]:
    """Render a human-readable summary of classic Stellar operations.

    Returns an empty list only when the XDR cannot be parsed. Operation
    types without a dedicated renderer (or ones that fail to render) are
    emitted as "Неизвестная операция: <тип>" instead of being dropped.
    """
    try:
        envelope = TransactionEnvelope.from_xdr(
            xdr, network_passphrase=config.network_passphrase
        )
    except Exception as exc:
        logger.debug(f"render_classic_ops: parse failed: {exc}")
        return []

    lines: list[str] = []
    for op in envelope.transaction.operations:
        try:
            line = _render_op(op)
        except Exception as exc:
            # One exotic operation must not break the whole preview — nor
            # vanish from it.
            logger.debug(f"render_classic_ops: op render failed: {exc}")
            line = f"Неизвестная операция: {escape(type(op).__name__)}"
        lines.append(line)
    return lines
