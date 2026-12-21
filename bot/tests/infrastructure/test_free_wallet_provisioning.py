import inspect
from unittest.mock import AsyncMock, MagicMock

import pytest
from loguru import logger

from infrastructure.services.free_wallet_provisioning import (
    FREE_WALLET_ASSETS,
    MasterWallet,
    WalletProvisioningError,
    ensure_provisioned,
    load_master_wallet,
    missing_free_wallet_assets,
    subscribe_to_notifier,
)

MASTER_PUBLIC_KEY = "GAXLST7ZHHXGQGIIRJYICL4PRDFB4Q7KVL65HX6BN6DELPYOJEHZSPSG"
USER_PUBLIC_KEY = "GDLTH4KKMA4R2JGKA7XKI5DLHJBUT42D5RHVK6SS6YHZZLHVLCWJAYXI"
# Placeholder value: the fake stellar service signs nothing real, so this is not
# a key. Keep it low-entropy, otherwise the generic-api-key secret scan flags it.
MASTER_SECRET = "dummy"


class FakeStellarService:
    """Minimal Horizon double for provisioning tests."""

    def __init__(
        self,
        *,
        exists_checks: tuple[bool, ...] = (False,),
        fail_create_attempts: int = 0,
        create_error: str | None = None,
    ) -> None:
        self._checks = list(exists_checks)
        self._last_exists = False
        self.fail_create_attempts = fail_create_attempts
        self.create_error = create_error
        self.exists_checks: list[str] = []
        self.create_attempts = 0
        self.sources: list[str] = []
        self.submitted: list[str] = []
        self.trustlines: list[str] = []
        # One entry per trustline transaction build: the asset codes it carries.
        self.trustline_builds: list[list[str]] = []

    async def check_account_exists(self, public_key: str) -> bool:
        self.exists_checks.append(public_key)
        if self._checks:
            self._last_exists = self._checks.pop(0)
        return self._last_exists

    async def build_payment_transaction(self, **kwargs) -> str:
        self.create_attempts += 1
        self.sources.append(kwargs["source_account_id"])
        return "xdr-create"

    async def sign_transaction(self, xdr: str, secret: str) -> str:
        return f"signed:{xdr}"

    async def submit_transaction(self, xdr: str) -> dict:
        if xdr == "signed:xdr-create":
            if self.create_error is not None:
                raise RuntimeError(self.create_error)
            if self.create_attempts <= self.fail_create_attempts:
                raise RuntimeError("tx_bad_seq")
        self.submitted.append(xdr)
        return {"successful": True, "hash": "abc"}

    async def build_change_trust_transactions(self, source_account_id, assets) -> str:
        codes = [asset.code for asset in assets]
        self.trustline_builds.append(codes)
        self.trustlines.extend(codes)
        return "xdr-trust-" + ",".join(codes)


@pytest.fixture
def stellar_service() -> FakeStellarService:
    return FakeStellarService()


@pytest.fixture
def master_wallet_row() -> MagicMock:
    """Master wallet ORM row as `get_default_wallet(0)` returns it."""
    wallet = MagicMock()
    wallet.public_key = MASTER_PUBLIC_KEY
    wallet.secret_key = "ENC_MASTER"
    return wallet


@pytest.fixture
def wallet_repository(master_wallet_row) -> MagicMock:
    repo = MagicMock()
    repo.get_default_wallet = AsyncMock(return_value=master_wallet_row)
    return repo


@pytest.fixture
def encryption_service() -> MagicMock:
    service = MagicMock()
    service.decrypt = MagicMock(return_value=MASTER_SECRET)
    return service


@pytest.fixture
def master_wallet() -> MasterWallet:
    return MasterWallet(public_key=MASTER_PUBLIC_KEY, secret=MASTER_SECRET)


@pytest.fixture
def notification_service() -> MagicMock:
    service = MagicMock()
    service.subscribe = AsyncMock()
    return service


async def _provision(
    *,
    stellar_service,
    master_wallet,
    account_exists: bool = False,
    assets=None,
    secret_key: str = MASTER_SECRET,
):
    return await ensure_provisioned(
        stellar_service=stellar_service,
        master_wallet=master_wallet,
        user_id=123,
        public_key=USER_PUBLIC_KEY,
        secret_key=secret_key,
        account_exists=account_exists,
        assets=assets,
    )


def _capture_logs():
    messages: list[str] = []
    sink_id = logger.add(lambda m: messages.append(m.record["message"]), level="INFO")
    return messages, sink_id


def test_ensure_provisioned_has_no_database_dependencies():
    """Provisioning runs Horizon requests under `new_wallet_lock`: a DB
    dependency here would keep a pool connection checked out for all of them."""
    parameters = inspect.signature(ensure_provisioned).parameters

    assert "wallet_repository" not in parameters
    assert "encryption_service" not in parameters
    assert "session" not in parameters


def test_ensure_provisioned_never_subscribes_to_the_notifier():
    """A subscription made during provisioning delivers "new operation" messages
    about the wallet's own setup, and they land on the user's first screen."""
    parameters = inspect.signature(ensure_provisioned).parameters

    assert "notification_service" not in parameters


