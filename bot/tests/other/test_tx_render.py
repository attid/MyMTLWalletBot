from pathlib import Path

import pytest
from stellar_sdk import Account, Asset, Network, Price, TransactionBuilder
from stellar_sdk.liquidity_pool_asset import LiquidityPoolAsset
from stellar_sdk.operation.allow_trust import TrustLineEntryFlag
from stellar_sdk.operation.create_claimable_balance import Claimant
from stellar_sdk.operation.set_trust_line_flags import TrustLineFlags

from other.tx_render import render_classic_ops

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "classic"


def _load(name: str) -> str:
    return (FIXTURES_DIR / name).read_text().strip()


def test_set_options_add_signer():
    lines = render_classic_ops(_load("set_options_add_signer.xdr"))
    assert lines == ["SetOptions: подписант GDZX..ECHO (weight 3)"]


def test_payment_native():
    lines = render_classic_ops(_load("payment_native.xdr"))
    assert lines == ["Payment: 10.5 XLM → GDLT..AYXI"]


def test_multi_ops_all_supported_types():
    lines = render_classic_ops(_load("multi_ops.xdr"))
    assert lines == [
        "ChangeTrust: EURMTL (limit 1000000)",
        "ManageData: doc",
        "CreateAccount: GDUM..NSOZ (2.5 XLM)",
        "AccountMerge → GCXR..CRWD",
    ]


def test_garbage_xdr_returns_empty():
    assert render_classic_ops("not-an-xdr") == []


def test_unsupported_operation_gets_unknown_fallback():
    # Inflation (removed from the protocol, still in the SDK) has no dedicated
    # renderer; it must surface as an explicit "unknown" line instead of
    # silently disappearing from the preview.
    acct = Account("GCXRRPWG7ARDC4IE5DE6UMRY4UN5GUG5THQI3FUR3HXVFALORCCXCRWD", 1)
    te = (
        TransactionBuilder(acct, Network.PUBLIC_NETWORK_PASSPHRASE, base_fee=10000)
        .append_inflation_op()
        .build()
    )
    assert render_classic_ops(te.to_xdr()) == ["Неизвестная операция: Inflation"]


SOURCE = "GCXRRPWG7ARDC4IE5DE6UMRY4UN5GUG5THQI3FUR3HXVFALORCCXCRWD"
DESTINATION = "GDLTH4KKMA4R2JGKA7XKI5DLHJBUT42D5RHVK6SS6YHZZLHVLCWJAYXI"
ISSUER = "GACKTN5DAZGWXRWB2WLM6OPBDHAMT6SJNGLJZPQMEZBUR4JUGBX2UK7V"
MTL = Asset("MTL", ISSUER)


def _builder() -> TransactionBuilder:
    builder = TransactionBuilder(
        Account(SOURCE, 1), Network.PUBLIC_NETWORK_PASSPHRASE, 100
    )
    builder.set_timeout(30)
    return builder


def test_path_payment_strict_send_renders_send_asset_and_destination():
    builder = _builder()
    builder.append_path_payment_strict_send_op(
        destination=DESTINATION,
        send_asset=MTL,
        send_amount="5",
        dest_asset=Asset.native(),
        dest_min="1",
        path=[],
    )
    lines = render_classic_ops(builder.build().to_xdr())
    assert len(lines) == 1
    assert lines[0].startswith("PathPaymentStrictSend: 5 MTL")
    assert "min 1 XLM" in lines[0]
    assert f"→ {DESTINATION[:4]}..{DESTINATION[-4:]}" in lines[0]


def test_path_payment_strict_receive_renders_send_asset_and_destination():
    builder = _builder()
    builder.append_path_payment_strict_receive_op(
        destination=DESTINATION,
        send_asset=MTL,
        send_max="7",
        dest_asset=Asset.native(),
        dest_amount="2",
        path=[],
    )
    lines = render_classic_ops(builder.build().to_xdr())
    assert len(lines) == 1
    assert lines[0].startswith("PathPaymentStrictReceive: max 7 MTL")
    assert "2 XLM" in lines[0]
    assert f"→ {DESTINATION[:4]}..{DESTINATION[-4:]}" in lines[0]


def test_create_claimable_balance_renders_asset_and_claimant_count():
    builder = _builder()
    builder.append_create_claimable_balance_op(
        asset=MTL,
        amount="3",
        claimants=[Claimant(destination=DESTINATION)],
    )
    lines = render_classic_ops(builder.build().to_xdr())
    assert lines == ["CreateClaimableBalance: 3 MTL (1 получателей)"]


POOL_ID = "6b04730fbbfc020a81b01a3f6a7d5e8d37a09c8d1a4d3b7d1f6a2c0e9b8d7a6f"


