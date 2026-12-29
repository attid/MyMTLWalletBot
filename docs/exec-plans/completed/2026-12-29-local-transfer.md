# Local transfer
## Files/Directories To Change
- pwa/, wallet_api/, bot/routers/, bot/tests/, android/, docs/exec-plans/
## Edit Permission
- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.
> Ок го
## Change Plan
1. [x] Isolate temporary encrypted transfer from device grants.
2. [x] Add local protection selection and inspect Android biometric availability.
3. [x] Verify API, bot and PWA.

## Verification
166 API tests, 16 wallet link bot tests, 38 PWA unit tests, 50 browser tests passed. Mainnet mock transfer and signed debug APK verification and Chromium smoke passed. Physical biometric hardware and live Telegram unverified.