async def test_load_master_wallet_returns_decrypted_values(
    wallet_repository, encryption_service
):
    result = await load_master_wallet(
        wallet_repository=wallet_repository,
        encryption_service=encryption_service,
    )

    assert result == MasterWallet(public_key=MASTER_PUBLIC_KEY, secret=MASTER_SECRET)
    wallet_repository.get_default_wallet.assert_awaited_once_with(0)
    encryption_service.decrypt.assert_called_once_with("ENC_MASTER", "0")


async def test_load_master_wallet_missing_row_raises_with_step(encryption_service):
    repo = MagicMock()
    repo.get_default_wallet = AsyncMock(return_value=None)

    with pytest.raises(WalletProvisioningError) as exc_info:
        await load_master_wallet(
            wallet_repository=repo, encryption_service=encryption_service
        )

    assert exc_info.value.step == "load_master_wallet"
    encryption_service.decrypt.assert_not_called()


async def test_load_master_wallet_row_without_secret_raises_with_step(
    master_wallet_row, encryption_service
):
    master_wallet_row.secret_key = None

    with pytest.raises(WalletProvisioningError) as exc_info:
        await load_master_wallet(
            wallet_repository=MagicMock(
                get_default_wallet=AsyncMock(return_value=master_wallet_row)
            ),
            encryption_service=encryption_service,
        )

    assert exc_info.value.step == "load_master_wallet"


async def test_load_master_wallet_repository_error_raises_with_step(
    encryption_service,
):
    repo = MagicMock()
    repo.get_default_wallet = AsyncMock(side_effect=RuntimeError("db down"))

    with pytest.raises(WalletProvisioningError) as exc_info:
        await load_master_wallet(
            wallet_repository=repo, encryption_service=encryption_service
        )

    assert exc_info.value.step == "load_master_wallet"


async def test_load_master_wallet_decrypt_error_raises_with_step(wallet_repository):
    encryption_service = MagicMock()
    encryption_service.decrypt = MagicMock(side_effect=ValueError("bad key"))

    with pytest.raises(WalletProvisioningError) as exc_info:
        await load_master_wallet(
            wallet_repository=wallet_repository,
            encryption_service=encryption_service,
        )

    assert exc_info.value.step == "decrypt_master_secret"


async def test_load_master_wallet_empty_secret_raises_with_step(wallet_repository):
    encryption_service = MagicMock()
    encryption_service.decrypt = MagicMock(return_value=None)

    with pytest.raises(WalletProvisioningError) as exc_info:
        await load_master_wallet(
            wallet_repository=wallet_repository,
            encryption_service=encryption_service,
        )

    assert exc_info.value.step == "decrypt_master_secret"


async def test_creates_account_and_all_trustlines_in_two_transactions(
    stellar_service, master_wallet
):
    logs, sink_id = _capture_logs()
    try:
        result = await _provision(
            stellar_service=stellar_service,
            master_wallet=master_wallet,
        )
    finally:
        logger.remove(sink_id)

    assert result.account_created is True
    assert result.account_existed is False
    assert result.trustlines_created == len(FREE_WALLET_ASSETS)
    assert stellar_service.create_attempts == 1
    assert stellar_service.sources == [MASTER_PUBLIC_KEY]
    # One create_account transaction, then ONE transaction carrying every
    # trustline: a separate submission per asset was what kept a new user
    # waiting half a minute.
    all_codes = [a.code for a in FREE_WALLET_ASSETS]
    assert stellar_service.trustline_builds == [all_codes]
    assert stellar_service.trustlines == all_codes
    assert stellar_service.submitted == [
        "signed:xdr-create",
        f"signed:xdr-trust-{','.join(all_codes)}",
    ]
    assert any("wallet_provision_start" in m for m in logs)
    assert any("wallet_stellar_account_created" in m for m in logs)
    assert any("wallet_trustlines_created" in m for m in logs)
    assert any("wallet_provision_completed" in m for m in logs)


async def test_skips_create_account_when_account_exists(stellar_service, master_wallet):
    stellar_service = FakeStellarService(exists_checks=(True,))

    result = await _provision(
        stellar_service=stellar_service,
        master_wallet=master_wallet,
        account_exists=True,
    )

    assert result.account_existed is True
    assert result.account_created is False
    assert stellar_service.create_attempts == 0
    assert stellar_service.trustlines == [a.code for a in FREE_WALLET_ASSETS]


async def test_creates_only_requested_assets(stellar_service, master_wallet):
    """Retries pass only missing trustlines, not all project assets."""
    stellar_service = FakeStellarService(exists_checks=(True,))
    missing = [FREE_WALLET_ASSETS[-1]]

    result = await _provision(
        stellar_service=stellar_service,
        master_wallet=master_wallet,
        account_exists=True,
        assets=missing,
    )

    assert result.trustlines_created == 1
    assert stellar_service.trustline_builds == [[missing[0].code]]