def test_liquidity_pool_withdraw_renders_pool_and_min_amounts():
    builder = _builder()
    builder.append_liquidity_pool_withdraw_op(
        liquidity_pool_id=POOL_ID,
        amount="10.5",
        min_amount_a="20000",
        min_amount_b="5000",
    )
    lines = render_classic_ops(builder.build().to_xdr())
    assert lines == [
        "LiquidityPoolWithdraw: пул 6b04..7a6f, min 20000 / 5000 (за 10.5 LP)"
    ]


def test_liquidity_pool_deposit_renders_pool_max_amounts_and_price_bounds():
    builder = _builder()
    builder.append_liquidity_pool_deposit_op(
        liquidity_pool_id=POOL_ID,
        max_amount_a="100",
        max_amount_b="250",
        min_price="0.25",
        max_price="0.5",
    )
    lines = render_classic_ops(builder.build().to_xdr())
    assert lines == [
        "LiquidityPoolDeposit: пул 6b04..7a6f, max 100 / 250 (цена 0.25–0.5)"
    ]


def test_pool_withdraw_is_not_dropped_next_to_path_payment():
    # Regression for the eurmtl.me sign_tools preview: a "withdraw from pool
    # and swap" tx used to show only the path payment line.
    builder = _builder()
    builder.append_liquidity_pool_withdraw_op(
        liquidity_pool_id=POOL_ID,
        amount="10.5",
        min_amount_a="20000",
        min_amount_b="5000",
    )
    builder.append_path_payment_strict_receive_op(
        destination=DESTINATION,
        send_asset=Asset.native(),
        send_max="44094.8824804",
        dest_asset=MTL,
        dest_amount="5000",
        path=[],
    )
    lines = render_classic_ops(builder.build().to_xdr())
    assert lines == [
        "LiquidityPoolWithdraw: пул 6b04..7a6f, min 20000 / 5000 (за 10.5 LP)",
        "PathPaymentStrictReceive: max 44094.8824804 XLM → 5000 MTL → GDLT..AYXI",
    ]


CLAIMABLE_BALANCE_ID = "00000000" + POOL_ID


def _sell_offer(offer_id: int, amount: str = "100", price="1.2") -> str:
    builder = _builder()
    builder.append_manage_sell_offer_op(
        selling=MTL,
        buying=Asset.native(),
        amount=amount,
        price=price,
        offer_id=offer_id,
    )
    return builder.build().to_xdr()


def test_manage_sell_offer_edit_renders_pair_price_and_offer_id():
    # The eurmtl.me "дивиденды" payout edits an offer: USDM/USDMPOOL 1.2.
    lines = render_classic_ops(_sell_offer(offer_id=123))
    assert lines == ["ManageSellOffer: оффер #123, продать 100 MTL за XLM по 1.2"]


def test_manage_sell_offer_create_and_delete():
    assert render_classic_ops(_sell_offer(offer_id=0)) == [
        "ManageSellOffer: новый оффер, продать 100 MTL за XLM по 1.2"
    ]
    assert render_classic_ops(_sell_offer(offer_id=123, amount="0")) == [
        "ManageSellOffer: удалить оффер #123"
    ]


def test_price_renders_as_decimal_with_seven_places():
    assert render_classic_ops(_sell_offer(offer_id=1, price=Price(1, 3))) == [
        "ManageSellOffer: оффер #1, продать 100 MTL за XLM по 0.3333333"
    ]


def test_manage_buy_offer_renders_bought_amount():
    # Buy offer: `amount` is what is bought (XLM here), paid with MTL.
    builder = _builder()
    builder.append_manage_buy_offer_op(
        selling=MTL,
        buying=Asset.native(),
        amount="100",
        price="1.2",
        offer_id=0,
    )
    assert render_classic_ops(builder.build().to_xdr()) == [
        "ManageBuyOffer: новый оффер, купить 100 XLM за MTL по 1.2"
    ]


def test_create_passive_sell_offer_renders_passive_flag():
    builder = _builder()
    builder.append_create_passive_sell_offer_op(
        selling=MTL, buying=Asset.native(), amount="100", price="1.2"
    )
    assert render_classic_ops(builder.build().to_xdr()) == [
        "CreatePassiveSellOffer: пассивный оффер, продать 100 MTL за XLM по 1.2"
    ]


def _one(append) -> list[str]:
    builder = _builder()
    append(builder)
    return render_classic_ops(builder.build().to_xdr())


