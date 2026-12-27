# A4 Android and PWA delivery

## Context
Automate Testnet APK artifacts and independent public and Testnet PWA images.

## Files/Directories To Change
- `.github/workflows/`, `Dockerfile.pwa`, `.dockerignore`
- `android/`, `pwa/`, `docker-compose.yml`, `docker-compose.testnet.yml`

## Edit Permission
- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

> ++

## Change Plan
1. [x] Add Android build, verification and checksum artifact.
2. [x] Package PWA with Caddy, test both networks and configure GHCR publication.
3. [x] Document usage and validate workflows and artifacts.

## Risks / Open Questions
Debug signing is ephemeral. Preserve local Testnet bind mount.

## Verification
Workflow lint, Compose validation, HTTP checks, APK smoke and signature.
Passed actionlint, Compose config for both profiles, HTTP checks on both images, 35 Vitest and 32 Playwright tests, Svelte checks, formatting, dependency audit, clean APK build, signature, checksum and APK smoke. Hosted workflows and GHCR publication not executed.