async def test_retries_create_account_and_reports_step(stellar_service, master_wallet):
    stellar_service = FakeStellarService(fail_create_attempts=3)

    with pytest.raises(WalletProvisioningError) as exc_info:
        await _provision(
            stellar_service=stellar_service,
            master_wallet=master_wallet,
        )

    assert exc_info.value.step == "submit_create_account"
    assert stellar_service.create_attempts == 3
    assert stellar_service.trustlines == []


async def test_lost_response_with_existing_account_counts_as_created(master_wallet):
    stellar_service = FakeStellarService(
        exists_checks=(False, True), create_error="op_already_exists"
    )

    result = await _provision(
        stellar_service=stellar_service,
        master_wallet=master_wallet,
    )

    assert result.account_created is True
    assert stellar_service.trustlines == [a.code for a in FREE_WALLET_ASSETS]


async def test_trustline_failure_reports_trustlines_step(
    stellar_service, master_wallet
):
    async def failing_build_change_trust(source_account_id, assets) -> str:
        raise RuntimeError("horizon 502")

    stellar_service.build_change_trust_transactions = (  # type: ignore[method-assign]
        failing_build_change_trust
    )

    with pytest.raises(WalletProvisioningError) as exc_info:
        await _provision(
            stellar_service=stellar_service,
            master_wallet=master_wallet,
        )

    assert exc_info.value.step == "trustlines"
    # The account is already funded; a retry passes only the missing trustlines.
    assert stellar_service.submitted == ["signed:xdr-create"]


async def test_no_trustline_transaction_when_nothing_is_missing(
    stellar_service, master_wallet
):
    result = await _provision(
        stellar_service=stellar_service,
        master_wallet=master_wallet,
        account_exists=True,
        assets=[],
    )

    assert result.trustlines_created == 0
    assert stellar_service.trustline_builds == []
    assert stellar_service.submitted == []


async def test_trustline_submit_failure_reports_trustlines_step(
    stellar_service, master_wallet
):
    async def failing_submit(xdr: str) -> dict:
        if xdr.startswith("signed:xdr-trust-"):
            raise RuntimeError("horizon timeout")
        return await FakeStellarService.submit_transaction(stellar_service, xdr)

    stellar_service.submit_transaction = failing_submit

    with pytest.raises(WalletProvisioningError) as exc_info:
        await _provision(
            stellar_service=stellar_service,
            master_wallet=master_wallet,
        )

    assert exc_info.value.step == "trustlines"
    assert stellar_service.submitted == ["signed:xdr-create"]


async def test_subscribe_to_notifier_logs_the_wallet(notification_service):
    logs, sink_id = _capture_logs()
    try:
        await subscribe_to_notifier(
            notification_service=notification_service,
            user_id=123,
            public_key=USER_PUBLIC_KEY,
        )
    finally:
        logger.remove(sink_id)

    notification_service.subscribe.assert_awaited_once_with(USER_PUBLIC_KEY)
    assert any("wallet_notification_subscribed" in m for m in logs)


async def test_subscribe_to_notifier_failure_does_not_break_the_screen(
    notification_service,
):
    """The screen is already rendered when this runs; a notifier outage must
    not turn into a user-facing error. The startup sync repairs it later."""
    notification_service.subscribe = AsyncMock(
        side_effect=RuntimeError("notifier down")
    )
    logs, sink_id = _capture_logs()
    try:
        await subscribe_to_notifier(
            notification_service=notification_service,
            user_id=123,
            public_key=USER_PUBLIC_KEY,
        )
    finally:
        logger.remove(sink_id)

    assert any("wallet_notification_subscribe_failed" in m for m in logs)


async def test_subscribe_to_notifier_without_service_is_a_noop():
    await subscribe_to_notifier(
        notification_service=None, user_id=123, public_key=USER_PUBLIC_KEY
    )


def test_missing_free_wallet_assets_detects_all_states():
    all_codes = [asset.code for asset in FREE_WALLET_ASSETS]

    assert missing_free_wallet_assets(None) == all_codes

    full_balances = [{"asset_type": "native", "balance": "5.0"}]
    for asset in FREE_WALLET_ASSETS:
        full_balances.append(
            {
                "asset_type": "credit_alphanum12",
                "asset_code": asset.code,
                "asset_issuer": asset.issuer,
                "balance": "0.0",
            }
        )
    assert missing_free_wallet_assets({"balances": full_balances}) == []

    partial = {"balances": full_balances[:-1]}
    assert missing_free_wallet_assets(partial) == [FREE_WALLET_ASSETS[-1].code]

    # Same code from a different issuer is not a valid project trustline.
    wrong_issuer = {
        "balances": [
            {
                "asset_type": "credit_alphanum12",
                "asset_code": FREE_WALLET_ASSETS[0].code,
                "asset_issuer": "GWRONGISSUER",
                "balance": "0.0",
            }
        ]
    }
    assert FREE_WALLET_ASSETS[0].code in missing_free_wallet_assets(wrong_issuer)