def test_claim_and_clawback_claimable_balance_render_short_id():
    assert _one(
        lambda b: b.append_claim_claimable_balance_op(CLAIMABLE_BALANCE_ID)
    ) == ["ClaimClaimableBalance: баланс 6b04..7a6f"]
    assert _one(
        lambda b: b.append_clawback_claimable_balance_op(CLAIMABLE_BALANCE_ID)
    ) == ["ClawbackClaimableBalance: изъять баланс 6b04..7a6f"]


def test_clawback_renders_asset_and_source():
    assert _one(
        lambda b: b.append_clawback_op(asset=MTL, from_=ISSUER, amount="5")
    ) == ["Clawback: изъять 5 MTL у GACK..UK7V"]


def test_bump_sequence_renders_target():
    assert _one(lambda b: b.append_bump_sequence_op(bump_to=12345)) == [
        "BumpSequence: → 12345"
    ]


@pytest.mark.parametrize(
    ("flag", "expected"),
    [
        (TrustLineEntryFlag.AUTHORIZED_FLAG, "авторизован"),
        (TrustLineEntryFlag.UNAUTHORIZED_FLAG, "не авторизован"),
        (TrustLineEntryFlag.AUTHORIZED_TO_MAINTAIN_LIABILITIES_FLAG, "только офферы"),
    ],
)
def test_allow_trust_renders_authorization_state(flag, expected):
    assert _one(lambda b: b.append_allow_trust_op(ISSUER, "MTL", flag)) == [
        f"AllowTrust: MTL для GACK..UK7V → {expected}"
    ]


def test_set_trust_line_flags_renders_set_and_clear():
    assert _one(
        lambda b: b.append_set_trust_line_flags_op(
            trustor=ISSUER,
            asset=MTL,
            set_flags=TrustLineFlags.AUTHORIZED_FLAG,
            clear_flags=TrustLineFlags.TRUSTLINE_CLAWBACK_ENABLED_FLAG,
        )
    ) == [
        "SetTrustLineFlags: MTL для GACK..UK7V → включить авторизован; выключить clawback"
    ]


def test_sponsoring_begin_and_end_render():
    assert _one(
        lambda b: (
            b.append_begin_sponsoring_future_reserves_op(ISSUER),
            b.append_end_sponsoring_future_reserves_op(),
        )
    ) == [
        "BeginSponsoringFutureReserves: спонсор резервов для GACK..UK7V",
        "EndSponsoringFutureReserves: конец спонсорства",
    ]


@pytest.mark.parametrize(
    ("append", "expected"),
    [
        (
            lambda b: b.append_revoke_account_sponsorship_op(SOURCE),
            "RevokeSponsorship: аккаунт GCXR..CRWD",
        ),
        (
            lambda b: b.append_revoke_trustline_sponsorship_op(ISSUER, MTL),
            "RevokeSponsorship: trustline MTL у GACK..UK7V",
        ),
        (
            lambda b: b.append_revoke_offer_sponsorship_op(ISSUER, 7),
            "RevokeSponsorship: оффер #7 у GACK..UK7V",
        ),
        (
            lambda b: b.append_revoke_data_sponsorship_op(ISSUER, "doc"),
            "RevokeSponsorship: data doc у GACK..UK7V",
        ),
        (
            lambda b: b.append_revoke_claimable_balance_sponsorship_op(
                CLAIMABLE_BALANCE_ID
            ),
            "RevokeSponsorship: баланс 6b04..7a6f",
        ),
        (
            lambda b: b.append_revoke_liquidity_pool_sponsorship_op(POOL_ID),
            "RevokeSponsorship: пул 6b04..7a6f",
        ),
        (
            lambda b: b.append_revoke_ed25519_public_key_signer_sponsorship_op(
                ISSUER, SOURCE
            ),
            "RevokeSponsorship: подписант GCXR..CRWD у GACK..UK7V",
        ),
    ],
)
def test_revoke_sponsorship_renders_each_ledger_entry_type(append, expected):
    assert _one(append) == [expected]


def test_change_trust_to_pool_shares_renders_pool_pair():
    # LiquidityPoolAsset has neither .is_native nor .code — used to crash the
    # renderer and drop the line silently.
    pool_shares = LiquidityPoolAsset(Asset.native(), MTL, 30)
    assert _one(lambda b: b.append_change_trust_op(pool_shares, "100")) == [
        "ChangeTrust: LP-пул XLM/MTL (limit 100)"
    ]


def test_render_exception_surfaces_as_unknown_instead_of_dropping(monkeypatch):
    builder = _builder()
    builder.append_payment_op(destination=DESTINATION, asset=Asset.native(), amount="1")
    xdr = builder.build().to_xdr()

    def boom(op):
        raise ValueError("boom")

    monkeypatch.setattr("other.tx_render._render_op", boom)
    assert render_classic_ops(xdr) == ["Неизвестная операция: Payment"]
