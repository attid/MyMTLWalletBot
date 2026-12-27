# MTL Wallet Testnet for Android

Debug prototype for Android 11+ with an up-to-date system WebView.
Use disposable Testnet keys only. This build uses debug signing.
Camera access is optional and requested
when scanning a QR code. Documents are selected with the system picker.

Tested build tools include JDK 21, Gradle 9.6.1, Android SDK 36 with Build
Tools 36.0.0, Node 24 and pnpm 11.23.0. Set JAVA_HOME and ANDROID_HOME.
Run from the repository root with Gradle and pnpm on PATH.

```sh
(cd pwa && pnpm install --frozen-lockfile)
gradle -p android assembleDebug
"$ANDROID_HOME/build-tools/36.0.0/apksigner" verify android/build/outputs/apk/debug/mtl-testnet-debug.apk
(cd pwa && pnpm exec playwright install chromium && node android-smoke.mjs)
```

The smoke test requires unzip and loads assets directly from the APK in
Chromium. On a device, check offline launch, unlock after restart and
Testnet connectivity separately.

Gradle sets VITE_ANDROID=1 for the Testnet build. Static files go to
android/build/site. The wallet directory replaces SvelteKit's default
_app because Android filters underscore-prefixed asset directories.
The shell serves bundled files over a local HTTPS origin and allows
network requests to Testnet Horizon only. Web updates are disabled.
Avoid concurrent Vite builds because they share intermediate files.

## Android device checks

- In the signing screen, deny camera access and import a QR image instead.
  Grant camera access and verify that scanning stops when leaving the screen.
- Import a Base64 XDR text file (up to 64 KiB), cancel another selection
  and verify the previous value remains. Check backup selection separately.
- Open a web+stellar:pay or web+stellar:tx link with the app closed and
  again with a draft open. Dismiss the request to preserve the draft.
  To use the request, open the desired wallet and choose the link banner.
  The transaction still requires review. Only Testnet Horizon is reachable,
  so external SEP-7 callbacks and domain lookups remain unavailable.

## Biometric access

Open a local wallet with its password, go to Settings and enable quick
access. This option requires strong biometrics and WebView support for
origin-scoped web messages. Group access remains password-only on Android.
The secure window flag applies throughout the app, including QR screens.

Each enrollment creates a separate Android Keystore HMAC key. The wallet
uses its biometric-authorized output to protect the separate quick-access
copy. The Stellar signing key is still used inside WebView. Keep the local
password and a verified backup. Disabling quick access removes the alias.

The APK smoke test simulates the native bridge. On hardware, check cancellation,
successful unlock after restart, invalidation after adding a fingerprint,
password fallback, disabling and re-enabling access, and screenshot blocking.

## GitHub Actions

The Android Testnet workflow runs for Android and PWA changes on pull
requests and main, or manually from Actions. Download the artifact named
`mtl-testnet-debug-<commit>`, extract it and run `sha256sum -c SHA256SUMS`
in the extracted directory. The workflow verifies the APK signature and
runs the Chromium smoke test before uploading the artifact.

Each clean runner can generate a different debug signing key. Android may
reject an in-place update. Uninstalling clears local wallets, so verify a
backup first. These artifacts are for testing and have no F-Droid release key.

## Backup export

The local signing screen sends only the encrypted Testnet backup to the
system document picker. Check cancellation and write errors on Android.
After saving, reopen the file in the verification screen and enter its
separate password. Verify the backup before clearing app data.
