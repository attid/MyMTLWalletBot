# Wallet pairing UX

## Context
The Telegram confirmation does not complete registration. The client needs a signed status check and a user gesture for WebAuthn within 120 seconds.

## Files/Directories To Change
- pwa/, bot/routers/wallet_link.py, bot/tests/, android/, documentation

## Edit Permission
- [x] Allowed paths confirmed by user.
> Ок го
- [x] No edits outside listed paths.

## Change Plan
1. [x] Separate local onboarding and Telegram import. Hide manual copy behind a fallback.
2. [x] Show the time remaining, approval, expiry and explicit device confirmation.
3. [x] Use four leading and four trailing address characters and plain wallet labels.
4. [x] Test Android return, expiry, manual fallback and Telegram messages.

## Risks / Open Questions
Separate follow-up for an account whose authorized signer differs from its address.
Preserve the account ID as the source, validate signer weight and operation thresholds against current network data, and cover revocation, backup/restore and unlock. Existing local storage assumes the secret derives the account address. Never bypass that check in isolation. Multi-party signature collection is separate.

## Verification
15 router tests, 38 unit tests, 36 browser tests, Svelte checks and both bundled APK smoke tests passed. Live device pairing still requires verification.
