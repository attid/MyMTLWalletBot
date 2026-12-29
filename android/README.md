# MTL Wallet for Android

Debug prototype for Android 11+ with an up-to-date system WebView.
Use disposable keys without funds for both debug builds. Mainnet uses real Stellar.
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

## Mainnet preview

Testnet remains the default and the only published F-Droid package.
Build sequentially after installing the dependencies above. Keep the separate
Gradle project cache so switching networks preserves both APKs.

```sh
gradle -p android --project-cache-dir .gradle/mainnet -PwalletMode=mainnet assembleDebug
"$ANDROID_HOME/build-tools/36.0.0/apksigner" verify android/build-mainnet/outputs/apk/debug/mtl-debug.apk
(cd pwa && node android-smoke.mjs mainnet)
```

Mainnet uses io.github.attid.mtl and version 1.0.N with N from
`-PmainnetVersionCode=N`. Testnet keeps io.github.attid.mtl.testnet and
`-PtestnetVersionCode=N`. The apps have separate data and Keystore entries.
The Mainnet WebView serves APK assets at https://app.eurmtl.me/ and allows
network requests to Stellar public Horizon and same-origin /api/v1/ only.
Telegram pairing links open externally on a tap. The command can also be copied.

The smoke test simulates Wallet API, Telegram approval and a WebAuthn
authenticator in Chromium. Before release, verify on a physical device with
a supported WebView and credential provider.

1. Check the [Wallet API deployment](../docs/runbooks/wallet-mainnet.md).
   GET /api/v1/capabilities must return Mainnet, linking enabled and the
   expected production origin and RP ID.
2. Verify https://app.eurmtl.me/.well-known/assetlinks.json serves JSON
   directly. The association uses the existing F-Droid APK certificate.
   Compare the signed Mainnet APK with the fingerprint using
   `apksigner verify --print-certs`. Keep debug certificates out of the file.
3. Use the release-signed app to request a code, confirm in Telegram,
   register a passkey, restart and authenticate again. Check revocation
   and cancellation. Verify local access when pairing is unavailable.

## Android device checks

- In the signing screen, deny camera access and import a QR image instead.
  Grant camera access and verify that scanning stops when leaving the screen.
- Import a Base64 XDR text file (up to 64 KiB), cancel another selection
  and verify the previous value remains. Check backup selection separately.
- Open a web+stellar:pay or web+stellar:tx link with the app closed and
  again with a draft open. Dismiss the request to preserve the draft.
  To use the request, open the desired wallet and choose the link banner.
  The transaction still requires review. In the Testnet build only Testnet Horizon is reachable,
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

The local signing screen sends only the encrypted backup for the selected network to the
system document picker. Check cancellation and write errors on Android.
After saving, reopen the file in the verification screen and enter its
separate password. Verify the backup before clearing app data.
