"""Shared XDR checks. No bot configuration, network access or signing keys."""

from decimal import Decimal
from typing import Optional

from stellar_sdk import MuxedAccount, StrKey, TransactionEnvelope
from stellar_sdk.operation import ManageSellOffer
from stellar_sdk.xdr import (
    EnvelopeType,
    TransactionEnvelope as XdrTransactionEnvelope,
)

XLM_SOROBAN_CONTRACT = "CAS3J7GYLGXMF6TDJBBYYSE3HQ6BBSMLNUQ34T6TZMYMW2EVH34XOWMA"


def _decode_sc_symbol(symbol) -> str:
    raw = getattr(symbol, "sc_symbol", None)
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return str(symbol)


def _decode_contract_address(address) -> str:
    try:
        return StrKey.encode_contract(address.contract_id.contract_id.hash)
    except Exception:
        return address.contract_id.contract_id.hash.hex()


def is_invoke_host_safe_for_free(operation, forbidden_contract_id: str) -> bool:
    """Return True if an InvokeHostFunction op is safe for a free wallet.

    Rules:
      - must have at least one auth entry with a non-empty sub_invocations list
      - every contract touched in the auth tree (root + all sub_invocations)
        must differ from ``forbidden_contract_id`` (the XLM Soroban wrapper)
      - every sub_invocation in the tree must be a ``transfer`` call
        (whitelist: transfer_from/approve/mint/burn/unknown → unsafe)
      - the root invocation's function name is not constrained (dapps call
        ``swap``/``deposit``/``capture`` etc. on their own contracts)
      - the root ``host_function.invoke_contract.contract_address`` must also
        differ from ``forbidden_contract_id``
    """
    hf = getattr(operation, "host_function", None)
    ic = getattr(hf, "invoke_contract", None) if hf is not None else None
    if ic is not None:
        root_contract = _decode_contract_address(ic.contract_address)
        if root_contract == forbidden_contract_id:
            return False

    auth_entries = getattr(operation, "auth", None) or []
    if not auth_entries:
        return False

    found_sub_invocation = False

    for auth_entry in auth_entries:
        root = getattr(auth_entry, "root_invocation", None)
        if root is None:
            return False

        root_fn = getattr(root.function, "contract_fn", None)
        if root_fn is not None:
            root_contract_id = _decode_contract_address(root_fn.contract_address)
            if root_contract_id == forbidden_contract_id:
                return False

        subs = getattr(root, "sub_invocations", None) or []
        if subs:
            found_sub_invocation = True

        if not _check_sub_invocations_recursive(subs, forbidden_contract_id):
            return False

    return found_sub_invocation


def _check_sub_invocations_recursive(
    sub_invocations, forbidden_contract_id: str
) -> bool:
    for sub in sub_invocations:
        contract_fn = getattr(sub.function, "contract_fn", None)
        if contract_fn is None:
            return False
        function_name = _decode_sc_symbol(contract_fn.function_name)
        if function_name != "transfer":
            return False
        contract_id = _decode_contract_address(contract_fn.contract_address)
        if contract_id == forbidden_contract_id:
            return False
        nested = getattr(sub, "sub_invocations", None) or []
        if nested and not _check_sub_invocations_recursive(
            nested, forbidden_contract_id
        ):
            return False
    return True


def is_native_asset(asset) -> bool | None:
    try:
        return bool(asset.is_native())
    except Exception:
        return None


class FreeWalletPolicyError(ValueError):
    """XDR rejected by the free-wallet native-XLM spending policy.

    Kept separate from other validation errors so the router can show a clear
    user-facing explanation instead of the generic ``bad_xdr`` message.
    """

    def __init__(self, operation_type: str, detail: str):
        self.operation_type = operation_type
        self.detail = detail
        super().__init__(f"{operation_type}: {detail}")


