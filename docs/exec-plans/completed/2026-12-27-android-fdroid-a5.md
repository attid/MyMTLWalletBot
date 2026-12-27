# Android A5 F-Droid Testnet

## Context
Prepare an independently signed Testnet repository for GitHub Pages.

## Files/Directories To Change
- `android/`, `fdroid/`, `.github/workflows/`, `.gitignore`

## Edit Permission
- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

> го

## Change Plan
1. [x] Build versioned release APK and sign separately from the repository.
2. [x] Generate signed F-Droid indexes and fingerprint QR for Pages.
3. [x] Add guarded automation, verify locally with disposable keys and document activation.

## Risks / Open Questions
Permanent signing credentials and public deployment require owner control.

## Verification
Check signatures, index contents, QR, and workflow syntax.
Versions 42 and 43 built and verified with the same disposable APK signer and identical fingerprint QR. Verified entry.jar, index and APK checksums, QR decode, manifest and actionlint. Permanent secrets and Pages remain inactive pending approval.