_FREE_WALLET_ALLOWED_OPERATIONS = {
    "ManageData",
    "Payment",
    "ChangeTrust",
    "Clawback",
    "SetTrustLineFlags",
    "PathPaymentStrictSend",
    "PathPaymentStrictReceive",
    "CreateClaimableBalance",
}

# Operations whose spent asset must be checked against the effective source.
_FREE_WALLET_SPEND_ASSET_OPERATIONS = {
    "PathPaymentStrictSend",
    "PathPaymentStrictReceive",
    "CreateClaimableBalance",
}


def _account_public_key(account) -> Optional[str]:
    """Return the G... address for a str/MuxedAccount source, or None.

    Muxed sources (M...) are compared by their underlying G account so that a
    free wallet remains the same account regardless of muxing.
    """
    if account is None:
        return None
    if isinstance(account, str):
        try:
            return MuxedAccount.from_account(account).account_id
        except Exception:
            return None
    account_id = getattr(account, "account_id", None)
    if isinstance(account_id, str) and account_id:
        return account_id
    return None


def _effective_operation_source(operation, transaction) -> Optional[str]:
    """Return operation.source when set, otherwise transaction.source.

    A signature is not a source: this only resolves the account whose assets
    the operation actually spends.
    """
    if operation.source is not None:
        return _account_public_key(operation.source)
    return _account_public_key(transaction.source)


def _validate_free_wallet_operation(
    operation, transaction, free_wallet_public_key: Optional[str]
) -> None:
    """Fail closed when a free wallet would spend its own native XLM."""
    operation_type = type(operation).__name__

    if operation_type == "InvokeHostFunction":
        if not is_invoke_host_safe_for_free(operation, XLM_SOROBAN_CONTRACT):
            raise FreeWalletPolicyError(
                operation_type, "unsafe Soroban invocation for a free wallet"
            )
        return

    if operation_type not in _FREE_WALLET_ALLOWED_OPERATIONS:
        raise FreeWalletPolicyError(
            operation_type, "operation is not allowed for a free wallet"
        )

    # Existing guard: a free wallet never sends native XLM with Payment, even
    # when the payment names another operation source.
    if operation_type == "Payment":
        if is_native_asset(getattr(operation, "asset", None)) is not False:
            raise FreeWalletPolicyError(
                operation_type, "payment of native XLM is not allowed"
            )
        return

    if operation_type not in _FREE_WALLET_SPEND_ASSET_OPERATIONS:
        return

    if operation_type == "CreateClaimableBalance":
        spent_asset = getattr(operation, "asset", None)
    else:
        # PathPaymentStrictSend/Receive spend send_asset, not dest_asset/path.
        spent_asset = getattr(operation, "send_asset", None)

    is_native = is_native_asset(spent_asset)
    if is_native is None:
        raise FreeWalletPolicyError(operation_type, "cannot determine the spent asset")
    if not is_native:
        return

    free_wallet_key = _account_public_key(free_wallet_public_key)
    if free_wallet_key is None:
        raise FreeWalletPolicyError(
            operation_type, "cannot determine the free wallet address"
        )

    effective_source = _effective_operation_source(operation, transaction)
    if effective_source is None:
        raise FreeWalletPolicyError(
            operation_type, "cannot determine the effective operation source"
        )

    if effective_source == free_wallet_key:
        raise FreeWalletPolicyError(
            operation_type, "free wallet would spend its own native XLM"
        )


def _is_fee_bump_xdr(xdr: str) -> bool:
    """Detect a fee-bump envelope before the classic-envelope parser rejects it."""
    try:
        envelope = XdrTransactionEnvelope.from_xdr(xdr)
    except Exception:
        return False
    return envelope.type.value == EnvelopeType.ENVELOPE_TYPE_TX_FEE_BUMP.value


def check_xdr(
    xdr: str,
    network_passphrase: str,
    *,
    for_free_account: bool,
    free_wallet_public_key: Optional[str] = None,
    sign_as_source: bool = False,
    allow_manage_sell_offer: bool = False,
) -> TransactionEnvelope:
    if _is_fee_bump_xdr(xdr):
        if for_free_account:
            raise FreeWalletPolicyError(
                "FeeBumpTransaction", "fee-bump is not allowed for a free wallet"
            )
        raise ValueError("fee-bump transactions are not supported")

    envelope = TransactionEnvelope.from_xdr(xdr, network_passphrase=network_passphrase)
    if for_free_account:
        if sign_as_source:
            free_wallet_public_key = envelope.transaction.source.account_id
        for operation in envelope.transaction.operations:
            if allow_manage_sell_offer and isinstance(operation, ManageSellOffer):
                if (
                    Decimal(operation.amount) != 0
                    and is_native_asset(operation.selling) is not False
                ):
                    raise FreeWalletPolicyError(
                        "ManageSellOffer", "selling native XLM is not allowed"
                    )
                continue
            _validate_free_wallet_operation(
                operation, envelope.transaction, free_wallet_public_key
            )
    return envelope


def canonical_free_operation(
    raw: str, sources: tuple[str, ...] | None, network: str
) -> TransactionEnvelope:
    """Require an exact single-operation envelope for delegated free signing."""
    import time
    import unicodedata
    from stellar_sdk import Account, Asset, TextMemo, TransactionBuilder
    from stellar_sdk.operation import (
        Payment,
        ChangeTrust,
        PathPaymentStrictSend,
        PathPaymentStrictReceive,
    )

    envelope = check_xdr(
        raw,
        network,
        for_free_account=True,
        sign_as_source=True,
        allow_manage_sell_offer=True,
    )
    tx = envelope.transaction
    source = tx.source.account_id
    (op,) = tx.operations
    if not tx.preconditions or not tx.preconditions.time_bounds:
        raise ValueError
    end = tx.preconditions.time_bounds.max_time
    if (
        sources is not None and source not in sources
    ) or not time.time() < end <= time.time() + 300:
        raise ValueError
    builder = TransactionBuilder(Account(source, tx.sequence - 1), network, 100)
    builder.add_time_bounds(0, end)
    if isinstance(op, Payment):
        if (
            op.asset.issuer == source
            or Decimal(op.amount) <= 0
            or op.destination.account_id == source
        ):
            raise ValueError
        builder.append_payment_op(op.destination.account_id, op.asset, op.amount)
    elif isinstance(op, (PathPaymentStrictSend, PathPaymentStrictReceive)):
        if op.destination.account_id != source or op.send_asset == op.dest_asset:
            raise ValueError
        if isinstance(op, PathPaymentStrictSend):
            if min(Decimal(op.send_amount), Decimal(op.dest_min)) <= 0:
                raise ValueError
            builder.append_path_payment_strict_send_op(
                source,
                op.send_asset,
                op.send_amount,
                op.dest_asset,
                op.dest_min,
                op.path,
            )
        else:
            if min(Decimal(op.send_max), Decimal(op.dest_amount)) <= 0:
                raise ValueError
            builder.append_path_payment_strict_receive_op(
                source,
                op.send_asset,
                op.send_max,
                op.dest_asset,
                op.dest_amount,
                op.path,
            )
    elif isinstance(op, ManageSellOffer):
        builder.append_manage_sell_offer_op(
            op.selling, op.buying, op.amount, op.price, op.offer_id
        )
    elif isinstance(op, ChangeTrust):
        if not isinstance(op.asset, Asset) or op.asset.issuer == source:
            raise ValueError
        builder.append_change_trust_op(op.asset, op.limit)
    else:
        raise TypeError
    if isinstance(tx.memo, TextMemo):
        text = tx.memo.memo_text.decode()
        if not text or any(
            unicodedata.category(c).startswith("C") or c in "\u2028\u2029" for c in text
        ):
            raise ValueError
        builder.add_text_memo(text)
    if builder.build().to_xdr() != raw:
        raise ValueError
    return envelope
